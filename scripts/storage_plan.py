#!/usr/bin/env python3
"""Workload-aware storage planning for Adobe and render work: estimate, report, hold, restore.

The old rule was one number (retain 60 GiB) for every job. That is safe but blind: it blocks a 2 MB
still as hard as a 700 MB alpha render, and says nothing about where the space goes. This module
replaces it with an evidence-based requirement per workload:

    required free = OS_HEADROOM + 1.25 x (estimated output bytes + estimated scratch bytes)

Only the ProRes 4444 rate was measured (ffprobe on this skill's own 1080p30 renders). The other rates are
published or assumed figures and the overhead multipliers are allowances, not measurements; each is labelled. The 60 GiB floor still applies to any job that does not declare a workload.
Where the big files go is configurable and personal, so volumes are read from a private file
(the data home's `storage.json`, never part of the repository) or environment variables.

Nothing is deleted here. `hold` moves superseded files into a manifest-backed holding folder on the same
volume and `restore` puts them back; emptying a holding folder is a separate, human decision.
"""
import argparse
import ctypes
import errno
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
import uuid
from pathlib import Path

GiB = 1024 ** 3
MiB = 1024 ** 2
HEADROOM = 20 * GiB          # macOS needs room for swap, purgeable space and Adobe's own working files
LEGACY_FLOOR = 60 * GiB      # kept for any job that declares no workload
MARGIN = 1.25                # estimate error allowance

# Measured bytes per second at 1920x1080, 30 fps (ffprobe on rendered files). Scaled by pixels x fps.
BASE_PIXELS_FPS = 1920 * 1080 * 30
RATES = {
    'prores4444_alpha': 43.0 * MiB,   # MEASURED: a 688 MB, 15.9 s render is 43.3 MB/s (41.3 MiB/s); rounded up
    'prores422hq': 22.0 * MiB,        # ASSUMED from Apple's published ~147 Mb/s (18 MiB/s), with margin; unmeasured here
    'prores422proxy': 5.5 * MiB,      # ASSUMED, unmeasured
    'h264_delivery': 1.2 * MiB,       # ASSUMED ~10 Mb/s delivery rate, unmeasured
}
# ALLOWANCES (unmeasured): what a workload writes besides the rendered file (cache, scratch), as a multiple of the output.
OVERHEAD = {'prores4444_alpha': 0.25, 'prores422hq': 0.25, 'prores422proxy': 0.1, 'h264_delivery': 0.5}


def home():
    """The data home, resolved exactly as everything else does (FILM_EDITOR_HOME, SPLICE87_HOME, ~/.splice87)."""
    from splice_home import data_home
    return data_home()


def volumes():
    """Configured production, scratch and media-cache folders (all optional, private, outside the repo)."""
    path = home() / 'storage.json'
    found = {}
    if path.is_file():
        data = json.loads(path.read_text())
        found = {k: str(v) for k, v in data.items() if k in ('production', 'scratch', 'media_cache')}
    for key in ('production', 'scratch', 'media_cache'):
        value = os.environ.get('SPLICE87_' + key.upper())
        if value:
            found[key] = value
    return found


# Jobs with no meaningful duration: an AE/Photoshop script that builds a project or a still. Output is a
# project/PSD; scratch is Photoshop's or After Effects' working space (bounded by the application's own
# preference, which the director sets). Values are deliberately generous for a single card or cover.
FIXED = {'script_light': (512 * MiB, 1 * GiB)}


