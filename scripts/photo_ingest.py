#!/usr/bin/env python3
"""Photographs as first-class media: incremental ingest from ZIPs or folders, metadata, contact sheets, curation.

  photo_ingest.py ingest --project ROOT SRC [SRC ...] [--dest "00 - Source/photos"]
  photo_ingest.py sheets --project ROOT [--album NAME] [--cols 8 --rows 6] [--cell 300]
  photo_ingest.py pick   --project ROOT --set ID=ROLE[,ROLE] ... [--note ID="text"] [--clear ID]
  photo_ingest.py report --project ROOT

ingest: every image in each ZIP (or folder) is hashed (SHA-256). A hash already in the manifest is recorded as a
duplicate and not written again; a new one is written byte for byte to DEST/<album>/<name> (album = the folder
that holds it inside the archive, the photographer's own grouping), never overwriting, then made read-only. ZIP
and folder sources are never modified. Member paths are reduced to their last two components, so an archive
cannot write outside DEST. Re-running imports only what is new (incremental). Metadata comes from the file's own
EXIF (DateTimeOriginal, offset, camera, GPS) read in pure Python; nothing is inferred: a photo without EXIF has
date None and location None, and the album name is kept as the director's label, not as a verified place.
sheets: numbered contact sheets (ffmpeg) per album in .film-editor/photos/sheets/, so curation can name photos
by their sheet index. pick: record curation roles (protagonist, landscape, culture, activity, detail, people,
composition, hero, cover, exclude ...) per photo id; the edit reads them. report: counts per album, EXIF and GPS
coverage, duplicates, picks.
Manifest: ROOT/.film-editor/ingest/photo-ingest.json. Standard library plus ffmpeg (sheets only).
"""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile

MANIFEST = '.film-editor/ingest/photo-ingest.json'
IMAGE_EXT = {'.jpg', '.jpeg', '.png', '.heic', '.tif', '.tiff', '.webp'}
FONT = '/System/Library/Fonts/Supplemental/Arial.ttf'


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')


# ---------------------------------------------------------------- EXIF (JPEG APP1, TIFF structure), pure Python
TAGS = {0x010F: 'make', 0x0110: 'model', 0x0112: 'orientation', 0x9003: 'datetime_original',
        0x9011: 'offset_original', 0xA002: 'pixel_w', 0xA003: 'pixel_h', 0x0132: 'datetime'}
GPS = {1: 'lat_ref', 2: 'lat', 3: 'lon_ref', 4: 'lon', 6: 'alt'}
SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1, 9: 4, 10: 8}


def _ifd(buf, off, end):
    out = {}
    n = struct.unpack(end + 'H', buf[off:off + 2])[0]
    for i in range(n):
        e = off + 2 + 12 * i
        tag, typ, cnt = struct.unpack(end + 'HHI', buf[e:e + 8])
        size = SIZES.get(typ, 1) * cnt
        voff = e + 8 if size <= 4 else struct.unpack(end + 'I', buf[e + 8:e + 12])[0]
        raw = buf[voff:voff + size]
        if typ == 2:
            val = raw.split(b'\0')[0].decode('latin-1').strip()
        elif typ == 3:
            val = struct.unpack(end + 'H' * cnt, raw[:2 * cnt]) if len(raw) >= 2 * cnt else None
        elif typ == 4:
            val = struct.unpack(end + 'I' * cnt, raw[:4 * cnt]) if len(raw) >= 4 * cnt else None
        elif typ in (5, 10):
            f = 'I' if typ == 5 else 'i'
            vals = struct.unpack(end + f * (2 * cnt), raw[:8 * cnt]) if len(raw) >= 8 * cnt else ()
            val = tuple(vals[k] / vals[k + 1] if vals[k + 1] else 0.0 for k in range(0, len(vals), 2))
        else:
            val = raw
        if isinstance(val, tuple) and len(val) == 1 and typ in (3, 4):
            val = val[0]
        out[tag] = val
    return out


