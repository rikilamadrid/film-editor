import json
import hashlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import adobe_common as A
import storage_plan as S


class Estimate(unittest.TestCase):
    def test_alpha_render_matches_measurement(self):
        est = S.estimate('prores4444_alpha', 15.93)
        self.assertAlmostEqual(est['output_bytes'] / 1e6, 688 * 1.0, delta=40)  # measured 688 MB

    def test_scales_with_pixels_and_fps(self):
        a = S.estimate('h264_delivery', 10)['output_bytes']
        self.assertAlmostEqual(S.estimate('h264_delivery', 10, 3840, 2160, 30)['output_bytes'] / a, 4, places=2)
        self.assertAlmostEqual(S.estimate('h264_delivery', 10, 1920, 1080, 60)['output_bytes'] / a, 2, places=2)

    def test_unknown_workload_refused(self):
        with self.assertRaises(ValueError):
            S.estimate('mystery', 1)

    def test_requirement_never_below_headroom(self):
        self.assertGreaterEqual(S.required_free(S.estimate('h264_delivery', 1)), S.HEADROOM)

    def test_legacy_floor_without_workload(self):
        with mock.patch('shutil.disk_usage') as du:
            du.return_value.free = 59 * S.GiB
            self.assertFalse(S.check('/')['ok'])


class Gate(unittest.TestCase):
    def test_declared_workload_replaces_universal_floor(self):
        est = S.estimate('prores4444_alpha', 16)
        with mock.patch('shutil.disk_usage') as du:
            du.return_value.free = 40 * S.GiB
            with self.assertRaises(A.AdobeError):
                A.storage_check('/', 512 * 1024**2)  # old rule: refused
            A.storage_check('/', 512 * 1024**2, S.required_free(est))  # sized to the job: allowed
            du.return_value.free = 19 * S.GiB
            with self.assertRaises(A.AdobeError):  # below the OS headroom is still refused
                A.storage_check('/', 512 * 1024**2, S.required_free(est))


class Volumes(unittest.TestCase):
    def test_private_config_and_env(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {'FILM_EDITOR_HOME': d}, clear=False):
            (Path(d) / 'storage.json').write_text(json.dumps({'scratch': '/Volumes/X/scratch', 'junk': 1}))
            self.assertEqual(S.volumes(), {'scratch': '/Volumes/X/scratch'})
            with mock.patch.dict(os.environ, {'SPLICE87_MEDIA_CACHE': '/Volumes/Y'}):
                self.assertEqual(S.volumes()['media_cache'], '/Volumes/Y')


