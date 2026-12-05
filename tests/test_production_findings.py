#!/usr/bin/env python3
"""Reusable validation and recovery for the failures a real production hit: Volume keys at clip boundaries, a
half-configured audio clip blocking a resume, graphics shorter than their slot, split-screen entrances that do not
match, and planned versus placed sound cues. Synthetic only.

    python3 tests/test_production_findings.py
"""
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(HERE))
import test_build_resume as tb  # noqa: E402
from test_build_resume import setUpModule, tearDownModule  # noqa: E402,F401


class AudioKeys(tb.Base):
    def song_keys(self, name="Test v01"):
        seq = next(q for q in self.fake()["sequences"] if q["name"] == name)
        return next(c for c in seq["clips"] if c["name"] == "song.wav" and c["trackType"] == "audio").get("volumeKeys", [])

    def test_a_key_rejected_at_a_clip_boundary_is_recovered_automatically_in_a_normal_build(self):
        rc, out, err = self.build(FAKE_KEY_BOUNDARY="yes")
        self.assertEqual(rc, 0, out + err)
        events = [r["ev"] for r in self.journal("Test v01")]
        self.assertIn("key-boundary-rejected", events)
        self.assertIn("key-guard-auto", events)
        keys = self.song_keys()
        self.assertTrue(keys)
        seq = next(q for q in self.fake()["sequences"] if q["name"] == "Test v01")
        self.assertEqual(len([c for c in seq["clips"] if c["name"] == "song.wav"]), 1)

    def test_a_key_rejected_at_a_clip_boundary_stops_with_a_resumable_recipe_when_auto_is_off(self):
        rc, out, err = self.build("--no-auto-guard", FAKE_KEY_BOUNDARY="yes")
        self.assertEqual(rc, 2, out + err)
        self.assertIn("--resume --repair --key-guard-frames 1", err)
        self.assertTrue([r for r in self.journal("Test v01") if r.get("ev") == "key-boundary-rejected"])
        rc, out, err = self.build("--resume", "--no-auto-guard", FAKE_KEY_BOUNDARY="yes")
        self.assertNotEqual(rc, 0, "without the guard the same key is rejected again")

    def test_the_guard_keeps_keys_inside_and_the_half_configured_clip_is_repaired_on_resume(self):
        rc, out, err = self.build("--no-auto-guard", FAKE_KEY_BOUNDARY="yes")
        self.assertEqual(rc, 2)
        rc, out, err = self.build("--resume", "--repair", "--key-guard-frames", "1", FAKE_KEY_BOUNDARY="yes")
        self.assertEqual(rc, 0, out + err)
        seq = next(q for q in self.fake()["sequences"] if q["name"] == "Test v01")
        song = next(c for c in seq["clips"] if c["name"] == "song.wav")
        for k in song["volumeKeys"]:
            self.assertGreater(k["time"] - song["start"], 0.03)
            self.assertGreater(song["end"] - k["time"], 0.03)
        self.assertEqual(len([c for c in seq["clips"] if c["name"] == "song.wav"]), 1, "the old half-keyed clip is gone")

    def removals(self):
        return [m for m in self.mutations() if m["name"] in ("remove_clip", "overwrite_clip", "unlink_clip", "insert_clip")]

    def song_ids(self, name="Test v01"):
        seq = next(q for q in self.fake()["sequences"] if q["name"] == name)
        return [c.get("clipId") or c.get("id") for c in seq["clips"] if c["name"] == "song.wav"]

    def test_resume_repair_restores_the_automatic_key_guard_from_the_journal_and_keeps_the_guarded_clip(self):
        rc, out, err = self.build(FAKE_KEY_BOUNDARY="yes")
        self.assertEqual(rc, 0, out + err)
        self.assertIn("key-guard-auto", [r["ev"] for r in self.journal("Test v01")])
        before, keys = self.song_ids(), self.song_keys()
        rc, out, err = self.build("--resume", "--repair", FAKE_KEY_BOUNDARY="yes")       # no --key-guard-frames
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.removals(), [], "the guarded clip is complete: nothing removed or placed again")
        self.assertEqual(self.song_ids(), before)
        self.assertEqual(self.song_keys(), keys)

    def test_an_interrupted_build_after_an_automatic_guard_resumes_with_repair_without_replacing_the_clip(self):
        rc, out, err = self.build(FAKE_KEY_BOUNDARY="yes")
        self.assertEqual(rc, 0, out + err)
        total = self.fake()["mutations"]
        self.tearDown()
        self.setUp()
        rc, out, err = self.build("--timeout", "2", "--import-timeout", "2", FAKE_KEY_BOUNDARY="yes", FAKE_HANG_AT=str(total - 2))
        self.assertEqual(rc, 4, out + err)
        self.assertIn("key-guard-auto", [r["ev"] for r in self.journal("Test v01")])
        before = self.song_ids()
        rc, out, err = self.build("--resume", "--repair", "--redo-unverified", FAKE_KEY_BOUNDARY="yes")   # the hang hit the limiter step
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.removals(), [], "the guarded clip must not be removed or placed again")
        self.assertEqual(self.song_ids(), before)

    def test_update_after_an_automatic_guard_keeps_the_guarded_clip_and_succeeds(self):
        rc, out, err = self.build(FAKE_KEY_BOUNDARY="yes")
        self.assertEqual(rc, 0, out + err)
        self.assertIn("key-guard-auto", [r["ev"] for r in self.journal("Test v01")])
        rc, out, err = self.build("--update", plan=self.plan, FAKE_KEY_BOUNDARY="yes")
        self.assertEqual(rc, 0, out + err)
        self.assertNotIn("existing Volume keys differ", out + err)

    def test_chained_updates_carry_the_guard_of_a_clip_keyed_under_it(self):
        rc, out, err = self.build(FAKE_KEY_BOUNDARY="yes")
        self.assertEqual(rc, 0, out + err)
        rc, out, err = self.build("--update", plan=self.plan, FAKE_KEY_BOUNDARY="yes")
        self.assertEqual(rc, 0, out + err)
        rc, out, err = self.build("--update", plan=self.plan, name="Test v02", FAKE_KEY_BOUNDARY="yes")
        self.assertEqual(rc, 0, out + err)
        self.assertNotIn("existing Volume keys differ", out + err)
        self.assertEqual(len(self.song_ids("Test v03")), 1)

    def test_an_automatic_guard_event_never_applies_to_a_clip_it_did_not_cover(self):
        import native_build as nb
        from pathlib import Path as P
        proj = self.project
        base = nb.journal_path(proj, "Seq v01")
        base.parent.mkdir(parents=True, exist_ok=True)
        base.write_text("\n".join(json.dumps(r) for r in [
            {"ev": "done", "key": "a:plain"}]) + "\n")          # keyed without the guard
        upd = nb.journal_path(proj, "Seq v02")
        upd.write_text("\n".join(json.dumps(r) for r in [
            {"ev": "update", "source": "Seq v01", "guards": {}},
            {"ev": "done", "key": "u:a:early"},
            {"ev": "key-guard-auto", "frames": 1, "key": "u:a:hit"},
            {"ev": "done", "key": "u:a:hit"}]) + "\n")
        self.assertEqual(nb.resolve_guard(proj, "Seq v02", "plain"), 0, "carried over, keyed unguarded in v01")
        self.assertEqual(nb.resolve_guard(proj, "Seq v02", "hit"), 1)
        self.assertEqual(nb.resolve_guard(proj, "Seq v02", "early"), 0, "completed before the event")
        self.assertEqual(nb.resolve_guard(proj, "Seq v02", "late"), 0, "unknown item resolves through v01: unguarded")

    def test_the_guard_chain_fails_closed_instead_of_assuming_no_guard(self):
        import native_build as nb
        proj = self.project
        upd = nb.journal_path(proj, "Seq v02")
        upd.parent.mkdir(parents=True, exist_ok=True)
        upd.write_text(json.dumps({"ev": "update", "source": "Seq v01"}) + "\n")       # no recorded guards, v01 journal missing
        with self.assertRaisesRegex(nb.BuildError, "cannot establish the key guard of clip 'song'.*--key-guard-frames"):
            nb.resolve_guard(proj, "Seq v02", "song")
        self.assertEqual(nb.resolve_guard(proj, "Seq v02", "song", explicit=2), 2)
        upd.write_text(json.dumps({"ev": "update", "source": "Seq v02"}) + "\n")       # a loop is a chain that is too deep
        with self.assertRaisesRegex(nb.BuildError, "longer than 50"):
            nb.resolve_guard(proj, "Seq v02", "song")
        upd.write_text(json.dumps({"ev": "update"}) + "\n")
        with self.assertRaisesRegex(nb.BuildError, "names no source"):
            nb.resolve_guard(proj, "Seq v02", "song")

    def test_an_update_whose_source_journal_was_rotated_away_refuses_before_cloning(self):
        rc, out, err = self.build()
        self.assertEqual(rc, 0, out + err)
        rc, out, err = self.build("--update", plan=self.plan)
        self.assertEqual(rc, 0, out + err)
        builds = self.project / ".film-editor" / "builds"
        j2 = builds / "Test v02.jsonl"
        recs = [json.loads(l) for l in j2.read_text().splitlines()]
        for r in recs:
            if r.get("ev") == "update":
                r.pop("guards", None)                       # an update journal from before guards were recorded
        j2.write_text("\n".join(json.dumps(r) for r in recs) + "\n")
        (builds / "Test v01.jsonl").rename(builds / "Test v01.20240101T000000.old")
        before = len(self.fake()["sequences"])
        rc, out, err = self.build("--update", plan=self.plan, name="Test v02")
        self.assertEqual(rc, 2, out + err)
        self.assertIn("cannot establish the key guard", out + err)
        self.assertEqual(len(self.fake()["sequences"]), before, "nothing was cloned")

    def test_a_half_configured_audio_clip_with_foreign_keys_needs_repair_and_gets_it(self):
        rc, out, err = self.build()
        self.assertEqual(rc, 0, out + err)
        state = self.fake()
        seq = next(q for q in state["sequences"] if q["name"] == "Test v01")
        song = next(c for c in seq["clips"] if c["name"] == "song.wav")
        song["volumeKeys"] = [{"time": round(song["start"] + 1.0, 4), "value": -3.0}]     # a stray key, not in the plan
        self.state.write_text(json.dumps(state))
        rc, out, err = self.build("--resume")
        self.assertEqual(rc, 2, out + err)
        self.assertIn("differ from the planned curve", out + err)
        rc, out, err = self.build("--resume", "--repair")
        self.assertEqual(rc, 0, out + err)
        self.assertNotIn({"time": round(song["start"] + 1.0, 4), "value": -3.0}, self.song_keys())


