#!/usr/bin/env python3
"""Subject-aware reframing planner and editorial continuity advisory. Synthetic boxes and plans only.

    python3 tests/test_reframe.py
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
import continuity as C  # noqa: E402
import native_build as nb  # noqa: E402
import reframe as R  # noqa: E402

SW, SH = 1920, 1080


def dets(path, tracks, t0=0.0, t1=12.0, step=0.2, clip="A", kind="faces"):
    """tracks: list of functions t -> normalised [x, y, w, h] or None (not visible)."""
    lines, t = [], t0
    while t <= t1 + 1e-9:
        boxes = [f(t) for f in tracks]
        rec = {"clip": clip, "t": round(t, 3), "w": SW, "h": SH, "faces": [], "humans": []}
        rec[kind] = [b + ([0.9] if kind == "faces" else []) for b in boxes if b]
        lines.append(json.dumps(rec))
        t += step
    Path(path).write_text("\n".join(lines) + "\n")
    return path


def fixed(x, y=0.3, w=0.06, h=0.1):
    return lambda t: [x, y, w, h]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fe-reframe-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, ignore_errors=True))

    def plan(self, tracks, target=(1080, 1920), beats=(), downbeats=(), max_exclusion=4.0, min_hold=1.5, t1=12.0,
             src_size=(SW, SH), min_presence=0.2):
        d = dets(self.tmp / "d.jsonl", tracks, t1=t1)
        frames = R.assign_ids(R.load_detections(d, "A", 0, t1))
        ids = R.tracked(frames, min_presence)
        geo = R.Geometry(*src_size, *target, 2.5)
        segs = R.plan_treatments(frames, ids, geo, list(beats), list(downbeats), max_exclusion, min_hold)
        return frames, ids, geo, segs, R.check(frames, segs, ids, geo, max_exclusion)


class Treatments(Base):
    def test_single_subject_holds_and_matches_the_builders_cover_fit(self):
        frames, ids, geo, segs, res = self.plan([fixed(0.47)])
        self.assertEqual(ids, ["S1"])
        self.assertEqual([s["treatment"] for s in segs], ["hold"])
        self.assertTrue(res["ok"], res)
        w = segs[0]["window"]
        self.assertAlmostEqual(w[2] / w[3], 1080 / 1920, places=3)
        # a centred window must place the clip exactly as native_build's cover-fit would
        centred = [(SW - w[2]) / 2, (SH - w[3]) / 2, w[2], w[3]]
        x, y, sc, _ = geo.transform(centred, [0, 0, 1080, 1920])
        if abs(w[2] - SH * 1080 / 1920) < 1:          # the window is the full height: cover-fit's own crop
            cs, _, cx, cy = nb.cover_fit(SW, SH, [0, 0, 1080, 1920])
            self.assertAlmostEqual(sc, cs, places=2)
            self.assertAlmostEqual(x, cx, places=1)
            self.assertAlmostEqual(y, cy, places=1)
        plan = R.to_plan(segs, geo, "A.mov", 0.0)
        v = plan["video"][0]
        self.assertEqual((v["sourceIn"], v["role"], v["reframe"]["treatment"]), (0.0, "picture", "hold"))
        self.assertFalse(any("motion" in item or "keyframes" in item for item in plan["video"]), "never a pan")

    def test_selfie_of_two_close_faces_holds_both(self):
        _, ids, _, segs, res = self.plan([fixed(0.42), fixed(0.52)])
        self.assertEqual(len(ids), 2)
        self.assertEqual([s["treatment"] for s in segs], ["hold"])
        self.assertEqual(sorted(segs[0]["subjects"]), ids)
        self.assertTrue(res["ok"])

    def test_two_far_apart_split_into_stacked_crops(self):
        _, ids, geo, segs, res = self.plan([fixed(0.88), fixed(0.05)])
        self.assertEqual([s["treatment"] for s in segs], ["split"])
        self.assertTrue(res["ok"], res)
        plan = R.to_plan(segs, geo, "A.mov", 0.0, seq_start=10)
        top, bottom = plan["video"]
        self.assertEqual((top["role"], bottom["role"]), ("picture", "panel"))
        self.assertEqual(top["reframe"]["subjects"], ["S2"])              # the left subject is on top
        self.assertLess(top["y"] + 0, bottom["y"])
        self.assertEqual((top["t0"], top["t1"]), (10.0, 22.001))
        for v in (top, bottom):
            self.assertGreater(v["crop"]["l"] + v["crop"]["r"] + v["crop"]["t"] + v["crop"]["b"], 0)

    def test_three_far_apart_cut_on_beats_within_the_exclusion_limit(self):
        beats = [i * 0.5 for i in range(1, 24)]
        _, ids, _, segs, res = self.plan([fixed(0.02), fixed(0.47), fixed(0.92)], beats=beats, max_exclusion=4.0)
        self.assertEqual(len(ids), 3)
        self.assertTrue(all(s["treatment"] == "cut" for s in segs), [s["treatment"] for s in segs])
        self.assertTrue(res["ok"], res)
        self.assertLessEqual(max(r["longest_exclusion"] for r in res["subjects"].values()), 4.0)
        for s in segs[:-1]:
            self.assertIn(round(s["t1"], 3), beats)                         # every cut on a beat
        self.assertEqual({s["subjects"][0] for s in segs[:3]}, set(ids))   # round robin

    def test_impossible_limits_fall_back_to_letterbox(self):
        _, _, geo, segs, res = self.plan([fixed(0.02), fixed(0.47), fixed(0.92)], max_exclusion=2.0, min_hold=1.5)
        self.assertEqual([s["treatment"] for s in segs], ["letterbox"])
        self.assertTrue(res["ok"], res)
        v = R.to_plan(segs, geo, "A.mov", 0.0)["video"][0]
        self.assertAlmostEqual(v["scale"], 1080 / SW * 100, places=2)

    def test_motivated_punch_in_on_a_downbeat(self):
        _, _, _, segs, res = self.plan([fixed(0.47, w=0.04, h=0.07)], downbeats=[6.0])
        self.assertEqual([s["treatment"] for s in segs], ["hold", "punch_in"])
        self.assertEqual(segs[1]["t0"], 6.0)
        self.assertLess(segs[1]["window"][2], segs[0]["window"][2])
        self.assertTrue(res["ok"])

    def test_a_moving_subject_gets_static_holds_cut_on_beats(self):
        walk = lambda t: [0.05 + 0.07 * t, 0.3, 0.06, 0.1]
        beats = [i * 1.0 for i in range(1, 12)]
        _, _, _, segs, res = self.plan([walk], beats=beats)
        self.assertGreater(len(segs), 1)
        self.assertTrue(all(s["treatment"] in ("hold", "punch_in") for s in segs))
        self.assertTrue(res["ok"], res)
        for a, b in zip(segs, segs[1:]):
            self.assertIn(b["t0"], beats)

    def test_passer_by_is_not_tracked(self):
        passer = lambda t: [0.9, 0.3, 0.05, 0.1] if 5 <= t < 6 else None
        _, ids, _, segs, _ = self.plan([fixed(0.4), passer])
        self.assertEqual(ids, ["S1"])

    def test_portrait_source_to_landscape(self):
        _, _, geo, segs, res = self.plan([fixed(0.4, y=0.2, w=0.2, h=0.08)], target=(1920, 1080), src_size=(1080, 1920))
        self.assertEqual([s["treatment"] for s in segs], ["hold"])
        w = segs[0]["window"]
        self.assertAlmostEqual(w[2] / w[3], 16 / 9, places=3)
        self.assertGreaterEqual(w[2], 1080 / 2.5 - 1)
        self.assertTrue(res["ok"])

    def test_check_catches_an_exclusion_without_a_cut(self):
        frames, ids, geo, _, _ = self.plan([fixed(0.05), fixed(0.9)])
        bad = [{"t0": 0, "t1": 12.1, "treatment": "hold", "subjects": ["S1"], "window": [0, 0, 607.5, 1080]}]
        res = R.check(frames, bad, ids, geo, 4.0)
        self.assertFalse(res["ok"])
        self.assertTrue(any("out of frame for" in p for p in res["problems"]), res)
        drift = lambda t: [0.05 + (0.8 if t > 5 else 0), 0.3, 0.06, 0.1]
        frames, ids, geo, _, _ = self.plan([drift])
        res = R.check(frames, [{"t0": 0, "t1": 12.1, "treatment": "hold", "subjects": ids, "window": [0, 0, 607.5, 1080]}], ids, geo, 60)
        self.assertTrue(any("without a cut" in p for p in res["problems"]), res)

    def test_check_keeps_the_whole_marked_story_detail(self):
        frames, ids, geo, _, _ = self.plan([fixed(0.35)])
        segs = [{"t0": 0, "t1": 12.1, "treatment": "hold", "window": [500, 0, 607.5, 1080]}]
        detail = {"name": "Prop", "time": 6, "box": [1085, 0, 30, 20]}
        result = R.check(frames, segs, ids, geo, details=[detail])
        self.assertIn("Prop is cropped at source 6 s", result["problems"])
        detail["box"][0] = 1065
        self.assertTrue(R.check(frames, segs, ids, geo, details=[detail])["ok"])

    def test_cli_plan_and_check(self):
        d = dets(self.tmp / "d.jsonl", [fixed(0.02), fixed(0.47), fixed(0.92)])
        beats = self.tmp / "beats.json"
        beats.write_text(json.dumps({"beats": [i * 0.5 for i in range(1, 24)]}))
        out = self.tmp / "plan.json"
        args = ["--detections", str(d), "--clip", "A", "--src-size", "1920", "1080", "--target", "1080x1920"]
        r = subprocess.run([sys.executable, str(SKILL / "scripts" / "reframe.py"), "plan", *args, "--src", "A.mov",
                            "--in", "0", "--out", "12", "--beats", str(beats), "--audio", "--write", str(out)],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        plan = json.loads(out.read_text())
        self.assertEqual(plan["size"], [1080, 1920])
        self.assertEqual(len(plan["audio"]), 1)
        self.assertEqual(nb.load_plan.__name__, "load_plan")
        r = subprocess.run([sys.executable, str(SKILL / "scripts" / "reframe.py"), "check", *args, "--plan", str(out)],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        plan["video"] = plan["video"][:1]
        plan["video"][0]["sourceOut"] = 12.0
        out.write_text(json.dumps(plan))
        r = subprocess.run([sys.executable, str(SKILL / "scripts" / "reframe.py"), "check", *args, "--plan", str(out)],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)

    def test_plan_loads_in_the_native_builder(self):
        _, _, geo, segs, _ = self.plan([fixed(0.88), fixed(0.05)])
        p = self.tmp / "p.json"
        p.write_text(json.dumps(R.to_plan(segs, geo, "A.mov", 0.0)))
        plan, fps, vids, auds = nb.load_plan(p, [])
        vmap, vt, nv, amap, at, na = nb.layout(vids, auds, fps)
        self.assertEqual(nv, 2)                                           # the two halves on their own lanes


class Continuity(unittest.TestCase):
    def item(self, t0, t1, content=None, src="A.mov", s_in=0.0):
        return {"kind": "clip", "src": src, "t0": t0, "t1": t1, "sourceIn": s_in, "role": "picture",
                **({"content": content} if content else {})}

    def test_alternation_counts_and_advisories(self):
        plan = {"video": [self.item(0, 4, "selfie"), self.item(4, 10, "band"), self.item(10, 14, "crowd"),
                          self.item(14, 18, "reaction"), self.item(18, 22, "friend"), self.item(22, 40, "reaction"),
                          self.item(40, 70, "performer")]}
        r = C.advise(plan, max_gap=20, max_reaction=8)
        kinds = [a["kind"] for a in r["advisories"]]
        self.assertEqual(r["reaction_performer_audience"], 1)
        self.assertIn("reaction-after-reaction", kinds)
        self.assertIn("long-reaction", kinds)
        self.assertIn("no-anchor", kinds)                                 # 14-40 s without stage or crowd
        gap = next(a for a in r["advisories"] if a["kind"] == "no-anchor")
        self.assertEqual((gap["t0"], gap["t1"]), (14.0, 40.0))

    def test_trailing_stretch_ends_at_the_timeline_end_not_infinity(self):
        short = C.advise({"video": [self.item(0, 30, "band"), self.item(30, 32, "selfie")]})
        self.assertEqual([a for a in short["advisories"] if a["kind"] == "no-anchor"], [])
        long = C.advise({"video": [self.item(0, 30, "band"), self.item(30, 55, "selfie")]})
        gap = next(a for a in long["advisories"] if a["kind"] == "no-anchor")
        self.assertEqual((gap["t0"], gap["t1"]), (30.0, 55.0))
        json.dumps(short, allow_nan=False)
        json.dumps(long, allow_nan=False)

    def test_labels_file_and_unlabelled_time(self):
        plan = {"video": [self.item(0, 30, src="cam.mov", s_in=100)]}
        labels = {"clips": {"cam.mov": [{"src_in": 100, "src_out": 110, "label": "stage"},
                                        {"src_in": 110, "src_out": 125, "label": "fans"}]}}
        r = C.advise(plan, labels)
        self.assertEqual([s[2] for s in r["timeline"]], ["performer", "audience", None])
        self.assertEqual(next(a for a in r["advisories"] if a["kind"] == "unlabelled")["seconds"], 5.0)

    def test_cli_strict(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "p.json"
            p.write_text(json.dumps({"video": [self.item(0, 30, "reaction")]}))
            run = lambda *a: subprocess.run([sys.executable, str(SKILL / "scripts" / "continuity.py"), str(p), *a],
                                            capture_output=True, text=True)
            self.assertEqual(run().returncode, 0)
            p.write_text(json.dumps({"video": [self.item(0, 30, "band"), self.item(30, 32, "selfie")]}))
            self.assertEqual(run("--strict").returncode, 0)             # no phantom trailing gap
            p.write_text(json.dumps({"video": [self.item(0, 30, "reaction")]}))
            r = run("--strict")
            self.assertEqual(r.returncode, 2)
            self.assertIn("ADVICE", run().stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