class Holding(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = Path(self.tmp.name) / 'prod'
        patcher = mock.patch.dict(os.environ, {'FILM_EDITOR_HOME': str(Path(self.tmp.name) / 'home')})
        patcher.start()
        self.addCleanup(patcher.stop)
        for d in ('exports/superseded', 'exports/qa', 'graphics/a', '00 Source'):
            (self.p / d).mkdir(parents=True)
        (self.p / 'fixture.prproj').write_bytes(b'<PremiereData/>')
        for i in range(4):
            f = self.p / 'exports/superseded' / ('v%d.mp4' % i)
            f.write_bytes(b'x' * 100)
            os.utime(f, (1000 + i, 1000 + i))
            (self.p / 'exports/qa' / f'v{i}.qa.json').write_text(json.dumps({
                'edition': {'format': 'test', 'version': f'v{i + 1:02d}'},
                'sha256': hashlib.sha256(f.read_bytes()).hexdigest(),
                'results': [{'level': 'PASS', 'check': 'decode'}]}))
        (self.p / 'graphics/a/a.mov').write_bytes(b'y' * 500)
        (self.p / '00 Source/c.mov').write_bytes(b'z' * 900)

    def tearDown(self):
        self.tmp.cleanup()

    def test_report_by_category(self):
        r = S.report(self.p)['by_category']
        self.assertEqual((r['source'], r['graphics'], r['exports-superseded']), (900, 500, 400))

    def test_retention_keeps_newest(self):
        plan = S.retention_plan(self.p, keep=2)
        self.assertEqual(sorted(Path(x['path']).name for x in plan), ['v0.mp4', 'v1.mp4'])

    def test_hold_and_restore_roundtrip(self):
        hold = self.p / '.holding'
        S.hold([x['path'] for x in S.retention_plan(self.p, 2)], hold)
        self.assertFalse((self.p / 'exports/superseded/v0.mp4').exists())
        self.assertEqual(S.restore(hold)['restored'], 2)
        self.assertEqual((self.p / 'exports/superseded/v0.mp4').read_bytes(), b'x' * 100)

    def test_restore_never_overwrites(self):
        hold = self.p / '.holding'
        S.hold([str(self.p / 'exports/superseded/v0.mp4')], hold)
        (self.p / 'exports/superseded/v0.mp4').write_bytes(b'new')
        self.assertEqual(S.restore(hold)['blocked'], 1)
        self.assertEqual((self.p / 'exports/superseded/v0.mp4').read_bytes(), b'new')

    def test_cache_reuse_and_clone(self):
        spec = self.p / 'graphics/a/spec.json'
        spec.write_text('{"t":1}')
        key = S.spec_key(spec, 'kit1')
        (self.p / 'graphics/a/partial.mov').write_bytes(b'')
        S.record_render(self.p / 'graphics/a/a.mov', key)
        self.assertEqual(S.reuse(key, [self.p / 'graphics']).name, 'a.mov')
        (self.p / 'graphics/a/a.mov').write_bytes(b'tampered!')  # size/hash no longer match: never reused
        self.assertIsNone(S.reuse(key, [self.p / 'graphics']))
        (self.p / 'graphics/a/a.mov').write_bytes(b'y' * 500)
        S.record_render(self.p / 'graphics/a/a.mov', key)
        self.assertIsNone(S.reuse(S.spec_key(spec, 'kit2'), [self.p / 'graphics']))
        out = S.clone(self.p / 'graphics/a/a.mov', self.p / 'graphics/b/b.mov')
        self.assertEqual(out.read_bytes(), b'y' * 500)


class ReviewRegressions(Holding):
    def test_hold_same_name_twice_keeps_both(self):
        hold, f = self.p / '.h', self.p / 'exports/superseded/v0.mp4'
        S.hold([f], hold)
        f.write_bytes(b'second')
        S.hold([f], hold)
        self.assertEqual(sorted(p.read_bytes() for p in hold.iterdir() if p.name != 'manifest.json'), [b'second', b'x' * 100])
        self.assertEqual(len(json.loads((hold / 'manifest.json').read_text())), 2)

    def test_hold_validates_everything_before_moving(self):
        good = self.p / 'exports/superseded/v0.mp4'
        with self.assertRaises(ValueError):
            S.hold([good, self.p / 'missing.mov'], self.p / '.h')
        self.assertTrue(good.exists())
        with self.assertRaises(ValueError):
            S.hold([good, good], self.p / '.h')
        self.assertTrue(good.exists())

    def test_relative_paths_are_stored_absolute(self):
        cwd = os.getcwd()
        os.chdir(self.p)
        try:
            S.hold(['exports/superseded/v0.mp4'], self.p / '.h')
        finally:
            os.chdir(cwd)
        self.assertTrue(Path(json.loads((self.p / '.h/manifest.json').read_text())[0]['original']).is_absolute())

    def test_restore_ignores_a_tampered_held_path_and_survives_missing_files(self):
        hold = self.p / '.h'
        S.hold([self.p / 'exports/superseded/v0.mp4', self.p / 'exports/superseded/v1.mp4'], hold)
        entries = json.loads((hold / 'manifest.json').read_text())
        outside = self.p / 'graphics/a/a.mov'
        entries[0]['held'] = '../graphics/a/a.mov'  # tries to relocate a file outside the holding folder
        (hold / 'manifest.json').write_text(json.dumps(entries))
        r = S.restore(hold)
        self.assertTrue(outside.exists())
        self.assertEqual((r['restored'], r['blocked']), (1, 1))
        self.assertEqual(len(json.loads((hold / 'manifest.json').read_text())), 1)

    def test_bad_estimates_cannot_lower_the_gate(self):
        for bad in (dict(workload='prores4444_alpha', seconds=-1000), dict(workload='prores4444_alpha', seconds=1, width=-1920)):
            with self.assertRaises(ValueError):
                S.estimate(**bad)
        with self.assertRaises(ValueError):
            S.required_free({'output_bytes': -10 * S.GiB, 'scratch_bytes': 0})
        self.assertGreaterEqual(S.required_free(S.estimate('script_light')), S.HEADROOM)

    def test_symlinked_category_is_not_followed(self):
        outside = Path(self.tmp.name) / 'elsewhere'
        outside.mkdir()
        (outside / 'big.bin').write_bytes(b'q' * 4000)
        (self.p / 'footage').symlink_to(outside)
        self.assertNotIn(4000, S.report(self.p)['by_category'].values())


class NoUnguardedCli(unittest.TestCase):
    def test_the_command_line_has_no_hold_or_restore_of_arbitrary_paths(self):
        import subprocess
        for cmd in ('hold', 'restore'):
            r = subprocess.run([sys.executable, str(Path(S.__file__)), cmd, '--holding', '/nonexistent', '/etc/hosts'],
                               capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn('invalid choice', r.stderr)
        self.assertFalse(Path('/nonexistent').exists())


class LightweightOperations(unittest.TestCase):
    def test_script_jobs_declare_a_light_workload_and_pass_at_30_gib(self):
        est = S.estimate('script_light')
        with mock.patch('shutil.disk_usage') as du:
            du.return_value.free = 30 * S.GiB
            A.storage_check('/', 0, S.required_free(est))          # a Photoshop cover or AE project build
            with self.assertRaises(A.AdobeError):
                A.storage_check('/', 0)                              # the old universal rule would have refused
            du.return_value.free = 21 * S.GiB
            with self.assertRaises(A.AdobeError):                    # still guarded: headroom plus the job
                A.storage_check('/', 0, S.required_free(est))

    def test_run_script_uses_light_estimate_by_default(self):
        import tempfile
        seen = {}

        class Stop(Exception):
            pass

        def fake(app, out, reserve=0, estimate=None):
            seen['estimate'] = estimate
            raise Stop

        with tempfile.TemporaryDirectory() as d:
            (Path(d) / 'build.jsx').write_text('1')
            with mock.patch.object(A, 'application_operation', fake), self.assertRaises(Stop):
                A.run_script('photoshop', Path(d) / 'build.jsx', d)
        self.assertEqual(seen['estimate']['workload'], 'script_light')


if __name__ == '__main__':
    unittest.main()