import media_presence as mp  # noqa: E402
import story_review as sr  # noqa: E402


class Graphics(unittest.TestCase):
    def test_a_graphic_or_clip_shorter_than_its_slot_is_named_before_assembly(self):
        short = mp.short_source(dict(kind="mov", src="lower.mov", path="/x", t0=0, t1=5), 3.0)
        self.assertEqual(short["id"], "source-too-short")
        self.assertIn("2.00s would be empty", short["problem"])
        self.assertIsNone(mp.short_source(dict(kind="mov", src="l.mov", t0=0, t1=5), 5.0))
        self.assertIsNone(mp.short_source(dict(kind="img", src="a.png", t0=0, t1=5), 0.04), "a still has no length")
        clip = dict(kind="clip", src="c.mov", t0=0, t1=4, sourceIn=10, sourceOut=14)
        self.assertIsNotNone(mp.short_source(clip, 12.0))
        self.assertIsNone(mp.short_source(clip, 14.0))
        self.assertIsNone(mp.short_source(clip, None), "an unknown duration is unchecked, not blamed")

    def test_the_preflight_reads_real_durations(self):
        import shutil
        import subprocess
        import tempfile
        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg")
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "lower.mov"
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=black:s=64x64:d=1", str(f)], check=True)
            found = mp.preflight_plan(dict(video=[dict(kind="mov", id="l", src="lower.mov", path=str(f), t0=0, t1=5)]))
            self.assertEqual([x["id"] for x in found], ["source-too-short"])
            ok = mp.preflight_plan(dict(video=[dict(kind="mov", id="l", src="lower.mov", path=str(f), t0=0, t1=1)]))
            self.assertEqual(ok, [])