def estimate(workload, seconds=0, width=1920, height=1080, fps=30):
    if workload in FIXED:
        out, scratch = FIXED[workload]
        return {'workload': workload, 'output_bytes': out, 'scratch_bytes': scratch, 'seconds': 0,
                'basis': 'fixed allowance for a script job that renders no movie'}
    if not (seconds > 0 and width > 0 and height > 0 and fps > 0):
        raise ValueError('seconds, size and fps must be positive')
    if workload not in RATES:
        raise ValueError('Unknown workload %r; choose from %s' % (workload, ', '.join(sorted(RATES))))
    scale = (width * height * fps) / BASE_PIXELS_FPS
    out = RATES[workload] * seconds * scale
    return {'workload': workload, 'output_bytes': int(out), 'scratch_bytes': int(out * OVERHEAD[workload]),
            'seconds': seconds, 'basis': 'measured 1080p30 rate scaled by pixels x fps'}


def required_free(est):
    """Bytes that must stay free on the volume that receives the work."""
    out, scratch = est['output_bytes'], est['scratch_bytes']
    if not all(isinstance(v, (int, float)) and v == v and 0 <= v < 1 << 50 for v in (out, scratch)):
        raise ValueError('Estimate must hold finite, non-negative output_bytes and scratch_bytes')
    return int(HEADROOM + (out + scratch) * MARGIN)


def check(path, est=None):
    """Raise ValueError unless `path`'s volume can take the estimated work and keep its headroom."""
    p = Path(path).resolve()
    while not p.exists():
        p = p.parent
    free = shutil.disk_usage(p).free
    need = LEGACY_FLOOR if est is None else required_free(est)
    return {'free_bytes': free, 'required_bytes': need, 'ok': free >= need, 'volume': str(p)}


def digest_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(MiB), b''):
            h.update(chunk)
    return h.hexdigest()


def spec_key(spec_path, kit_version=''):
    """Content address of a render: same spec bytes and same kit version give the same movie."""
    return hashlib.sha256(Path(spec_path).read_bytes() + b'\0' + kit_version.encode()).hexdigest()


def reuse(key, library_roots):
    """A finished render with this key: the manifest must name the movie and its size and hash must match."""
    for root in library_roots:
        for manifest in Path(root).glob('*/manifest.json'):
            try:
                data = json.loads(manifest.read_text())
                movie = manifest.parent / data['movie']
                if data.get('spec_key') != key or movie.parent != manifest.parent or movie.is_symlink() or not movie.is_file():
                    continue
                if movie.stat().st_size == data['movie_bytes'] and digest_file(movie) == data['movie_sha256']:
                    return movie
            except (OSError, ValueError, KeyError, TypeError):
                continue
    return None


def record_render(movie, key):
    """Write the manifest that makes a finished render reusable; call only after the render is complete and decoded."""
    movie = Path(movie)
    data = {'spec_key': key, 'movie': movie.name, 'movie_bytes': movie.stat().st_size, 'movie_sha256': digest_file(movie)}
    path = movie.parent / 'manifest.json'
    old = json.loads(path.read_text()) if path.exists() else {}
    old.update(data)
    tmp = path.with_name('manifest.json.part')
    tmp.write_text(json.dumps(old, indent=2) + '\n')
    os.replace(tmp, path)
    return data


def clone(src, dst):
    """Copy-on-write clone (APFS) so a reused render costs no extra space; falls back to a normal copy."""
    import subprocess
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() or dst.is_symlink():
        raise ValueError('Clone target exists: %s' % dst)
    tmp = dst.with_name('.' + dst.name + '.part')
    if subprocess.run(['cp', '-c', '--', str(src), str(tmp)], capture_output=True).returncode:
        shutil.copy2(src, tmp)
    os.rename(tmp, dst)
    return dst


CATEGORIES = (
    ('source', ('00 Source', 'Source', 'footage', 'media')),
    ('graphics', ('graphics',)),
    ('exports-superseded', ('exports/superseded',)),
    ('exports', ('exports',)),
    ('proxies', ('proxies', 'Proxy')),
    ('cache', ('cache', '.cache', 'Media Cache')),
    ('music', ('music',)),
)


def size_of(path):
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                pass
    return total


