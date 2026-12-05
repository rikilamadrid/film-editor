#!/usr/bin/env python3
"""Cache and disk monitoring on synthetic folders. Read-only; no Adobe application.

    python3 tests/test_cache_watch.py
"""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
import cache_watch as cw  # noqa: E402


class Watch(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fe-cw-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_sizes_are_measured_without_following_links_and_bounded(self):
        (self.tmp / "a").mkdir()
        (self.tmp / "a" / "f").write_bytes(b"x" * 1000)
        (self.tmp / "link").symlink_to(self.tmp / "a")
        self.assertEqual(cw.tree_size(self.tmp), (1000, True))
        self.assertEqual(cw.tree_size(self.tmp, limit=0), (0, False))

    def rep(self, gb=0.0, free=500.0, roots=()):
        return dict(internal=dict(available=True, free_gb=free, path="/"), roots=list(roots),
                    caches=[dict(name="premiere-media-cache", gb=gb, exact=True)])

    def test_gate_levels(self):
        self.assertTrue(cw.gate(self.rep())["ok"])
        g = cw.gate(self.rep(gb=25))
        self.assertTrue(g["ok"] and "premiere-media-cache" in g["warns"][0])
        g = cw.gate(self.rep(gb=80))
        self.assertFalse(g["ok"])
        self.assertIn("clear it from the application", g["stops"][0])
        self.assertFalse(cw.gate(self.rep(free=30))["ok"])

    def test_an_unavailable_root_is_a_warning_that_never_falls_back_to_internal(self):
        g = cw.gate(self.rep(roots=[dict(name="Drive", available=False, problems=["not mounted"])]))
        self.assertTrue(g["ok"])
        self.assertIn("nothing falls back to the internal disk", g["warns"][0])

    def test_an_unreadable_internal_volume_stops(self):
        rep = self.rep()
        rep["internal"] = dict(available=False, problem="gone", path="/")
        self.assertFalse(cw.gate(rep)["ok"])

    def test_report_lists_only_caches_that_exist(self):
        (self.tmp / "c").mkdir()
        (self.tmp / "c" / "f").write_bytes(b"y" * 2048)
        r = cw.report(caches={"one": self.tmp / "c", "two": self.tmp / "missing"}, internal=self.tmp)
        self.assertEqual([c["name"] for c in r["caches"]], ["one"])
        self.assertTrue(r["internal"]["available"])


if __name__ == "__main__":
    unittest.main()
