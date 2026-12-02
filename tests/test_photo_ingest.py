#!/usr/bin/env python3
"""photo_ingest.py tests: incremental ingest, dedup, zip-slip, EXIF, contact sheets. Synthetic JPEGs made with
ffmpeg at test time, EXIF bytes written here; HOME and FILM_EDITOR_HOME point at a temporary directory."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('photo_ingest', ROOT / 'scripts/photo_ingest.py')
PI = importlib.util.module_from_spec(spec)
spec.loader.exec_module(PI)

if not shutil.which('ffmpeg'):
    print('SKIP: ffmpeg not found')
    sys.exit(0)


def make_jpeg(path, colour='red', pix_fmt='yuvj420p', size='64x48'):
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', f'color=c={colour}:s={size}',
                    '-frames:v', '1', '-pix_fmt', pix_fmt, str(path)], check=True)
    return Path(path).read_bytes()


# ---- EXIF writer: little-endian TIFF with IFD0 (make, Exif and GPS pointers), Exif IFD, GPS IFD ----
def _entry(tag, typ, count, value_or_off):
    return struct.pack('<HHI', tag, typ, count) + (value_or_off if isinstance(value_or_off, bytes) else struct.pack('<I', value_or_off))


def _ifd(entries, base):
    """entries: [(tag, type, count, payload bytes)]; payloads over 4 bytes go after the table. Returns bytes at `base`."""
    table_len = 2 + 12 * len(entries) + 4
    table, extra = b'', b''
    for tag, typ, count, payload in entries:
        if len(payload) <= 4:
            table += _entry(tag, typ, count, payload.ljust(4, b'\0'))
        else:
            table += _entry(tag, typ, count, base + table_len + len(extra))
            extra += payload + (b'\0' if len(payload) % 2 else b'')
    return struct.pack('<H', len(entries)) + table + struct.pack('<I', 0) + extra


def _ascii(s):
    b = s.encode() + b'\0'
    return (2, len(b), b)


def _rationals(vals):
    return (5, len(vals), b''.join(struct.pack('<II', n, d) for n, d in vals))


def exif_segment(make=None, dto=None, offset=None, gps=None):
    """gps = (lat_ref, (d, m, s), lon_ref, (d, m, s)) with whole-number degrees/minutes and integer seconds."""
    exif_entries = []
    if dto:
        exif_entries.append((0x9003, *_ascii(dto)))
    if offset:
        exif_entries.append((0x9011, *_ascii(offset)))
    gps_entries = []
    if gps:
        lr, lat, lo, lon = gps
        gps_entries = [(1, *_ascii(lr)), (2, *_rationals([(v, 1) for v in lat])),
                       (3, *_ascii(lo)), (4, *_rationals([(v, 1) for v in lon]))]
    # layout: header(8) | IFD0 | Exif IFD | GPS IFD; sizes do not depend on the pointer values
    ifd0_n = (1 if make else 0) + (1 if exif_entries else 0) + (1 if gps_entries else 0)
    probe = [(0x010F, *_ascii(make))] if make else []
    probe += [(0x8769, 4, 1, b'\0\0\0\0')] if exif_entries else []
    probe += [(0x8825, 4, 1, b'\0\0\0\0')] if gps_entries else []
    ifd0_len = len(_ifd(probe, 8)) if ifd0_n else 0
    exif_off = 8 + ifd0_len
    exif_bytes = _ifd(exif_entries, exif_off) if exif_entries else b''
    gps_off = exif_off + len(exif_bytes)
    gps_bytes = _ifd(gps_entries, gps_off) if gps_entries else b''
    real = [(0x010F, *_ascii(make))] if make else []
    if exif_entries:
        real.append((0x8769, 4, 1, struct.pack('<I', exif_off)))
    if gps_entries:
        real.append((0x8825, 4, 1, struct.pack('<I', gps_off)))
    tiff = b'II*\0' + struct.pack('<I', 8) + _ifd(real, 8) + exif_bytes + gps_bytes
    body = b'Exif\0\0' + tiff
    return b'\xff\xe1' + struct.pack('>H', len(body) + 2) + body


def with_exif(jpeg, **kw):
    return jpeg[:2] + exif_segment(**kw) + jpeg[2:]


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.assets = Path(tempfile.mkdtemp(prefix='fe-photo-assets-'))
        cls.red = make_jpeg(cls.assets / 'red.jpg', 'red')
        cls.blue = make_jpeg(cls.assets / 'blue.jpg', 'blue')
        cls.green = make_jpeg(cls.assets / 'green.jpg', 'green')
        cls.grey = make_jpeg(cls.assets / 'grey.jpg', 'gray', pix_fmt='gray')

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.assets, ignore_errors=True)

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='fe-photo-')).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        env = patch.dict(os.environ, {'HOME': str(self.tmp / 'home'), 'FILM_EDITOR_HOME': str(self.tmp / 'home/.film-editor')})
        env.start()
        self.addCleanup(env.stop)
        self.project = self.tmp / 'project'
        self.project.mkdir()
        self.inbox = self.tmp / 'inbox'
        self.inbox.mkdir()

    def zip(self, name, members):
        p = self.inbox / name
        with zipfile.ZipFile(p, 'w') as z:
            for n, data in members:
                z.writestr(n, data)
        return p

    def ingest(self, *sources, **kw):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            m = PI.ingest(self.project, [str(s) for s in sources], kw.get('dest', '00 - Source/photos'))
        return m, out.getvalue()

    def files_under(self, base):
        return sorted(str(p.relative_to(base)) for p in Path(base).rglob('*') if p.is_file())


class IngestTests(Base):
    def test_incremental_rerun_imports_nothing_new(self):
        z = self.zip('trip.zip', [('Rome_123456789/a.jpg', self.red), ('Rome_123456789/b.jpg', self.blue)])
        m1, out1 = self.ingest(z)
        self.assertEqual(len(m1['photos']), 2)
        self.assertIn('2 new, 0 duplicates', out1)
        before = self.files_under(self.project / '00 - Source')
        m2, out2 = self.ingest(z)
        self.assertEqual(len(m2['photos']), 2)
        self.assertIn('0 new, 2 duplicates', out2)
        self.assertEqual(self.files_under(self.project / '00 - Source'), before)
        self.assertEqual(len(m2['duplicates']), 2)
        self.assertIn('already ingested', m2['sources'][1]['note'])

    def test_new_member_in_a_later_zip_is_added_only(self):
        self.ingest(self.zip('one.zip', [('A/a.jpg', self.red)]))
        m, out = self.ingest(self.zip('two.zip', [('A/a.jpg', self.red), ('A/c.jpg', self.green)]))
        self.assertIn('1 new, 1 duplicates', out)
        self.assertEqual(len(m['photos']), 2)

    def test_duplicate_inside_one_zip(self):
        z = self.zip('d.zip', [('A/one.jpg', self.red), ('A/copy.jpg', self.red)])
        m, out = self.ingest(z)
        self.assertEqual(list(m['photos']), ['A/one.jpg'])
        self.assertEqual(len(m['duplicates']), 1)
        self.assertEqual(m['duplicates'][0]['of'], 'A/one.jpg')

    def test_duplicate_across_zips_and_albums(self):
        m, _ = self.ingest(self.zip('x.zip', [('A/p.jpg', self.red)]), self.zip('y.zip', [('B/q.jpg', self.red)]))
        self.assertEqual(list(m['photos']), ['A/p.jpg'])
        self.assertEqual(m['duplicates'][0]['member'], 'B/q.jpg')
        self.assertEqual([s['new'] for s in m['sources']], [1, 0])

    def test_same_name_different_bytes_keeps_both(self):
        m, _ = self.ingest(self.zip('n.zip', [('A/IMG.jpg', self.red)]), self.zip('o.zip', [('A/IMG.jpg', self.blue)]))
        self.assertEqual(sorted(m['photos']), ['A/IMG-1.jpg', 'A/IMG.jpg'])
        a, b = (self.project / m['photos'][k]['file'] for k in ('A/IMG.jpg', 'A/IMG-1.jpg'))
        self.assertEqual((a.read_bytes(), b.read_bytes()), (self.red, self.blue))

    def test_zip_slip_never_escapes_the_destination(self):
        z = self.zip('evil.zip', [('../escape1.jpg', self.red), ('/abs/escape2.jpg', self.blue),
                                  ('a/../../escape3.jpg', self.green), ('..\\..\\escape4.jpg', self.grey),
                                  ('C:\\x\\escape5.jpg', self.red + b'\0')])
        m, _ = self.ingest(z)
        dest = (self.project / '00 - Source/photos').resolve()
        self.assertEqual(len(m['photos']), 5)
        for p in m['photos'].values():
            self.assertTrue((self.project / p['file']).resolve().is_relative_to(dest), p['file'])
        # nothing was written anywhere but the destination and the manifest, and the source zip is untouched
        written = [q for q in self.tmp.rglob('*') if q.is_file()]
        stray = [q for q in written if not (q.resolve().is_relative_to(dest) or q.is_relative_to(self.project / '.film-editor')
                                            or q.parent == self.inbox or q.is_relative_to(self.tmp / 'home'))]
        self.assertEqual(stray, [])
        self.assertFalse((self.tmp / 'escape1.jpg').exists() or Path('/abs').exists())

    def test_copies_are_byte_identical_and_read_only(self):
        m, _ = self.ingest(self.zip('r.zip', [('A/a.jpg', self.red)]))
        f = self.project / m['photos']['A/a.jpg']['file']
        self.assertEqual(f.read_bytes(), self.red)
        self.assertEqual(stat.S_IMODE(f.stat().st_mode), 0o444)

    def test_folder_source_and_album_suffix(self):
        d = self.inbox / 'Album_123456789'
        d.mkdir()
        (d / 'a.jpg').write_bytes(self.red)
        (d / '._junk.jpg').write_bytes(self.blue)
        m, _ = self.ingest(d)
        self.assertEqual(list(m['photos']), ['Album/a.jpg'])
        self.assertEqual(m['photos']['Album/a.jpg']['album_label'], 'Album')

    def test_not_a_zip_or_folder_stops(self):
        junk = self.inbox / 'x.txt'
        junk.write_text('no')
        with self.assertRaises(SystemExit):
            self.ingest(junk)


class ExifTests(Base):
    def meta(self, data, name='a.jpg'):
        m, _ = self.ingest(self.zip(f'{len(os.listdir(self.inbox))}.zip', [(f'A/{name}', data)]))
        return m['photos']['A/' + name]

    def test_datetime_original_with_offset(self):
        p = self.meta(with_exif(self.red, make='Acme', dto='2024:03:09 14:05:06', offset='+01:00'))
        self.assertEqual(p['captured'], '2024-03-09T14:05:06+01:00')
        self.assertEqual(p['date_evidence'], 'EXIF DateTimeOriginal')
        self.assertEqual(p['camera'], 'Acme')
        self.assertIsNone(p['gps'])

    def test_datetime_without_offset_has_no_invented_zone(self):
        p = self.meta(with_exif(self.blue, dto='2020:01:02 03:04:05'))
        self.assertEqual(p['captured'], '2020-01-02T03:04:05')

    def test_gps_south_west_is_negative(self):
        p = self.meta(with_exif(self.red, gps=('S', (33, 30, 0), 'W', (70, 15, 36))))
        self.assertAlmostEqual(p['gps']['lat'], -33.5, places=5)
        self.assertAlmostEqual(p['gps']['lon'], -70.26, places=5)
        self.assertEqual(p['place_evidence'], 'EXIF GPS')

    def test_gps_north_east_is_positive(self):
        p = self.meta(with_exif(self.green, gps=('N', (48, 51, 0), 'E', (2, 21, 0))))
        self.assertAlmostEqual(p['gps']['lat'], 48.85, places=5)
        self.assertAlmostEqual(p['gps']['lon'], 2.35, places=5)

    def test_gps_zero_zero_is_no_fix(self):
        p = self.meta(with_exif(self.red, dto='2021:05:05 10:00:00', gps=('N', (0, 0, 0), 'E', (0, 0, 0))))
        self.assertIsNone(p['gps'])
        self.assertIsNone(p['place_evidence'])
        self.assertEqual(p['date_evidence'], 'EXIF DateTimeOriginal')

    def test_no_exif_infers_nothing(self):
        p = self.meta(self.blue)
        self.assertIsNone(p['captured'])
        self.assertIsNone(p['gps'])
        self.assertIsNone(p['camera'])
        self.assertIsNone(p['date_evidence'])
        self.assertIsNone(p['place_evidence'])
        self.assertEqual(p['album_label'], 'A')          # the director's label, not a verified place
        self.assertEqual(p['size'], [64, 48])

    def test_zero_date_and_garbage_are_ignored(self):
        self.assertIsNone(PI.capture({'datetime_original': '0000:00:00 00:00:00'}))
        self.assertIsNone(PI.capture({'datetime_original': 'yesterday'}))
        self.assertEqual(PI.read_exif(b'\xff\xd8\xff\xe1\x00\x08Exif\0\0'), {})
        self.assertEqual(PI.read_exif(b'not a jpeg'), {})

    def test_big_endian_exif_is_read(self):
        # the same Exif data as above, byte-swapped via a hand-built big-endian TIFF
        s = b'2019:07:08 09:10:11\0'
        exif_ifd = struct.pack('>H', 1) + struct.pack('>HHI', 0x9003, 2, len(s)) + struct.pack('>I', 8 + 18 + 18) + b'\0\0\0\0' + s
        ifd0 = struct.pack('>H', 1) + struct.pack('>HHII', 0x8769, 4, 1, 8 + 18)
        tiff = b'MM\0*' + struct.pack('>I', 8) + ifd0 + b'\0\0\0\0' + exif_ifd
        body = b'Exif\0\0' + tiff
        jpeg = self.red[:2] + b'\xff\xe1' + struct.pack('>H', len(body) + 2) + body + self.red[2:]
        self.assertEqual(PI.capture(PI.read_exif(jpeg)), '2019-07-08T09:10:11')


class SheetTests(Base):
    def setUp(self):
        super().setUp()
        self.ingest(self.zip('s.zip', [('A/1-colour.jpg', self.red), ('A/2-grey.jpg', self.grey),
                                      ('A/3-colour.jpg', self.blue), ('A/4-grey.jpg', self.grey + b'\0')]))

    def sheets(self, labels, **kw):
        with patch.object(PI, 'has_drawtext', lambda: labels), contextlib.redirect_stdout(io.StringIO()) as out:
            made = PI.sheets(self.project, cols=kw.get('cols', 2), rows=kw.get('rows', 2), cell=kw.get('cell', 64))
        return made, out.getvalue()

    def dims(self, path):
        r = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height,pix_fmt',
                            '-of', 'json', path], capture_output=True, text=True, check=True)
        return json.loads(r.stdout)['streams'][0]

    def test_mixed_grey_and_rgb_stills_make_one_sheet(self):
        made, _ = self.sheets(labels=False)
        self.assertEqual(len(made), 1)
        s = self.dims(made[0])
        self.assertEqual(s['width'], s['height'])
        self.assertGreaterEqual(s['width'], 2 * 64)
        self.assertTrue(s['pix_fmt'].startswith('yuvj4') or s['pix_fmt'].startswith('yuv4'))

    def test_without_drawtext_cells_are_unlabelled_and_the_index_is_explained(self):
        made, out = self.sheets(labels=False)
        self.assertTrue(Path(made[0]).is_file())
        self.assertIn('no drawtext', out)
        m = PI.load(self.project)
        self.assertEqual(sorted(p['sheet_index'] for p in m['photos'].values()), [1, 2, 3, 4])

    def test_sheets_with_no_photos_do_not_crash_without_drawtext(self):
        empty = self.tmp / 'empty'
        empty.mkdir()
        with patch.object(PI, 'has_drawtext', lambda: False), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(PI.sheets(empty, cols=2, rows=2, cell=64), [])

    def test_sheet_paging_by_cols_times_rows(self):
        made, _ = self.sheets(labels=False, cols=2, rows=1)
        self.assertEqual(len(made), 2)
        self.assertTrue(made[1].endswith('A_02.jpg'))

    def test_drawtext_decision_follows_ffmpeg_filters(self):
        def fake(listing):
            return lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=listing, stderr='')
        with patch.object(PI.subprocess, 'run', fake(' T.. drawtext          V->V       Draw text\n')):
            self.assertTrue(PI.has_drawtext())
        with patch.object(PI.subprocess, 'run', fake(' ... drawbox           V->V       Draw a box\n')):
            self.assertFalse(PI.has_drawtext())

    def test_labelled_sheet_when_ffmpeg_has_drawtext(self):
        if not PI.has_drawtext() or not Path(PI.FONT).exists():
            self.skipTest('this ffmpeg has no drawtext (or the font is missing)')
        made, out = self.sheets(labels=True)
        self.assertEqual(len(made), 1)
        self.assertNotIn('no drawtext', out)

    def test_pick_by_sheet_index_and_report(self):
        self.sheets(labels=False)
        PI.pick(self.project, sets=['A#2=hero,detail', 'A/1-colour.jpg=cover'], notes=['A#2=grey study'], clear=[])
        m = PI.load(self.project)
        self.assertEqual(m['photos']['A/2-grey.jpg']['roles'], ['detail', 'hero'])
        self.assertEqual(m['photos']['A/2-grey.jpg']['note'], 'grey study')
        with self.assertRaises(SystemExit):
            PI.pick(self.project, sets=['A#99=hero'])
        with contextlib.redirect_stdout(io.StringIO()):
            r = PI.report(self.project)
        self.assertEqual(r['photos'], 4)
        self.assertEqual(r['albums']['A']['picked'], 2)


if __name__ == '__main__':
    unittest.main(verbosity=2)
