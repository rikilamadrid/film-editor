#!/usr/bin/env python3
"""Synthetic offline Takeout ingestion tests. No personal fixtures or network."""
import os as _os
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parent))
from fe_testkit import ModuleEnv  # noqa: E402
# applied while this module's tests run (setUpModule), never at import: see fe_testkit
ENV = ModuleEnv.temp_home(FILM_EDITOR_STORAGE_POLICY=_os.environ.get("FILM_EDITOR_STORAGE_POLICY") or str(_Path(__file__).resolve().parent / "fixtures" / "storage-policy-tests.json"))  # never the real journal; tests are not a low-disk production
ENV.install(globals())
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('takeout_import', ROOT / 'scripts/takeout_import.py')
T = importlib.util.module_from_spec(spec)
spec.loader.exec_module(T)


class TakeoutTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.inputs = self.root / 'Takeout'
        self.inputs.mkdir()

    def archive(self, name='part1.zip', files=None):
        p = self.inputs / name
        with zipfile.ZipFile(p, 'w', zipfile.ZIP_STORED) as z:
            for filename, data in (files or {}).items():
                z.writestr(filename, data)
        return p

    def import_mock(self, thumbnails=False):
        report = T.inspect(self.inputs, self.root)
        with patch.object(T, 'probe', return_value={'duration': 2.0, 'width': 640, 'height': 360,
                                                   'video_codec': 'h264', 'audio_codec': 'aac'}), \
                patch.object(T.shutil, 'which', return_value='/fake/tool'):
            return T.ingest(report, self.root, thumbnails)

    def test_empty_is_blocked_and_manifest_persists(self):
        report = T.inspect(self.inputs, self.root)
        self.assertEqual(report['status'], 'blocked')
        doc, rc = T.ingest(report, self.root)
        self.assertEqual(rc, 1)
        self.assertEqual(doc['films'], [])
        self.assertEqual(doc['import_status'], 'blocked')
        self.assertTrue((self.root / '.film-editor/archive/manifest.json').exists())

    def test_inspect_all_archives_before_any_extraction(self):
        self.archive(files={'Takeout/videos/good.mp4': b'video'})
        self.archive('part2.zip', {'../escape.mp4': b'bad'})
        report = T.inspect(self.inputs, self.root)
        self.assertEqual(len(report['archives']), 2)
        self.assertEqual(report['status'], 'blocked')
        self.assertEqual(T.ingest(report, self.root)[1], 1)
        self.assertFalse((self.root / '00 - Source').exists())

    def test_rejects_absolute_backslash_symlink_encrypted_and_duplicates(self):
        for name in ('/absolute.mp4', 'a\\b.mp4', 'C:/bad.mp4', '../../escape.mp4'):
            with self.assertRaises(ValueError):
                T.check_member(zipfile.ZipInfo(name))
        symlink = zipfile.ZipInfo('link')
        symlink.external_attr = (stat.S_IFLNK | 0o777) << 16
        with self.assertRaises(ValueError):
            T.check_member(symlink)
        encrypted = zipfile.ZipInfo('encrypted')
        encrypted.flag_bits = 1
        with self.assertRaises(ValueError):
            T.check_member(encrypted)
        p = self.archive(files={'same': b'a'})
        with zipfile.ZipFile(p, 'a') as z:
            import warnings
            with warnings.catch_warnings():
                warnings.simplefilter('ignore')
                z.writestr('same', b'b')
        self.assertEqual(T.inspect(self.inputs, self.root)['status'], 'blocked')

    def test_bad_crc_blocks_import(self):
        p = self.archive(files={'film.mp4': b'known-video-bytes'})
        data = p.read_bytes().replace(b'known-video-bytes', b'broken-video-byte')
        p.write_bytes(data)
        report = T.inspect(self.inputs, self.root)
        self.assertEqual(report['status'], 'blocked')
        self.assertIn('CRC', str(report['errors']))

    def test_storage_budget_blocks_before_extract(self):
        self.archive(files={'film.mp4': b'123'})
        usage = shutil._ntuple_diskusage(total=100000000000, used=99999999999, free=1)
        with patch.object(T.shutil, 'disk_usage', return_value=usage):
            report = T.inspect(self.inputs, self.root)
        self.assertEqual(report['status'], 'blocked')
        self.assertIn('Insufficient disk', str(report['errors']))

    def test_dedup_resume_metadata_and_preserved_editorial_state(self):
        payload = b'synthetic-media'
        meta = {'snippet': {'title': 'A synthetic film', 'description': 'A fixture', 'publishedAt': '2017-01-02T00:00:00Z'},
                'id': 'abcdefghijk'}
        self.archive(files={'Takeout/videos/A.mp4': payload, 'Takeout/videos/A.mp4.json': json.dumps(meta)})
        self.archive('part2.zip', {'Takeout/videos/A copy.mp4': payload})
        doc, rc = self.import_mock()
        self.assertEqual(rc, 2)  # duplicate member has no sidecar
        self.assertEqual(len(doc['films']), 1)
        self.assertEqual(len(doc['duplicates']), 1)
        f = doc['films'][0]
        self.assertEqual(f['video_id'], 'abcdefghijk')
        self.assertEqual(f['title'], 'A synthetic film')
        self.assertEqual(f['published'], '2017-01-02T00:00:00Z')
        self.assertEqual(len(f['source_members']), 2)
        original = self.root / f['local_path']
        self.assertEqual(original.read_bytes(), payload)
        self.assertFalse(original.stat().st_mode & 0o222)
        f['production_status'] = 'selected'
        f['editions'] = [{'edition_id': 'v01', 'mode': 'faithful'}]
        T.atomic_json(self.root / '.film-editor/archive/manifest.json', doc)
        rerun, _ = self.import_mock()
        self.assertEqual(len(rerun['films']), 1)
        self.assertEqual(rerun['films'][0]['production_status'], 'selected')
        self.assertEqual(rerun['films'][0]['editions'], f['editions'])
        self.assertEqual(len(rerun['duplicates']), 1)
        self.assertEqual(len(list((self.root / '00 - Source/takeout').glob('*.mp4'))), 1)

    def test_csv_reconciliation_and_unknowns_are_not_fabricated(self):
        self.archive(files={'Takeout/videos/Film 2016.mp4': b'film',
                            'Takeout/videos/Film 2016.mp4.csv': 'Video ID,Title,Description\nabcdefghijk,Film title,Desc\n',
                            'Takeout/videos/Unknown 2010.mp4': b'other',
                            'Takeout/channel.csv': 'Setting,Value\nfixture,yes\n'})
        doc, rc = self.import_mock()
        self.assertEqual(rc, 2)
        a, b = doc['films']
        self.assertEqual(a['title'], 'Film title')
        self.assertEqual(a['video_id'], 'abcdefghijk')
        self.assertIsNone(a['published'])
        self.assertEqual(b['title'], 'Unknown 2010')
        self.assertEqual(b['title_source'], 'filename')
        self.assertIsNone(b['published'])
        self.assertIsNone(b['video_id'])
        self.assertIsNone(b['url'])
        self.assertTrue(any(x['reason'] == 'metadata not matched to media' for x in doc['unresolved_assets']))

    def test_ambiguous_metadata_does_not_guess(self):
        self.archive(files={'Film.mp4': b'film', 'Film.mp4.json': json.dumps([
            {'title': 'One', 'videoId': 'abcdefghijk'}, {'title': 'Two', 'videoId': 'lmnopqrstuv'}])})
        doc, rc = self.import_mock()
        self.assertEqual(rc, 2)
        self.assertIsNone(doc['films'][0]['video_id'])
        self.assertEqual(doc['films'][0]['title'], 'Film')
        self.assertTrue(any(x['reason'] == 'conflicting metadata' for x in doc['unresolved_assets']))

    def test_later_metadata_upgrades_only_unmodified_filename_title(self):
        self.archive(files={'Film.mp4': b'video'})
        doc, _ = self.import_mock()
        self.assertEqual(doc['films'][0]['title_source'], 'filename')
        rerun, _ = self.import_mock()
        self.assertFalse(any('title' in u.get('fields', []) for u in rerun['unresolved_assets']))
        # A new Takeout part can deliver metadata after the video was imported.
        self.archive('metadata.zip', {'Film.mp4.json': json.dumps({'title': 'Recovered true title'})})
        recovered, _ = self.import_mock()
        self.assertEqual(recovered['films'][0]['title'], 'Recovered true title')
        self.assertEqual(recovered['films'][0]['title_source'], 'metadata')
        self.assertFalse(any('title' in u.get('fields', []) for u in recovered['unresolved_assets']))
        self.archive('metadata.zip', {'Film.mp4.json': json.dumps({'title': 'A different title'})})
        conflicted, _ = self.import_mock()
        self.assertEqual(conflicted['films'][0]['title'], 'Recovered true title')
        self.assertEqual(conflicted['films'][0]['title_source'], 'metadata')
        self.assertTrue(any('title' in u.get('fields', []) for u in conflicted['unresolved_assets']))

    def test_manual_title_with_stale_filename_label_is_preserved(self):
        self.archive(files={'Film.mp4': b'video'})
        doc, _ = self.import_mock()
        doc['films'][0]['title'] = 'My curated title'
        T.atomic_json(self.root / '.film-editor/archive/manifest.json', doc)
        self.archive('metadata.zip', {'Film.mp4.json': json.dumps({'title': 'Recovered true title'})})
        updated, _ = self.import_mock()
        self.assertEqual(updated['films'][0]['title'], 'My curated title')
        self.assertEqual(updated['films'][0]['title_source'], 'editorial')
        self.assertTrue(any('title' in u.get('fields', []) for u in updated['unresolved_assets']))

    def test_changed_original_is_never_overwritten(self):
        self.archive(files={'Film.mp4': b'video'})
        doc, _ = self.import_mock()
        original = self.root / doc['films'][0]['local_path']
        original.chmod(0o644)
        original.write_bytes(b'changed by someone else')
        with self.assertRaisesRegex(ValueError, 'refusing overwrite'):
            self.import_mock()
        self.assertEqual(original.read_bytes(), b'changed by someone else')

    def test_output_symlink_escape_is_refused(self):
        with tempfile.TemporaryDirectory() as outside:
            (self.root / '00 - Source').symlink_to(outside, target_is_directory=True)
            self.archive(files={'Film.mp4': b'video'})
            with self.assertRaisesRegex(ValueError, 'symlink'):
                self.import_mock()
            self.assertEqual(list(Path(outside).iterdir()), [])

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'ffmpeg/ffprobe unavailable')
    def test_real_synthetic_end_to_end_probe_and_thumbnail(self):
        source = self.root / 'fixture.mp4'
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=320x180:rate=24:duration=1',
                        '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(source)], check=True, timeout=60)
        before = source.read_bytes()
        z = self.archive(files={'Takeout/videos/Fixture.mp4': before,
                                'Takeout/videos/Fixture.mp4.json': json.dumps({'title': 'Synthetic fixture', 'videoId': 'abcdefghijk'})})
        zip_before = T.digest(z)
        with contextlib.redirect_stdout(io.StringIO()):
            rc = T.main(['import', str(self.inputs), '--project', str(self.root), '--thumbnails'])
        self.assertEqual(rc, 0)
        doc = json.loads((self.root / '.film-editor/archive/manifest.json').read_text())
        f = doc['films'][0]
        self.assertEqual((f['width'], f['height']), (320, 180))
        self.assertEqual(f['video_codec'], 'h264')
        self.assertEqual((self.root / f['local_path']).read_bytes(), before)
        self.assertTrue((self.root / f['thumbnail_path']).stat().st_size > 0)
        self.assertEqual(T.digest(z), zip_before)
        self.assertEqual(source.read_bytes(), before)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(T.main(['import', str(self.inputs), '--project', str(self.root), '--thumbnails']), 0)
        self.assertEqual(len(list((self.root / '00 - Source/takeout').glob('*.mp4'))), 1)


if __name__ == '__main__':
    unittest.main()
