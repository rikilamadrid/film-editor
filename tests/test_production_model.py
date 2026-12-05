#!/usr/bin/env python3
"""Production model: exact rates, frame placement, backend-independent validation, ops, digests and incremental diff.
Pure data; no application, no media, no network.

    python3 tests/test_production_model.py
"""
import copy
import json
import subprocess
import sys
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
import production_model as pm  # noqa: E402

PLAN = {
    "size": [1920, 1080], "fps": 30,
    "video": [
        {"id": "a", "src": "a.mov", "t0": 0, "t1": 2, "sourceIn": 1, "sourceOut": 3},
        {"id": "b", "src": "b.jpg", "kind": "photo", "t0": 2, "t1": 4, "box": [0, 0, 960, 1080],
         "crop_anchor": [0.5, 0.4], "keyframes": [{"prop": "scale", "t_seq": 2.5, "value": 110}]},
        {"id": "c", "src": "c.mov", "t0": 4, "t1": 5, "lumetri": {"saturation": 0}},
    ],
    "audio": [{"id": "m", "src": "music.wav", "t0": 0, "t1": 5, "gain": -8, "fout": 1.2, "env": [[0, -8], [2, -20]]}],
    "markers": [{"time": 2, "name": "hit"}],
}


def codes(findings, level=None):
    return [f["code"] for f in findings if level is None or f["level"] == level]


class Rate(unittest.TestCase):
    def test_ntsc_aliases_are_exact(self):
        self.assertEqual(pm.rate(29.97), Fraction(30000, 1001))
        self.assertEqual(pm.rate("23.976"), Fraction(24000, 1001))
        self.assertEqual(pm.rate("30000/1001"), Fraction(30000, 1001))
        self.assertEqual(pm.rate(25), 25)

    def test_invalid_rates(self):
        for bad in (0, -1, "x", "1/0"):
            with self.assertRaises(pm.PlanError):
                pm.rate(bad)

    def test_frame_at_ntsc(self):
        r = pm.rate(29.97)
        self.assertEqual(pm.frame(Fraction(1001, 30000) * 300, r), (300, 0.0))
        n, off = pm.frame(10.0, r)          # 10 s is 299.7003 frames at 29.97: not on a frame
        self.assertEqual(n, 300)
        self.assertAlmostEqual(off, float(300 - Fraction(10) * Fraction(30000, 1001)), places=9)


class Validate(unittest.TestCase):
    def test_clean_plan_has_no_errors(self):
        f = pm.validate(PLAN)
        self.assertEqual(codes(f, "error"), [])
        self.assertEqual(codes(f, "info"), ["backend-hint"])     # lumetri is reported, not refused

    def test_errors(self):
        p = copy.deepcopy(PLAN)
        p["video"][1]["id"] = "a"                                  # duplicate
        p["video"][2]["t1"] = 4                                    # empty span
        p["audio"][0]["env"] = [[-1, 0]]
        p["video"].append({"id": "x:fx:1", "src": "x.mov", "t0": 0, "t1": 1})
        p["video"].append({"id": "y", "src": "y.mov", "t0": 0, "t1": 1, "sourceIn": 0, "sourceOut": 3})
        self.assertEqual(sorted(codes(pm.validate(p), "error")),
                         sorted(["duplicate-id", "time", "envelope", "bad-id", "source-range"]))

    def test_off_frame_is_reported_not_rounded(self):
        p = copy.deepcopy(PLAN)
        p["fps"] = 29.97
        f = pm.validate(p)
        self.assertIn("off-frame", codes(f, "warning"))
        self.assertEqual(p["video"][0]["t1"], 2)                   # the plan is not modified

    def test_source_span_parity_with_native_build(self):
        """The model and the Premiere builder accept and refuse the same source spans."""
        import native_build as nb
        for out, refused in ((3.0004, False), (3.01, True), (3.0, False)):
            p = copy.deepcopy(PLAN)
            p["video"][0]["sourceOut"] = out
            model_refuses = "source-range" in codes(pm.validate(p), "error")
            try:
                nb.validate_plan([p["video"][0]], [], {"fps": 30})
                builder_refuses = False
            except nb.BuildError:
                builder_refuses = True
            self.assertEqual((model_refuses, builder_refuses), (refused, refused), out)

    def test_duplicate_id_parity_with_native_build(self):
        import native_build as nb
        v = [dict(PLAN["video"][0]), dict(PLAN["video"][0])]
        self.assertIn("duplicate-id", codes(pm.validate(dict(PLAN, video=v))))
        with self.assertRaises(nb.BuildError):
            nb.validate_plan(v, [], {"fps": 30})

    def test_no_id_warns(self):
        p = copy.deepcopy(PLAN)
        del p["video"][0]["id"]
        self.assertIn("no-id", codes(pm.validate(p), "warning"))

    def test_bad_size_and_rate(self):
        self.assertIn("size", codes(pm.validate(dict(PLAN, size=[0, 1080]))))
        self.assertEqual(codes(pm.validate(dict(PLAN, fps="x"))), ["rate"])