def read_exif(data):
    """Return {datetime_original, offset_original, make, model, orientation, gps:{lat, lon, alt}} or {}."""
    if data[:2] != b'\xff\xd8':
        return {}
    i = 2
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            return {}
        marker = data[i + 1]
        if marker in (0xD9, 0xDA):
            return {}
        seg = struct.unpack('>H', data[i + 2:i + 4])[0]
        if marker == 0xE1 and data[i + 4:i + 10] == b'Exif\0\0':
            tiff = data[i + 10:i + 2 + seg]
            try:
                return _parse_tiff(tiff)
            except (struct.error, IndexError, ValueError):
                return {}
        i += 2 + seg
    return {}


def _parse_tiff(t):
    end = '<' if t[:2] == b'II' else '>'
    ifd0 = _ifd(t, struct.unpack(end + 'I', t[4:8])[0], end)
    tags = dict(ifd0)
    if 0x8769 in ifd0:
        tags.update(_ifd(t, ifd0[0x8769], end))
    out = {TAGS[k]: v for k, v in tags.items() if k in TAGS and not isinstance(v, bytes)}
    if 0x8825 in ifd0:
        g = {GPS[k]: v for k, v in _ifd(t, ifd0[0x8825], end).items() if k in GPS}
        if isinstance(g.get('lat'), tuple) and isinstance(g.get('lon'), tuple) and len(g['lat']) == 3:
            lat = g['lat'][0] + g['lat'][1] / 60 + g['lat'][2] / 3600
            lon = g['lon'][0] + g['lon'][1] / 60 + g['lon'][2] / 3600
            if g.get('lat_ref') == 'S':
                lat = -lat
            if g.get('lon_ref') == 'W':
                lon = -lon
            if abs(lat) > 1e-6 or abs(lon) > 1e-6:          # 0,0 is "no fix", not the Gulf of Guinea
                out['gps'] = {'lat': round(lat, 6), 'lon': round(lon, 6),
                              'alt': g['alt'][0] if isinstance(g.get('alt'), tuple) else None}
    return out


def jpeg_size(data):
    i = 2
    while i + 9 < len(data) and data[i] == 0xFF:
        m = data[i + 1]
        seg = struct.unpack('>H', data[i + 2:i + 4])[0]
        if m in (0xC0, 0xC1, 0xC2):
            h, w = struct.unpack('>HH', data[i + 5:i + 9])
            return w, h
        i += 2 + seg
    return None


def capture(exif):
    """ISO capture time from EXIF only (None when absent: never invented)."""
    s = exif.get('datetime_original')
    if not s or not re.match(r'\d{4}:\d\d:\d\d \d\d:\d\d:\d\d', s) or s.startswith('0000'):
        return None
    iso = s[:10].replace(':', '-') + 'T' + s[11:19]
    off = exif.get('offset_original')
    return iso + (off if off and re.match(r'[+-]\d\d:\d\d', off) else '')


# ---------------------------------------------------------------- manifest
def load(root):
    p = Path(root) / MANIFEST
    if p.exists():
        return json.loads(p.read_text())
    return {'schema': 'film-editor-photo-ingest/1', 'sources': [], 'photos': {}, 'duplicates': []}


def save(root, m):
    p = Path(root) / MANIFEST
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix('.tmp')
    tmp.write_text(json.dumps(m, indent=1, ensure_ascii=False))
    tmp.replace(p)


def safe_album(name):
    name = re.sub(r'_\d{6,}$', '', name)                 # export suffixes such as Facebook album ids
    name = re.sub(r'[^\w .()-]+', '-', name, flags=re.UNICODE).strip(' .-')
    return name or 'unsorted'