def report(production):
    """Bytes by category for one production folder; first matching category wins, the rest is 'other'."""
    prod = Path(production)
    rows, seen = {}, set()
    for name, parts in CATEGORIES:
        for part in parts:
            sub = prod / part
            if sub.is_dir() and not sub.is_symlink() and sub not in seen:
                if any(str(sub).startswith(str(s) + os.sep) for s in seen):
                    continue
                rows[name] = rows.get(name, 0) + size_of(sub)
                seen.add(sub)
    total = size_of(prod)
    counted = sum(rows.values())
    # exports includes exports/superseded; show them separately
    if 'exports' in rows and 'exports-superseded' in rows:
        rows['exports'] -= rows['exports-superseded']
    rows['other'] = max(0, total - counted)
    return {'production': str(prod), 'total_bytes': total, 'by_category': rows}


def retention_report(production, keep=2):
    """Dry run using validated editions and cleanup's existing dependency discovery."""
    import cleanup
    import storage

    root = Path(production).resolve(strict=True)
    if keep < 2:
        raise ValueError('Retain at least the latest validated edition and one rollback per format')
    try:
        versions = cleanup.load_versions(root) or {}
        lifecycle = cleanup.lifecycle_doc(root)
        ctx = cleanup.Context(root, storage.load_policy(), None, None, (), (), None, lifecycle, versions)
    except cleanup.Refused as e:
        raise ValueError(str(e)) from e
    protected_versions = {cleanup.version_num(row.get(k)) for row in versions.get('films', {}).values()
                          for k in ('approved', 'final') if isinstance(row, dict)}
    protected_versions.update(cleanup.version_num(n) for n in lifecycle.get('deliverables', []))
    for row in versions.get('films', {}).values():
        protected_versions.update(cleanup.version_num(n) for n in row.get('keep', []))
    package = root / 'exports' / 'delivery.json'
    declared_delivery = set()
    if os.path.lexists(package):
        doc = cleanup._load_json(package) if not package.is_symlink() else None
        if (not isinstance(doc, dict) or doc.get('kind') != 'film-editor/delivery-package'
                or not isinstance(doc.get('master'), str) or not doc['master'].strip()
                or not isinstance(doc.get('exports'), list) or not doc['exports']
                or any(not isinstance(row, dict) or not isinstance(row.get('file'), str) or not row['file'].strip()
                       for row in doc['exports'])):
            ctx.blockers.append('delivery package is unreadable or has an unknown format')
        else:
            # Keep declarations even if the spelling does not resolve on a case-sensitive filesystem.
            for name in cleanup._json_strings(doc):
                declared_delivery.update(cleanup.keys_of(root / name))
    delivery = {cleanup.fold(path) for path in ctx.delivery}
    delivery_folders = {cleanup.fold(path) for path in ctx.delivery_folders}
    superseded = 'exports/superseded/'
    evidence, retained, releasable = {}, [], []
    for rel in sorted(ctx.files):
        if not rel.startswith('exports/') or Path(rel).suffix.casefold() not in cleanup.VIDEO:
            continue
        file = root / rel
        found = []
        for side in (file.parent / (file.stem + '.qa.json'), file.parent / 'qa' / (file.stem + '.qa.json'),
                     root / 'exports' / 'qa' / (file.stem + '.qa.json')):
            if side.relative_to(root).as_posix() not in ctx.files:
                continue
            qa = cleanup._load_json(side)
            if not isinstance(qa, dict) or not isinstance(qa.get('edition'), dict):
                continue
            edition = qa['edition']
            fmt, version = edition.get('format'), cleanup.version_num(edition.get('version'))
            results = qa.get('results')
            if (not isinstance(fmt, str) or not fmt.strip() or version is None or not isinstance(results, list)
                    or not results or any(not isinstance(result, dict) or result.get('level') == 'FAIL' for result in results)
                    or not any(result.get('check') == 'decode' and result.get('level') == 'PASS' for result in results)
                    or not isinstance(qa.get('sha256'), str) or len(qa['sha256']) != 64
                    or storage.sha256_file(file) != qa['sha256']):
                continue
            found.append((fmt.strip().casefold(), version, qa['sha256']))
        if len(set(found)) != 1:
            retained.append({'path': rel, 'reason': 'no unambiguous digest-matched edition QA'})
            continue
        fmt, version, digest = found[0]
        attributed, sources, _ = ctx.attribution(rel)
        if sources and attributed != version:
            retained.append({'path': rel, 'reason': 'edition QA disagrees with production version records'})
            continue
        row = dict(path=rel, version=version, format=fmt, sha256=digest, bytes=ctx.files[rel]['size'])
        evidence.setdefault(fmt, []).append(row)

    for fmt in sorted(evidence):
        rows = evidence[fmt]
        versions_with_hashes = {}
        for row in rows:
            versions_with_hashes.setdefault(row['version'], set()).add(row['sha256'])
        newest = sorted((n for n, hashes in versions_with_hashes.items() if len(hashes) == 1), reverse=True)[:keep]
        for row in rows:
            rel = row['path']
            key = cleanup.fold(rel)
            if row['version'] in newest:
                reason = 'latest or rollback edition'
            elif len(versions_with_hashes[row['version']]) > 1:
                reason = 'conflicting content for this edition version'
            elif (row['version'] in protected_versions or key in delivery or cleanup.keys_of(root / rel) & declared_delivery
                  or any(key.startswith(p + '/') for p in delivery_folders)):
                reason = 'approved or selected delivery artifact'
            elif ctx.blockers or not ctx.main_projects:
                reason = 'project dependencies unavailable'
            elif ctx.referenced(rel) or ctx.retained_ref(rel, inputs_only=True) or ctx.files[rel]['nlink'] > 1:
                reason = 'referenced or shared asset'
            elif not rel.startswith(superseded):
                reason = 'outside the superseded export folder'
            else:
                releasable.append(row)
                continue
            retained.append(dict(row, reason=reason))
    return {'dry_run': True, 'candidates': releasable, 'retained': retained, 'dependency_blockers': ctx.blockers}


