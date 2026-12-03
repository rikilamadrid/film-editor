import json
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
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {'SPLICE87_HOME': d}, clear=False):
            (Path(d) / 'storage.json').write_text(json.dumps({'scratch': '/Volumes/X/scratch', 'junk': 1}))
            self.assertEqual(S.volumes(), {'scratch': '/Volumes/X/scratch'})
            with mock.patch.dict(os.environ, {'SPLICE87_MEDIA_CACHE': '/Volumes/Y'}):
                self.assertEqual(S.volumes()['media_cache'], '/Volumes/Y')


class Holding(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = Path(self.tmp.name) / 'prod'
        for d in ('exports/superseded', 'graphics/a', '00 Source'):
            (self.p / d).mkdir(parents=True)
        for i in range(4):
            f = self.p / 'exports/superseded' / ('v%d.mp4' % i)
            f.write_bytes(b'x' * 100)
            os.utime(f, (1000 + i, 1000 + i))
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
        (self.p / 'graphics/a/manifest.json').write_text(json.dumps({'spec_key': key}))
        self.assertEqual(S.reuse(key, [self.p / 'graphics']).name, 'a.mov')
        self.assertIsNone(S.reuse(S.spec_key(spec, 'kit2'), [self.p / 'graphics']))
        out = S.clone(self.p / 'graphics/a/a.mov', self.p / 'graphics/b/b.mov')
        self.assertEqual(out.read_bytes(), b'y' * 500)


if __name__ == '__main__':
    unittest.main()