class Panels(unittest.TestCase):
    def codes(self, *panels, bg=()):
        plan = dict(size=[1920, 1080], fps=30, video=list(panels) + list(bg))
        return sorted(f["code"] for f in sr.qa(plan, list(panels) + [b for b in bg if b.get("kind") != "mov"], [])
                      if f["code"].startswith("panel"))

    def p(self, id_, t0, t1, **kw):
        return dict(kind="img", id=id_, src=f"{id_}.jpg", t0=t0, t1=t1, role="tile", **kw)

    def test_panels_that_arrive_or_leave_apart_leave_half_the_frame_empty(self):
        self.assertEqual(self.codes(self.p("l", 0, 4), self.p("r", 1, 4)), ["panel-entrance-mismatch"])
        self.assertEqual(self.codes(self.p("l", 0, 4), self.p("r", 0, 3)), ["panel-exit-mismatch"])
        self.assertEqual(self.codes(self.p("l", 0, 4), self.p("r", 0, 4)), [])

    def test_a_background_under_the_gap_makes_a_staggered_entrance_deliberate(self):
        bg = dict(kind="img", id="bg", src="bg.jpg", t0=0, t1=4, role="background")
        self.assertEqual(self.codes(self.p("l", 0, 4), self.p("r", 1, 4), bg=[bg]), [])

    def test_explicit_groups_and_unrelated_panels(self):
        a, b = self.p("a", 0, 2, group="g1"), self.p("b", 0.5, 2, group="g1")
        self.assertEqual(self.codes(a, b), ["panel-entrance-mismatch"])
        self.assertEqual(self.codes(self.p("a", 0, 2), self.p("b", 5, 7)), [], "separate moments are not one composition")