def retention_plan(production, keep=2):
    """List candidate paths for callers that pass them to hold."""
    root = Path(production).resolve(strict=True)
    return [dict(row, path=str(root / row['path'])) for row in retention_report(root, keep)['candidates']]


def publish_output(src, out):
    """Move a finished file without replacing an existing destination, including on exFAT."""
    try:
        os.link(src, out)
    except OSError as e:
        if e.errno == errno.EXDEV and os.stat(src).st_dev != Path(out).parent.stat().st_dev:
            with tempfile.TemporaryDirectory(prefix='.publish-', dir=Path(out).parent) as scratch:
                staged = Path(scratch) / 'complete'
                with open(src, 'rb') as source, staged.open('xb') as target:
                    shutil.copyfileobj(source, target, MiB)
                    target.flush()
                    os.fsync(target.fileno())
                publish_output(staged, out)
        elif e.errno in (errno.EXDEV, errno.ENOTSUP, errno.EPERM, errno.ENOSYS):
            rename_exclusive(src, out)
            return
        else:
            raise
    os.unlink(src)


def rename_exclusive(src, out):
    """Use the OS's no-replace rename when a filesystem has no hard links."""
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == 'darwin' and hasattr(libc, 'renamex_np'):
        result = libc.renamex_np(os.fsencode(src), os.fsencode(out), 4)  # RENAME_EXCL
    elif sys.platform.startswith('linux') and hasattr(libc, 'renameat2'):
        result = libc.renameat2(-100, os.fsencode(src), -100, os.fsencode(out), 1)  # AT_FDCWD, RENAME_NOREPLACE
    else:
        raise OSError(errno.ENOTSUP, 'exclusive rename is unavailable', os.fspath(out))
    if result != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), os.fspath(out))


