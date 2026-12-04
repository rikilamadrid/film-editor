#!/usr/bin/env python3
"""Story, picture and review evidence: synthetic plans and exports only.

    python3 tests/test_story_review.py
"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(HERE))
import story_review as sr  # noqa: E402

SCRIPT = HERE.parent / "scripts" / "story_review.py"


def picture(id_, t0, t1, **kw):
    # a 4000x3000 landscape photo filling a 1080x1920 portrait frame: the middle 21 % of its width is visible
    return dict(kind="photo", id=id_, src=f"{id_}.jpg", t0=t0, t1=t1, box=[0, 0, 1080, 1920], src_size=[4000, 3000],
                motion=[{"prop": "scale"}], **kw)


def title(id_, t0, t1, **kw):
    return {**dict(kind="mov", role="title", id=id_, t0=t0, t1=t1, box=[100, 300, 880, 160], font_px=64, words=4),
            "in": 0.4, "out": 0.4, **kw}


def plan(video, **kw):
    return dict(size=[1080, 1920], fps=30, video=video, audio=[], **kw)


def codes(p):
    pl, pics, gfx = sr.load_from(p) if hasattr(sr, "load_from") else (p, [i for i in p["video"] if i.get("kind") != "mov"],
                                                                      [i for i in p["video"] if i.get("kind") == "mov"])
    return sorted(f["code"] for f in sr.qa(pl, pics, gfx))


class PlanQa(unittest.TestCase):
    def test_a_clean_plan_has_no_findings(self):
        p = plan([picture("a", 0, 4, details=[{"label": "face", "rect": [0.45, 0.3, 0.1, 0.2]}]), title("t", 1, 3, anchor="a")])
        self.assertEqual(codes(p), [])

    def test_a_story_detail_outside_the_visible_crop_is_flagged(self):
        # the visible window is x 0.29..0.71; a detail at the left edge of the photo is cut off
        p = plan([picture("a", 0, 4, details=[{"label": "sign", "rect": [0.05, 0.4, 0.1, 0.1]}])])
        self.assertEqual(codes(p), ["cropped-detail"])

    def test_the_crop_anchor_moves_the_window_and_fixes_it(self):
        d = [{"label": "sign", "rect": [0.05, 0.4, 0.1, 0.1]}]
        self.assertEqual(codes(plan([picture("a", 0, 4, details=d, crop_anchor=[0.0, 0.5])])), [])

    def test_a_title_over_a_story_detail_is_obstructing(self):
        face = {"label": "face", "rect": [0.45, 0.3, 0.1, 0.2]}      # maps to the frame's middle band
        p = plan([picture("a", 0, 4, details=[face]),
                  dict(title("t", 1, 3, anchor="a"), box=[100, 480, 880, 400])])
        self.assertIn("obstructed-detail", codes(p))

    def test_titles_outside_the_phone_safe_area_or_too_small_are_flagged(self):
        p = plan([picture("a", 0, 6), dict(title("low", 1, 3, anchor="a"), box=[100, 1700, 880, 160]),
                  dict(title("tiny", 3, 5, anchor="a"), font_px=20),
                  dict(title("edge", 5, 6, anchor="a"), box=[0, 300, 1080, 160], words=1)])
        c = codes(p)
        self.assertEqual(c.count("title-outside-safe-area"), 2)
        self.assertIn("title-too-small", c)

    def test_a_title_without_entrance_or_exit_or_without_reading_time_fails(self):
        t = title("t", 1, 2, anchor="a", words=12)
        t.pop("in")
        t.pop("out")
        c = codes(plan([picture("a", 0, 4), t]))
        self.assertEqual(c.count("title-lifecycle"), 2)
        self.assertIn("title-dwell", c)

    def test_dangling_graphics_are_flagged(self):
        c = codes(plan([picture("a", 0, 4), title("late", 3, 6, anchor="a"), title("ghost", 1, 2, anchor="nope"),
                        title("floating", 5, 7)]))
        self.assertEqual(c.count("dangling-graphic"), 3)

    def test_pacing_extremes_and_monotony_warn_without_failing(self):
        shots = [picture(f"s{i}", i * 2.0, i * 2.0 + 2.0) for i in range(6)] + [dict(picture("f", 12, 12.2))]
        found = sr.qa(plan(shots), shots, [])
        self.assertTrue({"monotone-pacing", "flash-shot"} <= {f["code"] for f in found})
        self.assertTrue(all(f["severity"] == "warn" for f in found))

    def test_narrative_beats_must_all_appear_in_order(self):
        shots = [picture("a", 0, 3, beat="arrival"), picture("b", 3, 6, beat="ending"), picture("c", 6, 9, beat="journey")]
        c = codes(plan(shots, story_beats=["arrival", "journey", "ending"]))
        self.assertEqual(c, ["beat-order"])
        c = codes(plan(shots[:2], story_beats=["arrival", "journey", "ending"]))
        self.assertIn("beat-missing", c)

    def test_cli_exit_codes(self):
        d = Path(tempfile.mkdtemp())
        try:
            bad = d / "bad.json"
            bad.write_text(json.dumps(plan([picture("a", 0, 4, details=[{"label": "x", "rect": [0.0, 0.0, 0.1, 0.1]}])])))
            r = subprocess.run([sys.executable, str(SCRIPT), "qa", str(bad)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 2, r.stdout)
            self.assertIn("cropped-detail", r.stdout)
            ok = d / "ok.json"
            ok.write_text(json.dumps(plan([picture("a", 0, 4)])))
            self.assertEqual(subprocess.run([sys.executable, str(SCRIPT), "qa", str(ok)], capture_output=True).returncode, 0)
        finally:
            shutil.rmtree(d)


class ReviewBoundToExport(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.export = self.d / "film.mp4"
        self.export.write_bytes(b"export-v1" * 1000)
        self.plan = self.d / "plan.json"
        self.plan.write_text(json.dumps(plan([picture("a", 0, 10), picture("b", 10, 20)])))

    def tearDown(self):
        shutil.rmtree(self.d)

    def filled(self, **over):
        rec = sr.review_init(self.export, "Reviewer", "Author", self.plan)
        for c in sr.CATEGORIES:
            rec["observations"][c].update(status="pass", at=["00:00:05"], notes="")
        rec["observations"].update(over)
        return rec

    def test_a_complete_review_of_this_export_is_valid(self):
        self.assertEqual(sr.review_check(self.filled(), self.export, self.plan), [])

    def test_a_changed_export_makes_the_review_stale(self):
        rec = self.filled()
        self.export.write_bytes(b"export-v2" * 1000)
        self.assertTrue(any("stale review" in p for p in sr.review_check(rec, self.export)))

    def test_missing_categories_unevidenced_passes_failures_and_self_review_block(self):
        rec = self.filled(sound=dict(status=None, notes="", at=[]), pacing=dict(status="pass", at=[], notes=""),
                          framing=dict(status="fail", at=[], notes="head cropped at 0:42"))
        problems = " | ".join(sr.review_check(rec, self.export))
        self.assertIn("sound: not reviewed", problems)
        self.assertIn("pacing: a pass needs at least one timecode", problems)
        self.assertIn("framing: the reviewer failed it", problems)
        rec["author"] = "reviewer"
        self.assertIn("must not be the author", " | ".join(sr.review_check(rec, self.export)))

    def test_a_plan_change_is_reported(self):
        rec = self.filled()
        self.plan.write_text(json.dumps(plan([picture("a", 0, 11)])))
        self.assertTrue(any("plan changed" in p for p in sr.review_check(rec, self.export, self.plan)))

    def test_only_observations_whose_span_evidence_is_unchanged_are_carried_over(self):
        p = json.loads(self.plan.read_text())
        old = self.filled()
        old["observations"]["story"].update(span=[0, 10], evidence=sr.span_hash(p, 0, 10))
        old["observations"]["pacing"].update(span=[10, 20], evidence=sr.span_hash(p, 10, 20))
        p["video"][1]["t1"] = 22                                   # item b changed
        self.plan.write_text(json.dumps(p))
        new = sr.review_init(self.export, "Reviewer", "Author", self.plan)
        carried, redo = sr.review_carry(old, new, self.plan)
        self.assertEqual(carried, ["story"])
        self.assertIn("pacing", redo)
        self.assertEqual(new["observations"]["story"]["status"], "pass")
        self.assertIsNone(new["observations"]["pacing"]["status"])

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg not installed")
    def test_listening_extracts_are_short_bounded_and_reused(self):
        wav = self.d / "a.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=40", str(wav)], check=True)
        have, made = sr.extracts(wav, [(2, 40), (10, 14)], self.d / "x")
        self.assertEqual(len(have), 2)
        self.assertEqual(len(made), 2)
        self.assertTrue(any(f.name == "2.00-14.00.m4a" for f in have), "a 38 s request is cut to 12 s")
        have2, made2 = sr.extracts(wav, [(2, 40), (10, 14)], self.d / "x")
        self.assertEqual(made2, [])


if __name__ == "__main__":
    unittest.main()