def members(src):
    """Yield (album, name, read()) for every image in a ZIP or folder, never touching the source."""
    src = Path(src)
    if src.is_dir():
        for f in sorted(src.rglob('*')):
            if f.is_file() and f.suffix.lower() in IMAGE_EXT and not f.name.startswith('.'):
                yield safe_album(f.parent.name if f.parent != src else src.name), f.name, f.read_bytes
    elif zipfile.is_zipfile(src):
        z = zipfile.ZipFile(src)
        for info in z.infolist():
            if info.is_dir():
                continue
            parts = [p for p in info.filename.replace('\\', '/').split('/') if p not in ('', '.', '..')]
            if not parts or Path(parts[-1]).suffix.lower() not in IMAGE_EXT or parts[-1].startswith('._'):
                continue
            album = safe_album(parts[-2]) if len(parts) > 1 else safe_album(src.stem)
            yield album, Path(parts[-1]).name, (lambda i=info: z.read(i))
    else:
        raise SystemExit(f'not a ZIP or folder: {src}')


def sha_file(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def ingest(root, sources, dest):
    root = Path(root)
    m = load(root)
    dest_dir = root / dest
    known = {p['sha256']: pid for pid, p in m['photos'].items()}
    added = dups = 0
    for src in sources:
        src = Path(src).expanduser().resolve()
        rec = {'path': str(src), 'kind': 'folder' if src.is_dir() else 'zip', 'ingested_at': now(),
               'sha256': None if src.is_dir() else sha_file(src), 'new': 0, 'duplicates': 0}
        if rec['sha256'] and any(s.get('sha256') == rec['sha256'] for s in m['sources']):
            rec['note'] = 'identical archive already ingested; members re-checked by hash'
        for album, name, read in members(src):
            data = read()
            h = hashlib.sha256(data).hexdigest()
            if h in known:
                m['duplicates'].append({'sha256': h, 'of': known[h], 'source': str(src), 'member': f'{album}/{name}'})
                rec['duplicates'] += 1
                dups += 1
                continue
            out = dest_dir / album / name
            k = 1
            while out.exists():                            # different bytes, same name: keep both
                out = dest_dir / album / f'{Path(name).stem}-{k}{Path(name).suffix}'
                k += 1
            out.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            with os.fdopen(fd, 'wb') as f:
                f.write(data)
            if sha_file(out) != h:
                out.unlink()
                raise SystemExit(f'verification failed: {out}')
            os.chmod(out, 0o444)
            exif = read_exif(data)
            size = jpeg_size(data) if data[:2] == b'\xff\xd8' else None
            pid = f'{album}/{out.name}'
            m['photos'][pid] = {
                'file': str(out.relative_to(root)), 'sha256': h, 'bytes': len(data), 'album': album,
                'source': str(src), 'member': name, 'size': list(size) if size else None,
                'captured': capture(exif), 'gps': exif.get('gps'),
                'camera': ' '.join(x for x in (exif.get('make'), exif.get('model')) if x) or None,
                'orientation': exif.get('orientation'),
                'date_evidence': 'EXIF DateTimeOriginal' if capture(exif) else None,
                'place_evidence': 'EXIF GPS' if exif.get('gps') else None,
                'album_label': album, 'roles': [], 'note': None}
            known[h] = pid
            rec['new'] += 1
            added += 1
        m['sources'].append(rec)
        save(root, m)
    print(f'ingested: {added} new, {dups} duplicates; manifest {MANIFEST}')
    return m


def has_drawtext():
    r = subprocess.run(['ffmpeg', '-hide_banner', '-filters'], capture_output=True, text=True)
    return ' drawtext ' in r.stdout


def sheets(root, album=None, cols=8, rows=6, cell=300):
    root = Path(root)
    m = load(root)
    by = {}
    for pid, p in m['photos'].items():
        if album is None or p['album'] == album:
            by.setdefault(p['album'], []).append(pid)
    labels = has_drawtext()   # without freetype, cells are unlabelled: index = row-major position on the sheet
    outdir = root / '.film-editor/photos/sheets'
    outdir.mkdir(parents=True, exist_ok=True)
    made = []
    per = cols * rows
    for alb, ids in sorted(by.items()):
        ids.sort()
        for s in range(0, len(ids), per):
            chunk = ids[s:s + per]
            with tempfile.TemporaryDirectory() as td:
                for i, pid in enumerate(chunk):
                    label = f'{s + i + 1}'
                    m['photos'][pid]['sheet_index'] = s + i + 1
                    vf = f"scale={cell}:{cell}:force_original_aspect_ratio=decrease,pad={cell}:{cell}:(ow-iw)/2:(oh-ih)/2:color=0x222222,format=rgb24"
                    if labels:
                        vf += (f",drawtext=fontfile={FONT}:text='{label}':x=6:y=6:fontsize={cell // 10}:fontcolor=white:"
                               f"box=1:boxcolor=black@0.6")
                    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', str(root / m['photos'][pid]['file']), '-vf', vf,
                                    '-frames:v', '1', f'{td}/{i:04d}.png'], check=True)
                out = outdir / f'{alb}_{s // per + 1:02d}.jpg'
                subprocess.run(['ffmpeg', '-v', 'error', '-y', '-framerate', '1', '-i', f'{td}/%04d.png', '-vf',
                                f'tile={cols}x{rows}:padding=4:color=0x111111', '-frames:v', '1', '-q:v', '3', str(out)],
                               check=True)
                made.append(str(out))
    save(root, m)
    print('\n'.join(made))
    if not labels:
        print(f'ffmpeg has no drawtext: cells are unlabelled; index = (sheet-1)*{per} + row-major position')
    return made


