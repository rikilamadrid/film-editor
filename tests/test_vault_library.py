#!/usr/bin/env python3
"""Synthetic multipart-completeness and unified-catalogue tests."""
import os as _os
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parent))
from fe_testkit import ModuleEnv  # noqa: E402
# applied while this module's tests run (setUpModule), never at import: see fe_testkit
ENV = ModuleEnv.temp_home(FILM_EDITOR_STORAGE_POLICY=_os.environ.get("FILM_EDITOR_STORAGE_POLICY") or str(_Path(__file__).resolve().parent / "fixtures" / "storage-policy-tests.json"))  # never the real journal; tests are not a low-disk production
ENV.install(globals())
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


def make_clip(path, seconds=1, colour='testsrc2'):
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', f'{colour}=size=160x90:rate=24:duration={seconds}',
                    '-c:v', 'libx264', str(path)], check=True)


def zip_part(path, members):
    with zipfile.ZipFile(path, 'w') as z:
        for name, value in members.items():
            if isinstance(value, Path):
                z.write(value, name)
            else:
                z.writestr(name, value)


def settle_and(command, sources, root, expected, **kw):
    B.observe(root, sources, expected, clock=0) if 'envelope' not in kw else None
    with patch.object(B.time, 'time', return_value=10 ** 6):
        return B.run(command, sources, root, expected, **kw)


class IncrementalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.project = self.root / 'project'; self.project.mkdir()
        self.inbox = self.root / 'inbox'; self.inbox.mkdir()
        self.clip = self.root / 'clip.mp4'; make_clip(self.clip)

    def manifest(self, root=None):
        return json.loads(((root or self.project) / '.film-editor/archive/manifest.json').read_text())

    def test_later_metadata_only_part_reconciles_earlier_film_and_records_conflicts(self):
        zip_part(self.inbox / 'takeout-fx-001.zip', {'Takeout/videos/Harbour walk.mp4': self.clip})
        state, code = settle_and('import', [self.inbox], self.project, 3)
        self.assertEqual(code, 2)  # imported, metadata unresolved
        film = self.manifest()['films'][0]
        self.assertEqual((film['title'], film['title_source']), ('Harbour walk', 'filename'))
        # Part 1 leaves the inbox; part 2 brings only metadata for that earlier film.
        (self.inbox / 'takeout-fx-001.zip').rename(self.root / 'takeout-fx-001.zip')
        zip_part(self.inbox / 'takeout-fx-002.zip', {
            'Takeout/videos/Harbour walk.mp4.json': json.dumps({'title': 'Harbour Walk at Dusk', 'videoId': 'abcdefghijk',
                                                              'publishedAt': '2019-06-01T10:00:00Z'})})
        state, code = settle_and('import', [self.inbox], self.project, 3)
        doc = self.manifest(); film = doc['films'][0]
        self.assertEqual((film['title'], film['title_source']), ('Harbour Walk at Dusk', 'metadata'))
        self.assertEqual(film['published'], '2019-06-01T10:00:00Z')
        self.assertFalse(any(u.get('reason', '').startswith('no matching') for u in doc['unresolved_assets']))
        # Part 3: a CSV row with a different date is recorded as a conflict, never applied.
        zip_part(self.inbox / 'takeout-fx-003.zip', {
            'Takeout/channel/videos.csv': 'Video ID,Title,Published\nabcdefghijk,Harbour Walk at Dusk,2020-01-01\n'})
        settle_and('import', [self.inbox], self.project, 3)
        doc = self.manifest(); film = doc['films'][0]
        self.assertEqual(film['published'], '2019-06-01T10:00:00Z')
        self.assertEqual(film['metadata_conflicts'][0]['field'], 'published')
        self.assertEqual(film['metadata_conflicts'][0]['incoming'], '2020-01-01')
        self.assertTrue(any(u.get('reason') == 'conflicting metadata' for u in doc['unresolved_assets']))
        tracker = json.loads((self.project / B.TRACKER).read_text())
        self.assertEqual(tracker['parts'][0]['state'], 'imported')  # retained although no longer visible
        self.assertFalse(tracker['parts'][0]['visible'])
        self.assertEqual(tracker['imported_parts'], [1, 2, 3])
        self.assertTrue(tracker['complete'])

    def test_duplicate_media_across_parts_is_detected_by_checksum(self):
        zip_part(self.inbox / 'takeout-fx-001.zip', {'Takeout/videos/First upload.mp4': self.clip})
        zip_part(self.inbox / 'takeout-fx-002.zip', {'Takeout/videos/Re-upload.mp4': self.clip})
        settle_and('import', [self.inbox], self.project, 2)
        doc = self.manifest()
        self.assertEqual(len(doc['films']), 1)
        self.assertEqual(len(doc['duplicates']), 1)
        self.assertEqual(len(doc['films'][0]['source_members']), 2)
        self.assertEqual(len(list((self.project / '00 - Source/takeout').glob('*.mp4'))), 1)

    def test_tracker_counts_26_parts_and_partials_without_opening_them(self):
        (self.inbox / 'takeout-fx-004.zip').write_bytes(b'complete-looking name')
        partial = self.inbox / 'Unconfirmed 123.crdownload'
        partial.write_bytes(b'active')
        partial.chmod(0)
        try:
            B.observe(self.project, [self.inbox], 26, clock=0)
            B.observe(self.project, [self.inbox], 26, clock=61)
        finally:
            partial.chmod(0o644)
        tracker = json.loads((self.project / B.TRACKER).read_text())
        self.assertEqual(len(tracker['parts']), 26)
        self.assertEqual(tracker['parts'][3]['state'], 'stable')
        self.assertEqual(tracker['active_downloads'], 1)
        self.assertEqual(len(tracker['missing_parts']), 25)
        self.assertFalse(tracker['complete'])
        self.assertEqual(partial.read_bytes(), b'active')

    def test_interrupted_import_resumes_without_duplicates(self):
        other = self.root / 'other.mp4'; make_clip(other, colour='testsrc')
        zip_part(self.inbox / 'takeout-fx-001.zip', {'Takeout/videos/A.mp4': self.clip, 'Takeout/videos/B.mp4': other})
        real = B.T.atomic_json
        calls = {'n': 0}
        def crash(path, doc):
            if Path(path).name == 'manifest.json' and doc.get('films'):
                calls['n'] += 1
                if calls['n'] == 1:
                    real(path, doc)
                    raise KeyboardInterrupt('synthetic interruption after first film')
            return real(path, doc)
        with patch.object(B.T, 'atomic_json', side_effect=crash):
            with self.assertRaises(KeyboardInterrupt):
                settle_and('import', [self.inbox], self.project, 1)
        self.assertEqual(len(self.manifest()['films']), 1)
        journal = V.Journal()
        self.assertEqual(journal.unfinished()[0]['state'], 'interrupted')
        state, code = settle_and('import', [self.inbox], self.project, 1)
        self.assertTrue(state['complete'])
        doc = self.manifest()
        self.assertEqual(len(doc['films']), 2)
        self.assertEqual(len(list((self.project / '00 - Source/takeout').glob('*.mp4'))), 2)
        self.assertEqual(journal.unfinished(), [])


    def test_completeness_survives_moving_an_imported_zip(self):
        z = self.inbox / 'takeout-fx-001.zip'
        z.write_bytes(b'PK')
        st = z.stat()
        manifest = self.project / '.film-editor/archive/manifest.json'
        V.write_json(manifest, {'schema_version': 1, 'films': [], 'archives': [
            {'path': str(z), 'name': z.name, 'bytes': st.st_size, 'mtime_ns': st.st_mtime_ns, 'integrity': 'verified'}]})
        self.assertTrue(B.observe(self.project, [self.inbox], 1, clock=0)['complete'])
        z.unlink()
        state = B.observe(self.project, [self.inbox], 1, clock=100)
        self.assertTrue(state['complete'])
        self.assertTrue(json.loads(manifest.read_text())['archive_complete'])
        self.assertTrue(json.loads((self.project / B.TRACKER).read_text())['complete'])

    def test_identity_conflict_applies_nothing_from_that_record(self):
        film = {'id': 'f1', 'title': 'Trip', 'title_source': 'metadata', 'video_id': 'AAAAAAAAAAA',
                'description': None, 'published': None, 'original_filename': 'clip.mp4',
                'source_members': [{'archive_sha256': 'x', 'member': 'Takeout/videos/clip.mp4'}]}
        manifest = {'films': [film], 'unresolved_assets': []}
        record = {'source': {'archive_sha256': 'y', 'member': 'Takeout/channel/videos.csv', 'row': 1},
                  'title': 'Trip', 'video_id': 'BBBBBBBBBBB', 'published': '2019-01-01',
                  'description': 'A different video', 'categories': [], 'filename': None}
        unresolved, _ = B.T.reconcile_existing(manifest, [record], set())
        self.assertEqual((film['description'], film['published'], film['video_id']), (None, None, 'AAAAAAAAAAA'))
        self.assertEqual(film['metadata_conflicts'][0]['applied'], False)
        self.assertEqual(unresolved[0]['fields'], ['video_id'])
        named = dict(record, video_id=None, filename='other.mp4', source=dict(record['source'], row=2))
        unresolved, _ = B.T.reconcile_existing(manifest, [named], set())
        self.assertIn('different file', unresolved[0]['reason'])
        self.assertIsNone(film['description'])

    def test_project_mode_journal_follows_config(self):
        (self.inbox / 'takeout-fx-001.zip').write_bytes(b'not a zip')
        config = self.root / 'other-home/vault.json'
        B.observe(self.project, [self.inbox], 1, clock=0)
        with patch.object(B.time, 'time', return_value=100):
            state, code = B.run('import', [self.inbox], self.project, 1, config=config)
        self.assertEqual(code, 1)
        failed = V.Journal(config.parent / V.JOURNAL).unfinished()
        self.assertEqual((failed[0]['operation'], failed[0]['state']), ('takeout-import', 'failed'))


class EnvelopeImportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.disk = self.root / 'volume'; self.disk.mkdir()
        mount = patch.object(V.os.path, 'ismount', return_value=True); mount.start(); self.addCleanup(mount.stop)
        self.online = True
        def inspector(path):
            if not self.online:
                raise V.VaultError('volume disconnected')
            return {'mount_point': str(self.disk), 'volume_uuid': 'synthetic'}
        self.vault = V.Vault(self.root / 'home/vault.json', inspector=inspector)
        self.vault.register(self.disk)
        library = self.root / 'library'; (library / 'Takeout').mkdir(parents=True)
        (library / 'Takeout/notes.txt').write_text('synthetic')
        self.rel = '01 - Film Library/YouTube Archive'
        self.vault.archive(library, self.rel)
        self.inbox = self.disk / '00 Inbox'; self.inbox.mkdir()
        clip = self.root / 'clip.mp4'; make_clip(clip)
        zip_part(self.inbox / 'takeout-fx-001.zip', {'Takeout/videos/Clip.mp4': clip})

    def test_import_beside_immutable_envelope_data_and_catalogue_sees_it(self):
        with patch.object(B.time, 'time', return_value=0):
            B.run('scan', [self.inbox], None, 1, envelope=self.rel, vault=self.vault)
        with patch.object(B.time, 'time', return_value=61):
            state, code = B.run('import', [self.inbox], None, 1, envelope=self.rel, vault=self.vault)
        self.assertTrue(state['complete'])
        envelope = self.disk / self.rel
        self.assertEqual(self.vault.verify(self.rel)['status'], 'verified')  # data/ untouched
        self.assertEqual(len(list((envelope / '00 - Source/takeout').glob('*.mp4'))), 1)
        self.assertTrue((envelope / B.TRACKER).is_file())

    def test_envelope_nested_inside_another_envelope_is_refused(self):
        nested = '01 - Film Library/YouTube Archive/data/Takeout'
        with self.assertRaisesRegex(V.VaultError, 'inside another archive'):
            B.run('scan', [self.inbox], None, 1, envelope=nested, vault=self.vault)
        self.assertFalse((self.disk / nested / '.film-editor').exists())

    def test_envelope_import_fails_closed_when_disconnected(self):
        self.online = False
        with self.assertRaisesRegex(V.VaultError, 'disconnected'):
            B.run('import', [self.inbox], None, 1, envelope=self.rel, vault=self.vault)
        self.assertFalse((self.disk / self.rel / '.film-editor').exists())
        self.online = True
        with self.assertRaisesRegex(V.VaultError, 'not found|no archive manifest'):
            B.run('scan', [self.inbox], None, 1, envelope='01 - Film Library/Absent', vault=self.vault)
        self.assertFalse((self.disk / '01 - Film Library/Absent').exists())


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

    def test_collect_envelope_under_a_folder_named_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve(); production = root / '01 - Film Library/data/Fixture'
            (production / 'data/exports').mkdir(parents=True)
            media = production / 'data/exports/Fixture_YT.mp4'
            media.write_bytes(b'fixture')
            V.write_json(production / 'manifest.json', {'schema_version': 1, 'status': 'verified', 'file_count': 1, 'total_bytes': 7, 'entries': [{'path': 'exports/Fixture_YT.mp4', 'size': 7, 'sha256': V.sha256(media)}]})
            # a manifest inside the payload (a film's own file) must still be ignored
            V.write_json(production / 'data/exports/manifest.json', {'schema_version': 1, 'status': 'verified', 'file_count': 0, 'total_bytes': 0, 'entries': []})
            with patch.object(C.T, 'probe', return_value={'width': 1920, 'height': 1080, 'duration': 1}):
                films, assets = C.collect(root)
            self.assertEqual(len(films), 1)
            self.assertEqual(len(assets), 1)


if __name__ == '__main__':
    unittest.main()
