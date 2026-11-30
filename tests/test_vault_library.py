#!/usr/bin/env python3
"""Synthetic multipart-completeness and unified-catalogue tests."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import takeout_batch as B
import vault_catalogue as C
import vault as V


class BatchTests(unittest.TestCase):
    def test_stability_partial_change_and_missing_parts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve(); inbox = root / 'inbox'; inbox.mkdir()
            p = inbox / 'takeout-fixture-001.zip'; p.write_bytes(b'not inspected')
            a = B.observe(root, [inbox], 26, clock=0)
            self.assertFalse(a['files'][0]['ready'])
            b = B.observe(root, [inbox], 26, clock=61)
            self.assertTrue(b['files'][0]['ready']); self.assertFalse(b['complete'])
            self.assertEqual(len(b['missing_parts']), 25)
            partial = inbox / (p.name + '.crdownload'); partial.write_bytes(b'partial')
            self.assertFalse(B.observe(root, [inbox], 26, clock=62)['files'][0]['ready'])
            partial.unlink(); p.write_bytes(b'changed')
            self.assertFalse(B.observe(root, [inbox], 26, clock=63)['files'][0]['ready'])

    def test_observe_records_expected_parts_in_existing_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve(); inbox = root / 'inbox'; inbox.mkdir()
            (inbox / 'takeout-fixture-001.zip').write_bytes(b'not inspected')
            manifest = root / '.film-editor/archive/manifest.json'
            V.write_json(manifest, {'schema_version': 1, 'films': [{'id': 'kept'}]})
            B.observe(root, [inbox], 3, clock=0)
            doc = json.loads(manifest.read_text())
            self.assertIs(doc['archive_complete'], False)
            self.assertEqual(doc['expected_takeout_parts'], 3)
            self.assertEqual(doc['films'], [{'id': 'kept'}])
            mtime = manifest.stat().st_mtime_ns
            B.observe(root, [inbox], 3, clock=1)
            self.assertEqual(manifest.stat().st_mtime_ns, mtime)

    def test_mixed_exports_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / 'takeout-one-001.zip').write_bytes(b'one')
            (root / 'takeout-two-002.zip').write_bytes(b'two')
            with self.assertRaisesRegex(ValueError, 'Multiple'):
                B.observe(root, [root], 2, clock=0)

    def test_real_cross_part_metadata_and_completeness(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve(); inbox = root / 'inbox'; inbox.mkdir()
            film = root / 'fixture.mp4'
            subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=160x90:rate=24:duration=1', '-c:v', 'libx264', str(film)], check=True)
            with zipfile.ZipFile(inbox / 'takeout-fixture-001.zip', 'w') as z:
                z.write(film, 'Takeout/videos/Fixture.mp4')
            with zipfile.ZipFile(inbox / 'takeout-fixture-002.zip', 'w') as z:
                z.writestr('Takeout/videos/Fixture.mp4.json', json.dumps({'title': 'Reconciled title', 'videoId': 'abcdefghijk'}))
            B.observe(root, [inbox], 2, clock=0)
            with patch.object(B.time, 'time', return_value=61):
                state, code = B.run('import', [inbox], root, 2)
            self.assertEqual(code, 0); self.assertTrue(state['complete'])
            doc = json.loads((root / '.film-editor/archive/manifest.json').read_text())
            self.assertEqual(doc['films'][0]['title'], 'Reconciled title')
            self.assertEqual(len(doc['films']), 1)

    def test_catalogue_rejects_manifest_escape_before_probe(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            production = root / '01 - Film Library/Fixture'
            V.write_json(production / 'manifest.json', {'schema_version': 1, 'status': 'verified',
                         'file_count': 1, 'total_bytes': 7,
                         'entries': [{'path': 'exports/../../outside.mov', 'size': 7, 'sha256': '0' * 64}]})
            with patch.object(C.T, 'probe') as probe:
                with self.assertRaises(V.VaultError):
                    C.collect(root)
                probe.assert_not_called()

    def test_collect_production_and_historical_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve(); production = root / '01 - Film Library/Travel/Fixture'
            (production / 'data/exports').mkdir(parents=True)
            media = production / 'data/exports/Fixture_YT.mp4'
            media.write_bytes(b'fixture')
            V.write_json(production / 'manifest.json', {'schema_version': 1, 'status': 'verified', 'file_count': 1, 'total_bytes': 7, 'entries': [{'path': 'exports/Fixture_YT.mp4', 'size': 7, 'sha256': V.sha256(media)}]})
            with patch.object(C.T, 'probe', return_value={'width': 1920, 'height': 1080, 'duration': 1}):
                films, assets = C.collect(root)
            self.assertEqual(len(films), 1); self.assertIn('Travel', films[0]['categories'])
            self.assertTrue((root / films[0]['local_path']).is_file())
            self.assertEqual(len(assets), 1)
            V.write_json(production / '.film-editor/archive/manifest.json', {'films': [{'id': 'historical', 'title': 'History', 'local_path': 'data/exports/Fixture_YT.mp4', 'categories': []}]})
            films, _ = C.collect(root)
            self.assertEqual(films[0]['id'], 'historical')
            self.assertTrue((root / films[0]['local_path']).is_file())


if __name__ == '__main__':
    unittest.main()