def resolve(m, key):
    if key in m['photos']:
        return key
    if '#' in key:                                         # ALBUM#sheet_index
        alb, n = key.rsplit('#', 1)
        for pid, p in m['photos'].items():
            if p['album'] == alb and str(p.get('sheet_index')) == n:
                return pid
    raise SystemExit(f'unknown photo: {key}')


def pick(root, sets=(), notes=(), clear=()):
    m = load(root)
    for s in sets:
        k, roles = s.split('=', 1)
        pid = resolve(m, k)
        m['photos'][pid]['roles'] = sorted(set(m['photos'][pid]['roles']) | {r.strip() for r in roles.split(',') if r.strip()})
    for s in notes:
        k, txt = s.split('=', 1)
        m['photos'][resolve(m, k)]['note'] = txt
    for k in clear:
        m['photos'][resolve(m, k)]['roles'] = []
    save(root, m)


def report(root):
    m = load(root)
    by = {}
    for p in m['photos'].values():
        a = by.setdefault(p['album'], dict(photos=0, exif_date=0, gps=0, picked=0, excluded=0))
        a['photos'] += 1
        a['exif_date'] += bool(p['captured'])
        a['gps'] += bool(p['gps'])
        a['picked'] += bool(set(p['roles']) - {'exclude'})
        a['excluded'] += 'exclude' in p['roles']
    out = dict(albums=by, photos=len(m['photos']), duplicates=len(m['duplicates']), sources=len(m['sources']))
    print(json.dumps(out, indent=1))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    a = sub.add_parser('ingest'); a.add_argument('--project', required=True); a.add_argument('src', nargs='+')
    a.add_argument('--dest', default='00 - Source/photos')
    s = sub.add_parser('sheets'); s.add_argument('--project', required=True); s.add_argument('--album')
    s.add_argument('--cols', type=int, default=8); s.add_argument('--rows', type=int, default=6)
    s.add_argument('--cell', type=int, default=300)
    p = sub.add_parser('pick'); p.add_argument('--project', required=True)
    p.add_argument('--set', action='append', default=[]); p.add_argument('--note', action='append', default=[])
    p.add_argument('--clear', action='append', default=[])
    r = sub.add_parser('report'); r.add_argument('--project', required=True)
    o = ap.parse_args(argv)
    if o.cmd == 'ingest':
        ingest(o.project, o.src, o.dest)
    elif o.cmd == 'sheets':
        if not shutil.which('ffmpeg'):
            raise SystemExit('ffmpeg is required for contact sheets')
        sheets(o.project, o.album, o.cols, o.rows, o.cell)
    elif o.cmd == 'pick':
        pick(o.project, o.set, o.note, o.clear)
    else:
        report(o.project)


if __name__ == '__main__':
    sys.exit(main())