def _write_manifest(manifest, entries):
    tmp = manifest.with_name('manifest.json.part')
    tmp.write_text(json.dumps(entries, indent=2) + '\n')
    os.replace(tmp, manifest)


def hold(paths, holding):
    """Move files into a manifest-backed holding folder on the same volume. Fully reversible.

    Every path is validated before anything moves; the manifest is rewritten after each move, so a failure
    part-way leaves every moved file recorded. A held name is unique, so nothing already held is overwritten.
    """
    holding = Path(holding).resolve()
    holding.mkdir(parents=True, exist_ok=True)
    manifest = holding / 'manifest.json'
    entries = json.loads(manifest.read_text()) if manifest.exists() else []
    todo, seen = [], set()
    for raw in paths:
        p = Path(os.path.abspath(raw))
        if p in seen:
            raise ValueError('Path listed twice: %s' % p)
        seen.add(p)
        if p.is_symlink() or not p.is_file():
            raise ValueError('Only regular files can be held: %s' % p)
        if os.stat(p).st_dev != os.stat(holding).st_dev:
            raise ValueError('Holding folder must be on the same volume as %s' % p)
        if holding in p.parents:
            raise ValueError('File is already inside the holding folder: %s' % p)
        todo.append(p)
    for p in todo:
        target = holding / ('%s-%s-%s' % (hashlib.sha256(str(p).encode()).hexdigest()[:8], uuid.uuid4().hex[:8], p.name))
        os.rename(p, target)
        entries.append({'original': str(p), 'held': target.name, 'bytes': target.stat().st_size, 'at': int(time.time())})
        _write_manifest(manifest, entries)
    return entries


def restore(holding):
    """Put held files back. Never overwrites; each entry succeeds or stays listed, independently."""
    holding = Path(holding).resolve()
    manifest = holding / 'manifest.json'
    entries = json.loads(manifest.read_text())
    left, done = [], 0
    for e in entries:
        src, dst = holding / Path(str(e['held'])).name, Path(e['original'])
        if not dst.is_absolute() or os.path.lexists(dst) or src.is_symlink() or not src.is_file():
            left.append(e)
            continue
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            os.rename(src, dst)
            done += 1
        except OSError:
            left.append(e)
        _write_manifest(manifest, left + entries[entries.index(e) + 1:])
    _write_manifest(manifest, left)
    return {'restored': done, 'blocked': len(left)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('estimate'); p.add_argument('--workload', required=True); p.add_argument('--seconds', type=float, required=True)
    p.add_argument('--size', default='1920x1080'); p.add_argument('--fps', type=float, default=30); p.add_argument('--path', default='.')
    p = sub.add_parser('report'); p.add_argument('production')
    p = sub.add_parser('retention'); p.add_argument('production'); p.add_argument('--keep', type=int, default=2)
    p.add_argument('--report', action='store_true', help='include retained files, digest evidence and blockers')
    p = sub.add_parser('hold'); p.add_argument('--holding', required=True); p.add_argument('paths', nargs='+')
    p = sub.add_parser('restore'); p.add_argument('holding')
    sub.add_parser('volumes')
    a = parser.parse_args()
    try:
        if a.cmd == 'estimate':
            w, h = map(int, a.size.split('x'))
            est = estimate(a.workload, a.seconds, w, h, a.fps)
            out = dict(est, required_free_bytes=required_free(est), **check(a.path, est))
        elif a.cmd == 'report':
            out = report(a.production)
        elif a.cmd == 'retention':
            out = (retention_report if a.report else retention_plan)(a.production, a.keep)
        elif a.cmd == 'hold':
            out = hold(a.paths, a.holding)
        elif a.cmd == 'restore':
            out = restore(a.holding)
        else:
            out = volumes()
    except (ValueError, OSError) as exc:
        parser.exit(2, str(exc) + '\n')
    print(json.dumps(out, indent=2))


if __name__ == '__main__':
    main()
