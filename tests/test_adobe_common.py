import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import adobe_common as A
import session


class Transport(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = patch.dict(os.environ, {'FILM_EDITOR_HOME': str(self.root / 'home')})
        self.home.start()
        self.env = patch.object(session, 'environment', return_value={'harness': 'synthetic-root'})
        self.env.start()
        self.auth = patch.object(session, 'require_authorised', return_value=True)
        self.auth_mock = self.auth.start()
        self.disk = patch.object(A, 'storage_check')
        self.disk.start()

    def tearDown(self):
        self.disk.stop(); self.auth.stop(); self.env.stop(); self.home.stop(); self.tmp.cleanup()

    def test_normal_release_and_same_app_conflict(self):
        with A.application_operation('photoshop', self.root):
            lease = self.root / 'home/leases/photoshop.json'
            self.assertEqual(json.loads(lease.read_text())['state'], 'running')
            with self.assertRaises(A.AdobeError):
                with A.application_operation('photoshop', self.root):
                    self.fail('double operator')
        self.assertFalse(lease.exists())

    def test_ambiguous_failure_cannot_be_retried(self):
        with self.assertRaises(RuntimeError):
            with A.application_operation('after-effects', self.root):
                raise RuntimeError('client lost')
        lease = self.root / 'home/leases/after-effects.json'
        self.assertEqual(json.loads(lease.read_text())['state'], 'uncertain')
        with self.assertRaises(A.AdobeError):
            with A.application_operation('after-effects', self.root):
                self.fail('must not steal')

    def test_storage_floor(self):
        self.disk.stop()
        with patch.object(A.shutil, 'disk_usage') as disk:
            disk.return_value.free = A.FLOOR + 100
            with self.assertRaises(A.AdobeError):
                with A.application_operation('photoshop', self.root):
                    self.fail('low disk')
        self.assertFalse((self.root / 'home/leases/photoshop.json').exists())
        self.disk.start()

    def test_configurable_floor_has_a_minimum(self):
        with patch.dict(os.environ, {'SPLICE87_ADOBE_FLOOR_GIB': ''}):
            self.assertEqual(A.floor(), 60 * 1024**3)
        with patch.dict(os.environ, {'SPLICE87_ADOBE_FLOOR_GIB': '40'}):
            self.assertEqual(A.floor(), 40 * 1024**3)
            self.disk.stop()
            try:
                with patch.object(A.shutil, 'disk_usage') as disk:
                    disk.return_value.free = 45 * 1024**3
                    A.storage_check(self.root)  # 45 GiB free passes a 40 GiB floor
                    disk.return_value.free = 40 * 1024**3
                    with self.assertRaises(A.AdobeError):
                        A.storage_check(self.root)  # the 512 MiB reserve still applies
            finally:
                self.disk.start()
        for bad in ('29', '10', 'nan', 'inf', 'sixty', '-5'):
            with patch.dict(os.environ, {'SPLICE87_ADOBE_FLOOR_GIB': bad}):
                with self.assertRaises(A.AdobeError, msg=bad):
                    A.floor()

    def test_unregistered_operator_does_not_claim(self):
        self.auth_mock.return_value = False
        with self.assertRaises(A.AdobeError):
            with A.application_operation('photoshop', self.root):
                self.fail('unauthorised')

    def test_script_cannot_escape_package(self):
        with self.assertRaises(A.AdobeError):
            A.run_script('photoshop', self.root / 'outside.jsx', self.root / 'package')

    def test_verification_failure_retains_application_lease(self):
        import subprocess
        script = self.root / 'build.jsx'
        script.write_text('fixed generated program')
        def failed_readback():
            lease = self.root / 'home/leases/photoshop.json'
            self.assertEqual(json.loads(lease.read_text())['state'], 'running')
            raise A.AdobeError('native readback missing')
        with patch.object(A.subprocess, 'run', side_effect=lambda command, **kw: subprocess.CompletedProcess(command,0,'true' if 'get running' in command[2] else 'returned','')):
            with self.assertRaisesRegex(A.AdobeError, 'readback'):
                A.run_script('photoshop',script,self.root,verify=failed_readback)
        lease = self.root / 'home/leases/photoshop.json'
        self.assertEqual(json.loads(lease.read_text())['state'], 'uncertain')

    def test_cold_application_never_dispatches_recipe(self):
        import subprocess
        script = self.root / 'build.jsx'; script.write_text('composition mutation')
        with patch.object(A.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, 'false', '')) as run:
            with self.assertRaisesRegex(A.AdobeError, 'not already running'):
                A.run_script('after-effects', script, self.root)
            self.assertEqual(run.call_count, 1)
            self.assertIn('get running', run.call_args.args[0][2])
        self.assertEqual(json.loads((self.root / 'home/leases/after-effects.json').read_text())['state'], 'uncertain')

    def test_exit_zero_without_marker_never_dispatches_recipe(self):
        import subprocess
        script = self.root / 'build.jsx'; script.write_text('composition mutation')
        def process(command, **kw):
            return subprocess.CompletedProcess(command, 0, 'true' if 'get running' in command[2] else '0', '')
        with patch.object(A.subprocess, 'run', side_effect=process) as run:
            with self.assertRaisesRegex(A.AdobeError, 'no readiness marker'):
                A.run_script('after-effects', script, self.root)
            self.assertEqual(run.call_count, 2)
            self.assertNotEqual(run.call_args.args[0][-1], str(script))
        self.assertFalse((self.root / 'transport.json').exists())

    def test_readiness_marker_required_before_recipe_inside_lease(self):
        import subprocess
        script = self.root / 'build.jsx'; script.write_text('composition mutation')
        calls = []
        def process(command, **kw):
            calls.append(command)
            lease = self.root / 'home/leases/after-effects.json'
            self.assertEqual(json.loads(lease.read_text())['state'], 'running')
            if 'get running' in command[2]:
                return subprocess.CompletedProcess(command, 0, 'true', '')
            if 'readiness-' in command[-1]:
                probe = Path(command[-1])
                self.assertIn('app.project.numItems', probe.read_text())
                self.assertNotIn('newProject', probe.read_text())
                probe.with_suffix('.json').write_text(json.dumps({'schema': 1, 'app': 'after-effects', 'version': '27.0x78', 'items': 0, 'saved': False}))
            return subprocess.CompletedProcess(command, 0, '0', '')
        with patch.object(A.subprocess, 'run', side_effect=process):
            A.run_script('after-effects', script, self.root)
        self.assertEqual(len(calls), 3)
        self.assertEqual(calls[-1][-1], str(script.resolve()))
        report = json.loads((self.root / 'transport.json').read_text())
        self.assertEqual(report['readiness']['version'], '27.0x78')
        self.assertFalse((self.root / 'home/leases/after-effects.json').exists())

    def test_malformed_readiness_or_timeout_never_retries(self):
        import subprocess
        for mode in ('malformed', 'timeout'):
            with self.subTest(mode=mode):
                def process(command, **kw):
                    if 'get running' in command[2]:
                        return subprocess.CompletedProcess(command, 0, 'true', '')
                    if mode == 'timeout':
                        raise subprocess.TimeoutExpired(command, 30)
                    Path(command[-1]).with_suffix('.json').write_text('{bad json')
                    return subprocess.CompletedProcess(command, 0, '0', '')
                with patch.object(A.subprocess, 'run', side_effect=process) as run:
                    with self.assertRaises(A.AdobeError):
                        A.readiness_probe('after-effects', self.root)
                    self.assertEqual(run.call_count, 2)

    def test_application_path_preserves_premiere_contract(self):
        self.assertEqual(session.application_lease_path('premiere'), session.PREMIERE_LEASE)
        self.assertEqual(session.application_lease_path('after-effects').name, 'after-effects.json')
        with self.assertRaises(ValueError):
            session.application_lease_path('../unknown')

    def test_separate_apps_may_hold_separate_leases(self):
        with A.application_operation('photoshop', self.root):
            with A.application_operation('after-effects', self.root):
                self.assertEqual(len(list((self.root/'home/leases').glob('*.json'))), 2)


if __name__ == '__main__':
    unittest.main()
