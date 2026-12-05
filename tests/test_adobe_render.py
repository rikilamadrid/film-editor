#!/usr/bin/env python3
"""Renderer safety tests: synthetic packages and mocked processes; no Adobe access."""
import hashlib
import json
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import adobe_ae as AE
import adobe_common as C
import adobe_render as R
import session
sys.path.insert(0, str(Path(__file__).resolve().parent))
from adobe_attest import sign_transport  # noqa: E402


class NativeRenderer(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.package = AE.build('kinetic_type', self.root / 'package')
        self.config = AE.validate('kinetic_type')
        self.movie = self.package / 'composition.mov'
        self.project = self.package / 'composition.aep'
        self.project.write_bytes(b'SYNTHETIC AEP FIXTURE ONLY')
        self.project_digest = hashlib.sha256(self.project.read_bytes()).hexdigest()
        self.evidence = {'status': 'native-created', 'queued': True, 'rendered': False,
                         'layers': 2, 'title_position_keys': 4, 'title_opacity_keys': 4,
                         'width': 640, 'height': 360, 'fps': 24, 'duration': 3,
                         'project_sha256': self.project_digest}
        (self.package / 'ae-evidence.json').write_text(json.dumps(self.evidence))
        # Valid IHDR fixture for creation-readback checks; never treated as a visual review.
        ihdr = b'IHDR' + struct.pack('>IIBBBBB', 640, 360, 8, 6, 0, 0, 0)
        png = b'\x89PNG\r\n\x1a\n' + struct.pack('>I', 13) + ihdr + struct.pack('>I', zlib.crc32(ihdr) & 0xffffffff)
        (self.package / 'poster.png').write_bytes(png)
        sign_transport(self.package, 'after-effects')
        (self.package / 'native-verification.json').write_text(json.dumps({
            'schema': 1, 'status': 'native-verified', 'app': 'after-effects', 'config': self.config,
            'project_sha256': self.project_digest, 'evidence': self.evidence,
            'script_sha256': hashlib.sha256((self.package / 'build.jsx').read_bytes()).hexdigest()}))
        self.probe = {'streams': [{'codec_type': 'video', 'width': 640, 'height': 360,
                                   'avg_frame_rate': '24/1', 'pix_fmt': 'argb'}],
                      'format': {'duration': '3'}}
        for target, name, value in [(C, 'data_home', lambda: self.root / 'runtime'),
                                     (C, 'storage_check', None),
                                     (session, 'environment', {'pid': 4242, 'harness': 'synthetic'}),
                                     (session, 'require_authorised', True)]:
            if name == 'data_home':
                stub = patch.object(target, name, side_effect=value)
            else:
                stub = patch.object(target, name, return_value=value)
            stub.start()
            self.addCleanup(stub.stop)

    def run_process(self, command, **kwargs):
        if command[0] == 'synthetic-aerender':
            self.assertEqual(command[command.index('-output') + 1], str(self.movie))
            self.movie.write_bytes(b'SYNTHETIC MOV FIXTURE ONLY')
            return subprocess.CompletedProcess(command, 0)
        if command[0] == 'ffprobe':
            return subprocess.CompletedProcess(command, 0, json.dumps(self.probe), '')
        if command[0] == 'ffmpeg':
            return subprocess.CompletedProcess(command, 0, b'', b'')
        self.fail('Unexpected process: ' + repr(command))

    def assert_uncertain(self):
        lease = self.root / 'runtime/leases/after-effects.json'
        self.assertEqual(json.loads(lease.read_text())['state'], 'uncertain')
        self.assertFalse((self.package / 'render-evidence.json').exists())

    def test_missing_native_evidence_refuses_before_renderer(self):
        self.evidence['queued'] = False
        native=json.loads((self.package / 'native-verification.json').read_text())
        native['evidence']=self.evidence
        (self.package / 'native-verification.json').write_text(json.dumps(native))
        with patch.object(R.subprocess, 'run') as process:
            with self.assertRaises(C.AdobeError):
                R.render(self.package, renderer='synthetic-aerender')
        process.assert_not_called()
        self.assertFalse((self.root / 'runtime/leases/after-effects.json').exists())

    def test_existing_movie_is_preserved_without_renderer(self):
        self.movie.write_bytes(b'APPROVED EXISTING FIXTURE')
        with patch.object(R.subprocess, 'run') as process:
            with self.assertRaises(C.AdobeError):
                R.render(self.package, renderer='synthetic-aerender')
        process.assert_not_called()
        self.assertEqual(self.movie.read_bytes(), b'APPROVED EXISTING FIXTURE')

    def test_modified_recipe_refuses_before_renderer(self):
        script = self.package / 'build.jsx'
        script.write_text(script.read_text() + '\n// changed')
        with patch.object(R.subprocess, 'run') as process:
            with self.assertRaises(C.AdobeError):
                R.render(self.package, renderer='synthetic-aerender')
        process.assert_not_called()

    def test_project_changed_since_creation_refuses_before_renderer(self):
        self.project.write_bytes(b'CHANGED NATIVE PROJECT QUEUE')
        with patch.object(R.subprocess, 'run') as process:
            with self.assertRaisesRegex(C.AdobeError, 'signed transport'):     # the sealed project no longer matches
                R.render(self.package, renderer='synthetic-aerender')
        process.assert_not_called()

    def test_native_verification_config_mismatch_refuses_before_renderer(self):
        path = self.package / 'native-verification.json'
        data = json.loads(path.read_text())
        data['config']['duration'] = 7
        path.write_text(json.dumps(data))
        with patch.object(R.subprocess, 'run') as process:
            with self.assertRaises(C.AdobeError):
                R.render(self.package, renderer='synthetic-aerender')
        process.assert_not_called()

    def test_renderer_failure_preserves_uncertain_lease(self):
        with patch.object(R.subprocess, 'run', return_value=subprocess.CompletedProcess([], 3)):
            with self.assertRaises(C.AdobeError):
                R.render(self.package, renderer='synthetic-aerender')
        self.assert_uncertain()

    def test_renderer_timeout_preserves_uncertain_lease(self):
        with patch.object(R.subprocess, 'run', side_effect=subprocess.TimeoutExpired([], 600)):
            with self.assertRaises(C.AdobeError):
                R.render(self.package, renderer='synthetic-aerender')
        self.assert_uncertain()

    def test_opaque_output_is_not_accepted_as_overlay(self):
        self.probe['streams'][0]['pix_fmt'] = 'yuv420p'
        with patch.object(R.subprocess, 'run', side_effect=self.run_process):
            with self.assertRaisesRegex(C.AdobeError, 'alpha'):
                R.render(self.package, renderer='synthetic-aerender')
        self.assert_uncertain()
        self.assertTrue(self.movie.exists())

    def test_wrong_duration_does_not_claim_success(self):
        self.probe['format']['duration'] = '1'
        with patch.object(R.subprocess, 'run', side_effect=self.run_process):
            with self.assertRaisesRegex(C.AdobeError, 'duration'):
                R.render(self.package, renderer='synthetic-aerender')
        self.assert_uncertain()

    def test_malformed_rate_refuses_without_success(self):
        self.probe['streams'][0]['avg_frame_rate'] = '0/0'
        with patch.object(R.subprocess, 'run', side_effect=self.run_process):
            with self.assertRaisesRegex(C.AdobeError, 'Malformed'):
                R.render(self.package, renderer='synthetic-aerender')
        self.assert_uncertain()

    def test_nonfinite_duration_refuses_without_success(self):
        self.probe['format']['duration'] = 'NaN'
        with patch.object(R.subprocess, 'run', side_effect=self.run_process):
            with self.assertRaisesRegex(C.AdobeError, 'Malformed'):
                R.render(self.package, renderer='synthetic-aerender')
        self.assert_uncertain()

    def test_render_refuses_a_package_without_a_signed_transport(self):
        (self.package / 'transport.json').write_text(json.dumps({'state': 'returned', 'app': 'after-effects'}))
        with patch.object(R.subprocess, 'run') as process:
            with self.assertRaisesRegex(C.AdobeError, 'signed transport'):
                R.render(self.package, renderer='synthetic-aerender')
        process.assert_not_called()

    def test_decode_failure_preserves_uncertain_lease(self):
        def process(command, **kwargs):
            if command[0] == 'ffmpeg':
                raise subprocess.CalledProcessError(1, command, stderr=b'invalid frame')
            return self.run_process(command, **kwargs)
        with patch.object(R.subprocess, 'run', side_effect=process):
            with self.assertRaises(subprocess.CalledProcessError):
                R.render(self.package, renderer='synthetic-aerender')
        self.assert_uncertain()

    def test_same_metadata_replacement_after_decode_cannot_get_render_evidence(self):
        def process(command, **kwargs):
            result = self.run_process(command, **kwargs)
            if command[0] == 'ffmpeg':
                self.movie.write_bytes(b'REPLACED MOV FIXTURE ONLY!')
            return result

        with patch.object(R.subprocess, 'run', side_effect=process):
            with self.assertRaisesRegex(C.AdobeError, 'changed during probe or decode'):
                R.render(self.package, renderer='synthetic-aerender')
        self.assert_uncertain()

    def test_mock_success_writes_narrow_evidence_and_releases(self):
        with patch.object(R.subprocess, 'run', side_effect=self.run_process) as process:
            result = R.render(self.package, renderer='synthetic-aerender')
        self.assertEqual(result['state'], 'rendered-and-decoded')
        self.assertIn('alpha content not approved', result['scope'])
        self.assertEqual(result['output_sha256'], hashlib.sha256(self.movie.read_bytes()).hexdigest())
        self.assertTrue(any(c.args[0][0] == 'ffmpeg' for c in process.call_args_list))
        self.assertFalse((self.root / 'runtime/leases/after-effects.json').exists())
        self.assertEqual(json.loads((self.package / 'composition.mov.splice87.json').read_text())['status'],
                         'rendered-and-decoded')


if __name__ == '__main__':
    unittest.main()
