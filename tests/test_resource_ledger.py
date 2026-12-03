import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import resource_ledger as L
import storage_plan as S


class Ledger(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {'SPLICE87_HOME': self.tmp.name})
        self.env.start()
        os.environ.pop('SPLICE87_SCRATCH', None)

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def dead_owner(self, agent, production='Film', age=7 * 3600, files=None):
        d = L.scratch_for(agent, production)
        (d / 'owner.json').write_text(json.dumps({'pid': 999999, 'touched': time.time() - age}))
        for name, size in (files or {'sim.wav': 100}).items():
            (d / name).write_bytes(b'x' * size)
        return d

    def test_scratch_is_per_agent_and_owned(self):
        d = L.scratch_for('sound-1', 'Film')
        self.assertEqual(L.owner_state(d)[0], 'active')  # this process is the owner
        self.assertEqual(d.parent.name, 'Film')
        with self.assertRaises(ValueError):
            L.scratch_for('../x', 'Film')

    def test_sweep_plans_only_inactive_owners(self):
        L.scratch_for('active-agent', 'Film')
        (L.root() / 'Film' / 'active-agent' / 'mix.wav').write_bytes(b'x' * 50)
        self.dead_owner('gone-agent', files={'a.wav': 100, 'b.wav': 200})
        stray = L.root() / 'Film' / 'unmarked'
        stray.mkdir(); (stray / 'q.wav').write_bytes(b'x' * 999)   # no owner marker: never swept
        r = L.sweep()
        self.assertEqual((r['disposable_bytes'], r['files']), (300, 2))
        self.assertTrue(any('unmarked' in k['root'] for k in r['kept']))
        self.assertTrue(any('active-agent' in k['root'] for k in r['kept']))

    def test_recently_touched_owner_is_not_swept_even_if_process_gone(self):
        self.dead_owner('fresh', age=60)
        self.assertEqual(L.sweep()['files'], 0)

    def test_project_referenced_file_is_protected(self):
        self.dead_owner('gone', files={'keep_me.mov': 10, 'free.wav': 20})
        prod = Path(self.tmp.name) / 'prod'; prod.mkdir()
        (prod / 'cut.prproj').write_bytes(__import__('gzip').compress(b'<FilePath>/x/Keep_Me.mov</FilePath>'))
        r = L.sweep(prod)
        self.assertEqual(r['disposable_bytes'], 20)
        self.assertTrue(any('editable project' in k.get('reason', '') for k in r['kept']))

    def test_sweep_hold_is_reversible(self):
        d = self.dead_owner('gone', files={'a.wav': 100})
        hold = Path(self.tmp.name) / 'hold'
        r = L.sweep(hold_to=hold)
        self.assertEqual(r['held'], 1)
        self.assertFalse((d / 'a.wav').exists())
        self.assertEqual(S.restore(hold)['restored'], 1)
        self.assertEqual((d / 'a.wav').read_bytes(), b'x' * 100)

    def test_reservations_prevent_concurrent_exhaustion(self):
        with mock.patch('shutil.disk_usage') as du:
            du.return_value.free = 50 * S.GiB
            t1 = L.reserve('a', 'Film', 20 * S.GiB)
            with self.assertRaises(ValueError):
                L.reserve('b', 'Film', 20 * S.GiB)      # 50 - 20 - 20 = 10 < 20 headroom
            L.release(t1)
            L.reserve('b', 'Film', 20 * S.GiB)

    def test_dead_process_reservation_expires(self):
        with mock.patch('shutil.disk_usage') as du:
            du.return_value.free = 50 * S.GiB
            L.reserve('a', 'Film', 25 * S.GiB)
            path = S.home() / 'reservations.json'
            rows = json.loads(path.read_text()); rows[0]['pid'] = 999999
            path.write_text(json.dumps(rows))
            L.reserve('b', 'Film', 25 * S.GiB)          # the stale claim no longer counts


if __name__ == '__main__':
    unittest.main()