class Cues(unittest.TestCase):
    def test_planned_and_placed_cues_are_compared_row_by_row(self):
        plan = [dict(id=1, src="a.wav", t0=1, t1=2), dict(id=2, src="b.wav", t0=3, t1=4), dict(id=3, src="c.wav", t0=5, t1=6),
                dict(id=4, src="d.wav", t0=7, t1=8)]
        clips = [dict(trackType="audio", name="a.wav", start=1, end=2), dict(trackType="audio", name="b.wav", start=3.5, end=4.5),
                 dict(trackType="audio", name="c.wav", start=5, end=5.5)]
        rows = {r["id"]: r["status"] for r in mp.audit_cues(plan, clips)}
        self.assertEqual(rows, {1: "ok", 2: "moved", 3: "trimmed", 4: "missing"})


class CueReport(tb.Base):
    def test_the_build_report_lists_the_cue_differences_it_found(self):
        rc, out, err = self.build()
        self.assertEqual(rc, 0, out + err)
        report = tb.report(out) if hasattr(tb, "report") else json.loads(out[out.rindex("\n{") :])
        self.assertEqual(report.get("cue_audit", {}).get("differences"), [])
        self.assertEqual(report.get("cue_audit", {}).get("planned"), 1)


if __name__ == "__main__":
    unittest.main()
