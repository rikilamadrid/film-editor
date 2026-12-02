#!/usr/bin/env python3
"""Synthetic offline delivery-journal tests; never contacts an Adobe application."""
import json
import plistlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import adobe_delivery as D


class DeliveryJournal(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.preset = self.root / 'synthetic.epr'
        self.preset.write_text('<synthetic/>')
        self.guard = patch.object(D, 'storage_check')
        self.guard.start()
        self.addCleanup(self.guard.stop)

    def prepare(self, job='youtube-v01', output='exports/youtube_v01.mp4'):
        return D.prepare(self.root, job, output, self.preset, 'SYNTHETIC v01', 'youtube', 1, 30)

    def submitted(self):
        self.prepare()
        return D.record_submission(self.root, 'youtube-v01', 'observed-job-123', 'Operator read Queue panel ID')

    def test_prepare_is_offline_and_never_overwrites(self):
        with patch.object(D.subprocess, 'run', side_effect=AssertionError('No app/process expected')):
            data = self.prepare()
        self.assertEqual(data['state'], 'prepared')
        self.assertFalse((self.root / data['output']).exists())
        with self.assertRaises(D.AdobeError):
            self.prepare()
        with self.assertRaises(D.AdobeError):
            self.prepare('another-job')

    def test_paths_and_existing_outputs_refused(self):
        for path in ['../escaped.mp4', str(self.root.parent / 'escaped.mp4')]:
            with self.assertRaises(D.AdobeError):
                self.prepare(output=path)
        (self.root / 'exists.mp4').write_bytes(b'preserve')
        with self.assertRaises(D.AdobeError):
            self.prepare(output='exists.mp4')
        self.assertEqual((self.root / 'exists.mp4').read_bytes(), b'preserve')

    def test_interruption_never_requeues(self):
        self.submitted()
        data = D.reconcile(self.root, 'youtube-v01')
        self.assertEqual(data['state'], 'uncertain')
        self.assertIsNone(D.inspect(self.root, 'youtube-v01')['progress'])
        with self.assertRaises(D.AdobeError):
            D.record_submission(self.root, 'youtube-v01', 'again', 'retry')
        self.assertEqual(D.reconcile(self.root, 'youtube-v01')['state'], 'uncertain')

    def test_missing_output_and_preset_change(self):
        self.prepare()
        self.preset.write_text('changed')
        with self.assertRaises(D.AdobeError):
            D.record_submission(self.root, 'youtube-v01', '123', 'manual')
        self.assertEqual(D.inspect(self.root, 'youtube-v01')['state'], 'prepared')
        with self.assertRaises(D.AdobeError):
            D.verify(self.root, 'youtube-v01')

    def test_probe_failure_preserves_evidence(self):
        self.submitted()
        output = self.root / 'exports/youtube_v01.mp4'
        output.parent.mkdir()
        output.write_bytes(b'not a video')
        with patch.object(D.subprocess, 'run', return_value=subprocess.CompletedProcess([], 1, '', 'bad container')):
            with self.assertRaises(D.AdobeError):
                D.verify(self.root, 'youtube-v01')
        self.assertEqual(D.inspect(self.root, 'youtube-v01')['state'], 'qa_failed')
        self.assertEqual(output.read_bytes(), b'not a video')

    def test_interrupted_verification_becomes_uncertain(self):
        self.submitted()
        output = self.root / 'exports/youtube_v01.mp4'
        output.parent.mkdir()
        output.write_bytes(b'fixture')
        with patch.object(D.subprocess, 'run', side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                D.verify(self.root, 'youtube-v01')
        self.assertEqual(D.inspect(self.root, 'youtube-v01')['state'], 'uncertain')

    def test_output_changed_during_qa_cannot_be_verified(self):
        self.submitted()
        output = self.root / 'exports/youtube_v01.mp4'
        output.parent.mkdir()
        output.write_bytes(b'fixture')

        def run(command, **kwargs):
            if command[0] == 'ffprobe':
                return subprocess.CompletedProcess(command, 0, json.dumps({'streams': [{'codec_type': 'video'}]}), '')
            if command[0] == sys.executable:
                qa = Path(command[3])
                (qa / (output.stem + '.qa.json')).write_text(json.dumps({'verdict': 'PASS', 'results': []}))
                output.write_bytes(b'changed-output')
            return subprocess.CompletedProcess(command, 0, '', '')

        with patch.object(D.subprocess, 'run', side_effect=run):
            with self.assertRaisesRegex(D.AdobeError, 'changed during verification'):
                D.verify(self.root, 'youtube-v01')
        self.assertEqual(D.inspect(self.root, 'youtube-v01')['state'], 'qa_failed')
        self.assertNotIn('verification', D.inspect(self.root, 'youtube-v01'))

    def verified_fixture(self):
        self.submitted()
        output = self.root / 'exports/youtube_v01.mp4'
        output.parent.mkdir()
        output.write_bytes(b'previously-verified-output')
        path = D.job_path(self.root, 'youtube-v01')
        data = D.load(path)
        data['verification'] = {'sha256': D.digest(output), 'size_bytes': output.stat().st_size,
                                'scope': 'Synthetic previous-verification fixture'}
        D.transition(path, data, 'verified', 'Synthetic prior QA result')
        return output, path

    def test_inspect_missing_verified_output_is_unverified(self):
        output, path = self.verified_fixture()
        output.unlink()
        view = D.inspect(self.root, 'youtube-v01')
        self.assertEqual(view['state'], 'unverified')
        self.assertEqual(view['recorded_state'], 'verified')
        self.assertFalse(view['verification_current'])
        self.assertFalse(view['output_exists'])
        self.assertNotIn('verification', view)
        self.assertEqual(len(view['previous_verifications']), 1)
        self.assertEqual(D.load(path)['state'], 'verified')  # inspect is read-only

    def test_inspect_changed_verified_output_is_unverified(self):
        output, _ = self.verified_fixture()
        self.assertTrue(D.inspect(self.root, 'youtube-v01')['verification_current'])
        # Same length is insufficient: freshness compares the recorded digest too.
        output.write_bytes(b'X' * output.stat().st_size)
        view = D.inspect(self.root, 'youtube-v01')
        self.assertEqual(view['state'], 'unverified')
        self.assertFalse(view['verification_current'])
        self.assertNotIn('verification', view)
        self.assertIn('changed since verification', view['freshness_note'])

    def test_reverify_missing_output_invalidates_recorded_success(self):
        output, path = self.verified_fixture()
        output.unlink()
        with patch.object(D.subprocess, 'run', side_effect=AssertionError('No QA process expected')):
            with self.assertRaisesRegex(D.AdobeError, 'Output is missing'):
                D.verify(self.root, 'youtube-v01')
        data = D.load(path)
        self.assertEqual(data['state'], 'qa_failed')
        self.assertNotIn('verification', data)
        self.assertEqual(len(data['previous_verifications']), 1)
        self.assertEqual(D.inspect(self.root, 'youtube-v01')['state'], 'qa_failed')

    def test_version_gate_before_any_app_operation(self):
        bundles = []
        for name, version in [('premiere', '26.3.0'), ('encoder', '27.0.0')]:
            bundle = self.root / name
            (bundle / 'Contents').mkdir(parents=True)
            (bundle / 'Contents/Info.plist').write_bytes(plistlib.dumps({'CFBundleShortVersionString': version}))
            bundles.append(bundle)
        with self.assertRaises(D.AdobeError):
            D.compatible_versions(*bundles)
        (bundles[0] / 'Contents/Info.plist').write_bytes(plistlib.dumps({'CFBundleShortVersionString': '27.0.0'}))
        self.assertEqual(D.compatible_versions(*bundles)['live_dynamic_link'], 'unverified')

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'ffmpeg and ffprobe required')
    def test_real_synthetic_export_passes_existing_qa(self):
        self.submitted()
        out = self.root / 'exports/youtube_v01.mp4'
        out.parent.mkdir()
        subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
                        'testsrc2=s=1920x1080:r=30:d=1', '-an', '-c:v', 'libx264', '-preset', 'ultrafast',
                        '-pix_fmt', 'yuv420p', '-color_primaries', 'bt709', '-color_trc', 'bt709',
                        '-colorspace', 'bt709', str(out)], check=True)
        result = D.verify(self.root, 'youtube-v01')
        self.assertEqual(result['state'], 'verified')
        self.assertEqual(result['verification']['sha256'], D.digest(out))
        self.assertIsNone(result['progress'])
        self.assertTrue(result['verification']['qa_report'])


if __name__ == '__main__':
    unittest.main()
