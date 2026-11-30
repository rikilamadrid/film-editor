#!/usr/bin/env python3
"""Synthetic, offline vault roundtrip and safety checks; no real disks are touched."""
import contextlib
import gzip
import importlib.util
import io
import json
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('vault', ROOT / 'scripts/vault.py')
V = importlib.util.module_from_spec(spec)
spec.loader.exec_module(V)


class VaultTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        mount_patch = patch.object(V.os.path, 'ismount', return_value=True)
        mount_patch.start()
        self.addCleanup(mount_patch.stop)
        self.root = Path(self.tmp.name).resolve()
        self.disk = self.root / 'volume'
        self.disk.mkdir()
        self.source = self.root / 'source'
        self.source.mkdir()
        (self.source / 'original.bin').write_bytes(b'original synthetic source')
        (self.source / 'empty').mkdir()
        (self.source / 'nested').mkdir()
        (self.source / 'nested' / 'edit.prproj').write_bytes(b'synthetic project bytes')
        self.identity = {'mount_point': str(self.disk), 'volume_uuid': 'synthetic-volume-uuid'}
        self.online = True
        def inspector(path):
            if not self.online:
                raise V.VaultError('volume disconnected')
            return dict(self.identity)
        self.config = self.root / 'config' / 'vault.json'
        self.vault = V.Vault(self.config, inspector=inspector)
        self.vault.register(self.disk)

    def test_copy_first_roundtrip_with_checksums_and_empty_directory(self):
        before = V.sha256(self.source / 'original.bin')
        result = self.vault.archive(self.source, 'films/fixture-v01')
        self.assertEqual(result['file_count'], 2)
        self.assertTrue(result['originals_retained'])
        self.assertEqual(V.sha256(self.source / 'original.bin'), before)
        self.assertEqual(self.vault.verify('films/fixture-v01')['status'], 'verified')
        restored = self.root / 'restored'
        self.vault.restore('films/fixture-v01', restored)
        self.assertEqual(V.sha256(restored / 'original.bin'), before)
        self.assertTrue((restored / 'empty').is_dir())
        self.assertEqual((restored / 'nested/edit.prproj').read_bytes(), b'synthetic project bytes')
        self.assertTrue((self.disk / 'films/fixture-v01/data/original.bin').exists())
        self.vault.restore('films/fixture-v01', restored)
        self.assertEqual(self.vault.archive(self.source, 'films/fixture-v01')['status'], 'archived')

    def test_absent_and_swapped_volume_fail_without_creating_paths(self):
        missing = self.root / 'not-mounted'
        with self.assertRaises(V.VaultError):
            self.vault.register(missing)
        self.assertFalse(missing.exists())
        self.online = False
        with self.assertRaisesRegex(V.VaultError, 'disconnected'):
            self.vault.archive(self.source, 'blocked')
        self.assertFalse((self.disk / 'films').exists())
        self.online = True
        self.identity['volume_uuid'] = 'different-disk'
        with self.assertRaisesRegex(V.VaultError, 'swapped'):
            self.vault.status()
        self.assertFalse((self.disk / 'films').exists())

    def test_sentinel_mismatch_blocks_and_registration_is_idempotent(self):
        first = self.vault.register(self.disk)
        self.assertEqual(first['vault_id'], self.vault.status()['vault_id'])
        marker = self.disk / V.MARKER
        doc = json.loads(marker.read_text())
        doc['vault_id'] = 'another-vault'
        marker.write_text(json.dumps(doc))
        with self.assertRaisesRegex(V.VaultError, 'marker'):
            self.vault.status()
        with self.assertRaisesRegex(V.VaultError, 'another vault'):
            self.vault.register(self.disk)

    def test_resume_partial_transfer(self):
        real_copy = self.vault.copy_entries
        def interrupted(source, destination, entries, dirs, symlinks=()):
            real_copy(source, destination, entries[:1], dirs, symlinks)
            raise V.VaultError('simulated interruption')
        with patch.object(self.vault, 'copy_entries', side_effect=interrupted):
            with self.assertRaisesRegex(V.VaultError, 'interruption'):
                self.vault.archive(self.source, 'partial')
        partial = self.disk / 'partial/data/nested/edit.prproj'
        self.assertTrue(partial.exists())
        # A hard-killed process may leave its tool temporary outside payload; resume ignores it.
        orphan = self.disk / 'partial/.vault-copy-interrupted'
        orphan.write_bytes(b'incomplete staging bytes')
        inode = partial.stat().st_ino
        self.assertEqual(self.vault.archive(self.source, 'partial')['status'], 'archived')
        self.assertEqual(partial.stat().st_ino, inode)
        self.assertEqual(self.vault.verify('partial')['file_count'], 2)

    def test_conflicts_and_changed_source_are_never_overwritten(self):
        self.vault.archive(self.source, 'conflict')
        archived = self.disk / 'conflict/data/original.bin'
        archived.write_bytes(b'tampered')
        with self.assertRaisesRegex(V.VaultError, 'conflict'):
            self.vault.archive(self.source, 'conflict')
        self.assertEqual(archived.read_bytes(), b'tampered')
        with self.assertRaisesRegex(V.VaultError, 'integrity'):
            self.vault.verify('conflict')
        (self.source / 'original.bin').write_bytes(b'new source edition')
        with self.assertRaisesRegex(V.VaultError, 'changed source'):
            self.vault.archive(self.source, 'conflict')
        self.assertEqual(archived.read_bytes(), b'tampered')

    def test_restore_conflict_preflight_preserves_every_file(self):
        self.vault.archive(self.source, 'restore')
        dest = self.root / 'restore'
        dest.mkdir()
        (dest / 'original.bin').write_bytes(b'unrelated local original')
        with self.assertRaisesRegex(V.VaultError, 'conflict'):
            self.vault.restore('restore', dest)
        self.assertFalse((dest / 'nested').exists())
        self.assertEqual((dest / 'original.bin').read_bytes(), b'unrelated local original')

    def test_source_and_destination_symlinks_and_traversal_are_rejected(self):
        (self.root / 'outside').write_bytes(b'outside')
        (self.source / 'link').symlink_to(self.root / 'outside')
        with self.assertRaisesRegex(V.VaultError, 'symlink'):
            self.vault.archive(self.source, 'links')
        (self.source / 'link').unlink()
        outside = self.root / 'outside'
        outside.unlink()
        outside.mkdir()
        (self.disk / 'links').symlink_to(outside, target_is_directory=True)
        with self.assertRaises(V.VaultError):
            self.vault.archive(self.source, 'links')
        self.assertEqual(list(outside.iterdir()), [])
        for value in ('../escape', '/absolute', 'C:/escape', 'foo\\bar'):
            with self.assertRaises(V.VaultError):
                V.safe_relative(value)

    def test_data_extra_files_and_symlinks_fail_verification(self):
        self.vault.archive(self.source, 'verify')
        data = self.disk / 'verify/data'
        (data / 'extra').write_text('untracked')
        with self.assertRaisesRegex(V.VaultError, 'file count'):
            self.vault.verify('verify')
        (data / 'extra').unlink()
        (data / 'extra').symlink_to(self.source / 'original.bin')
        with self.assertRaisesRegex(V.VaultError, 'symlink'):
            self.vault.verify('verify')

    def test_internal_symlinks_preserved_external_adapter_explicitly_excluded(self):
        (self.source / 'AGENTS.md').symlink_to('original.bin')
        adapter = self.source / 'adapter'
        (self.root / 'global-skill').mkdir()
        adapter.symlink_to(self.root / 'global-skill')
        with self.assertRaisesRegex(V.VaultError, 'explicit --exclude'):
            self.vault.archive(self.source, 'adapters')
        self.vault.archive(self.source, 'adapters', exclude=['adapter'])
        manifest = json.loads((self.disk / 'adapters/manifest.json').read_text())
        self.assertEqual(manifest['symlinks'], [{'path': 'AGENTS.md', 'target': 'original.bin'}])
        self.assertEqual(manifest['exclusions'][0]['path'], 'adapter')
        self.assertEqual(manifest['exclusions'][0]['target'], str(self.root / 'global-skill'))
        restored = self.root / 'restored-links'
        self.vault.restore('adapters', restored)
        self.assertTrue((restored / 'AGENTS.md').is_symlink())
        self.assertEqual((restored / 'AGENTS.md').read_bytes(), b'original synthetic source')
        self.assertFalse((restored / 'adapter').exists())
        self.assertEqual(self.vault.verify('adapters')['status'], 'verified')

    def test_excluding_internal_link_target_is_refused(self):
        (self.source / 'AGENTS.md').symlink_to('original.bin')
        with self.assertRaisesRegex(V.VaultError, 'excluded|dangling'):
            self.vault.archive(self.source, 'excluded-target', exclude=['original.bin'])
        self.assertFalse((self.disk / 'excluded-target').exists())

    def test_verify_detects_missing_empty_directory_and_dangling_link(self):
        (self.source / 'AGENTS.md').symlink_to('original.bin')
        self.vault.archive(self.source, 'structure')
        data = self.disk / 'structure/data'
        (data / 'empty').rmdir()
        with self.assertRaisesRegex(V.VaultError, 'directory'):
            self.vault.verify('structure')
        (data / 'empty').mkdir()
        (data / 'AGENTS.md').unlink()
        (data / 'AGENTS.md').symlink_to('absent.bin')
        with self.assertRaises(V.VaultError):
            self.vault.verify('structure')

    def test_unreadable_source_walk_fails_closed(self):
        def unreadable(*args, **kwargs):
            if kwargs.get('onerror'):
                kwargs['onerror'](PermissionError('synthetic unreadable folder'))
            return iter(())
        with patch.object(V.os, 'walk', side_effect=unreadable):
            with self.assertRaisesRegex(V.VaultError, 'unreadable'):
                self.vault.archive(self.source, 'unreadable')
        self.assertFalse((self.disk / 'unreadable').exists())

    def test_identity_cache_keeps_mount_checks_and_inspects_uuid_at_boundaries(self):
        with patch.object(self.vault, 'inspector', wraps=self.vault.inspector) as inspect:
            self.vault.archive(self.source, 'cached')
        self.assertLessEqual(inspect.call_count, 3)
        with self.assertRaisesRegex(V.VaultError, 'disconnected'):
            with self.vault.locked():
                with patch.object(V.os.path, 'ismount', return_value=False):
                    self.vault.connected()

    def test_unrelated_archive_folder_is_not_adopted(self):
        folder = self.disk / 'unrelated'
        folder.mkdir(parents=True)
        (folder / 'personal.txt').write_text('retain')
        with self.assertRaisesRegex(V.VaultError, 'unrelated data'):
            self.vault.archive(self.source, 'unrelated')
        self.assertEqual((folder / 'personal.txt').read_text(), 'retain')

    def test_volume_inspector_requires_real_mount_uuid(self):
        completed = subprocess.CompletedProcess([], 0, plistlib.dumps({'MountPoint': str(self.disk), 'VolumeUUID': 'TEST-UUID'}))
        with patch.object(V.sys, 'platform', 'darwin'), patch.object(V.subprocess, 'run', return_value=completed), \
                patch.object(V.os.path, 'ismount', return_value=True):
            self.assertEqual(V.volume_identity(self.disk)['volume_uuid'], 'test-uuid')
        with patch.object(V.sys, 'platform', 'darwin'), patch.object(V.subprocess, 'run', return_value=completed), \
                patch.object(V.os.path, 'ismount', return_value=False):
            with self.assertRaisesRegex(V.VaultError, 'not mounted'):
                V.volume_identity(self.disk)
        missing_uuid = subprocess.CompletedProcess([], 0, plistlib.dumps({'MountPoint': str(self.disk)}))
        with patch.object(V.sys, 'platform', 'darwin'), patch.object(V.subprocess, 'run', return_value=missing_uuid):
            with self.assertRaisesRegex(V.VaultError, 'UUID'):
                V.volume_identity(self.disk)
        linux = subprocess.CompletedProcess([], 0, json.dumps({'filesystems': [{'target': str(self.disk), 'uuid': 'linux-uuid'}]}))
        with patch.object(V.sys, 'platform', 'linux'), patch.object(V.subprocess, 'run', return_value=linux), \
                patch.object(V.os.path, 'ismount', return_value=True):
            self.assertEqual(V.volume_identity(self.disk)['volume_uuid'], 'linux-uuid')

    def test_read_only_premiere_dependency_scan_gzip_and_xml(self):
        media = self.root / 'media clip.mov'
        media.write_bytes(b'synthetic media')
        project = self.source / 'scan.prproj'
        xml = ('<Project><FilePath>' + str(media) + '</FilePath><RelativePath>../missing.wav</RelativePath>'
               '<ActualMediaFilePath>C:\\source\\clip.mp4</ActualMediaFilePath>'
               '<PathURL>' + media.as_uri() + '</PathURL></Project>').encode()
        project.write_bytes(gzip.compress(xml))
        before = project.read_bytes()
        report = V.dependencies(project)
        self.assertEqual(report['dependency_count'], 4)
        self.assertEqual(report['missing_count'], 2)
        self.assertEqual(project.read_bytes(), before)
        plain = self.source / 'plain.prproj'
        plain.write_bytes(xml)
        self.assertEqual(V.dependencies(plain)['missing_count'], 2)
        output = self.root / 'dependency-report.json'
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(V.main(['dependencies', str(project), '--output', str(output)]), 0)
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(V.main(['dependencies', str(project), '--output', str(output)]), 1)
        self.assertEqual(project.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