class Ops(unittest.TestCase):
    def test_required_ops(self):
        rows = {e["key"]: e for e in pm.elements(PLAN)}
        self.assertEqual(rows["video:a"]["ops"], ["clip.place"])
        self.assertEqual(rows["video:b"]["ops"], ["still.place", "reframe.cover-fit", "keyframe.scale"])
        self.assertEqual(rows["video:c"]["ops"], ["clip.place", "color.grade"])
        self.assertEqual(rows["video:c"]["hints"], ["premiere"])
        self.assertEqual(rows["audio:m"]["ops"], ["audio.place", "audio.gain", "audio.fade", "audio.envelope"])

    def test_every_op_is_in_the_vocabulary(self):
        for e in pm.elements(PLAN):
            for op in e["ops"]:
                self.assertIn(op, pm.OPS)


class Diff(unittest.TestCase):
    def test_move_change_add_remove(self):
        new = copy.deepcopy(PLAN)
        new["video"][0]["t0"], new["video"][0]["t1"] = 1, 3       # moved: same content
        new["video"][1]["keyframes"][0]["value"] = 120             # changed
        del new["video"][2]                                         # removed
        new["audio"].append({"id": "s", "src": "whoosh.wav", "t0": 2, "t1": 2.5})   # added
        d = pm.diff(PLAN, new)
        self.assertEqual(d["moved"], ["video:a"])
        self.assertEqual(d["changed"], ["video:b"])
        self.assertEqual(d["removed"], ["video:c"])
        self.assertEqual(d["added"], ["audio:s"])
        self.assertEqual(d["unchanged"], ["audio:m"])

    def test_identical(self):
        d = pm.diff(PLAN, copy.deepcopy(PLAN))
        self.assertEqual(len(d["unchanged"]), 4)
        self.assertFalse(d["added"] or d["removed"] or d["moved"] or d["changed"])

    def test_digest_ignores_placement_only(self):
        a = dict(PLAN["video"][0])
        self.assertEqual(pm.content_digest(a), pm.content_digest(dict(a, t0=9, t1=11, track=3)))
        self.assertNotEqual(pm.content_digest(a), pm.content_digest(dict(a, sourceIn=2)))


class Readback(unittest.TestCase):
    def test_exact_rebuild_is_ok(self):
        self.assertTrue(pm.readback(PLAN, copy.deepcopy(PLAN))["ok"])

    def test_every_kind_of_drift(self):
        actual = copy.deepcopy(PLAN)
        actual["video"][0]["t1"] = 2.1                            # misplaced: 3 frames long
        actual["video"][1]["keyframes"] = []                       # content: keyframe lost
        del actual["video"][2]                                      # missing
        actual["audio"].append({"id": "ghost", "src": "x.wav", "t0": 0, "t1": 1})   # unexpected
        rb = pm.readback(PLAN, actual)
        self.assertFalse(rb["ok"])
        self.assertEqual(rb["missing"], ["video:c"])
        self.assertEqual(rb["unexpected"], ["audio:ghost"])
        self.assertEqual(rb["misplaced"], [{"key": "video:a", "want": [0, 60], "got": [0, 63]}])
        self.assertEqual([c["key"] for c in rb["content"]], ["video:b"])

    def test_placement_only_readback(self):
        actual = {"video": [{"id": v["id"], "src": v["src"], "t0": v["t0"], "t1": v["t1"]} for v in PLAN["video"]],
                  "audio": [{"id": "m", "src": "music.wav", "t0": 0, "t1": 5}]}
        self.assertFalse(pm.readback(PLAN, actual)["ok"])
        self.assertTrue(pm.readback(PLAN, actual, compare_content=False)["ok"])


class Cli(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(SKILL / "scripts" / "production_model.py"), *args],
                              capture_output=True, text=True)

    def test_exit_codes(self):
        with tempfile.TemporaryDirectory() as d:
            good, bad = Path(d, "good.json"), Path(d, "bad.json")
            good.write_text(json.dumps(PLAN))
            broken = copy.deepcopy(PLAN)
            broken["video"][0]["t1"] = 0
            bad.write_text(json.dumps(broken))
            self.assertEqual(self.run_cli("validate", str(good)).returncode, 0)
            self.assertEqual(self.run_cli("validate", str(bad)).returncode, 2)
            self.assertEqual(self.run_cli("validate", str(Path(d, "missing.json"))).returncode, 1)
            out = self.run_cli("ops", str(good), "--json")
            self.assertEqual(out.returncode, 0)
            self.assertEqual(json.loads(out.stdout)["totals"]["marker"], 1)
            out = self.run_cli("diff", str(good), str(bad), "--json")
            self.assertEqual(json.loads(out.stdout)["changed"], [])
            self.assertEqual(json.loads(out.stdout)["moved"], ["video:a"])


if __name__ == "__main__":
    unittest.main()
