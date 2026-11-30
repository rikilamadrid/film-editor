#!/usr/bin/env python3
"""Tests for scripts/native_build.py: pure layout maths, and a full build against the fake MCP server. No Premiere.

    python3 tests/test_native_build.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
import native_build as nb  # noqa: E402

SCRIPT = SKILL / "scripts" / "native_build.py"
FAKE = SKILL / "tests" / "fake_premiere_mcp.py"
FPS = 30.0


def it(t0, t1, **kw):
    return dict(kw, t0=t0, t1=t1)


class Layout(unittest.TestCase):
    def test_greedy_lanes_per_tier_stack_bottom_to_top(self):
        items = [it(0, 5, kind="clip"), it(4, 8, kind="clip"), it(5, 9, kind="clip"),
                 it(1, 3, kind="img", role="panel"), it(0, 2, kind="clip", role="background")]
        out, tiers, n = nb.allocate(items, nb.PICTURE_TIERS, nb.picture_tier, FPS)
        self.assertEqual(tiers, {"background": (0, 1), "picture": (1, 2), "panel": (3, 1)})
        self.assertEqual(n, 4)
        self.assertEqual(out[4], 0)
        self.assertEqual(out[0], 1)
        self.assertEqual(out[1], 2)          # overlaps the first picture clip
        self.assertEqual(out[2], 1)          # starts when the first ends: shares its lane
        self.assertEqual(out[3], 3)

    def test_two_frame_overlap_shares_a_lane_three_frames_do_not(self):
        two = [it(0, 1, kind="clip"), it(1 - 2 / FPS, 2, kind="clip")]
        three = [it(0, 1, kind="clip"), it(1 - 3 / FPS, 2, kind="clip")]
        self.assertEqual(nb.allocate(two, ["picture"], nb.picture_tier, FPS)[2], 1)
        self.assertEqual(nb.allocate(three, ["picture"], nb.picture_tier, FPS)[2], 2)

    def test_graphics_packing_preserves_z_order(self):
        layers = [it(0, 10, z=2), it(0, 10, z=0), it(12, 14, z=1), it(5, 6, z=1)]
        lanes, n = nb.pack_graphics(layers, FPS)
        self.assertEqual(lanes[1], 0)                       # lowest z first
        self.assertEqual(lanes[3], 1)                       # above the overlapping z=0 layer
        self.assertEqual(lanes[0], 2)                       # above every overlapping lower-z layer
        self.assertEqual(lanes[2], 0)                       # free in time: back to the lowest lane
        self.assertEqual(n, 3)

    def test_audio_tiers(self):
        self.assertEqual(nb.audio_tier({"role": "Crowd"}), "secondary")
        self.assertEqual(nb.audio_tier({"role": "room tone"}), "ambience")
        self.assertEqual(nb.audio_tier({}), "spine")


class Geometry(unittest.TestCase):
    def test_video_info(self):
        self.assertEqual(nb.parse_video_info("3024 x 4032 (1.0)"), (3024.0, 4032.0))
        with self.assertRaises(nb.BuildError):
            nb.parse_video_info("")

    def test_cover_fit_centred(self):
        scale, crop, x, y = nb.cover_fit(3024, 4032, [0, 0, 1920, 1080])
        self.assertAlmostEqual(scale, 1920 / 3024 * 100, places=2)
        self.assertAlmostEqual(crop["l"], 0)
        self.assertAlmostEqual(crop["t"], crop["b"])
        self.assertAlmostEqual(crop["t"] + crop["b"], (2560 - 1080) / 2560 * 100, places=6)
        self.assertAlmostEqual((x, y), (960, 540))

    def test_cover_fit_anchor_keeps_the_visible_window_in_the_box(self):
        box = [100, 50, 800, 900]
        for anchor in [(0, 0.5), (1, 0.2), (0.3, 1)]:
            scale, crop, x, y = nb.cover_fit(1920, 1080, box, anchor)
            s = scale / 100
            dw, dh = 1920 * s, 1080 * s
            left = x - dw / 2 + crop["l"] / 100 * dw
            right = x + dw / 2 - crop["r"] / 100 * dw
            top = y - dh / 2 + crop["t"] / 100 * dh
            bottom = y + dh / 2 - crop["b"] / 100 * dh
            for got, want in zip((left, right, top, bottom), (100, 900, 50, 950)):
                self.assertAlmostEqual(got, want, delta=0.05, msg=str(anchor))   # scale is rounded to 0.001 %

    def test_readback(self):
        placed = [({"src": "a", "t0": 0, "t1": 2}, "c1", 0), ({"src": "b", "t0": 2, "t1": 3}, "c2", 1)]
        clips = [{"clipId": "c1", "trackType": "video", "trackIndex": 0, "start": 1 / FPS, "end": 2},
                 {"clipId": "c2", "trackType": "video", "trackIndex": 2, "start": 2, "end": 3}]
        probs = nb.readback(placed, clips, 2, 1, FPS)
        self.assertEqual(len(probs), 2)
        self.assertIn("b plan 2-3 track 2 got 2-3 track 3", probs[0])
        self.assertIn("audio items 0 != plan 1", probs[1])


class Build(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fe-nb-"))
        home = self.tmp / "home"
        home.mkdir()
        (home / "connector.json").write_text(json.dumps({"node": sys.executable, "server": str(FAKE)}))
        self.project = self.tmp / "Film"
        (self.project / ".claude").mkdir(parents=True)
        (self.project / "CLAUDE.md").write_text("# test\n")
        shutil.copy(SKILL / "assets" / "harness" / "claude-settings.json", self.project / ".claude" / "settings.json")
        self.log = self.tmp / "requests.jsonl"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("FAKE_", "FILM_EDITOR_CONNECTOR_"))}
        self.env.update(FILM_EDITOR_HOME=str(home), FAKE_LOG=str(self.log),
                        FAKE_PROJECT_PATH=str(self.project / "Sandbox.prproj"))
        pkg_dir = self.tmp / "pkg"
        pkg_dir.mkdir()
        (pkg_dir / "spec.json").write_text(json.dumps({"graphics_layers": [
            {"file": "title_plate.mov", "role": "plates", "z_order": 0, "seq_in": 0, "seq_out": 4},
            {"file": "title_type.mov", "role": "type", "z_order": 2, "seq_in": 0.5, "seq_out": 4,
             "native_keyframes": [{"prop": "opacity", "t_seq": 0.5, "value": 0, "ease": "ease"},
                                  {"prop": "opacity", "t_seq": 1.0, "value": 100}]}]}))
        self.pkg = pkg_dir / "spec.json"
        self.plan = self.tmp / "plan.json"
        self.plan.write_text(json.dumps({
            "size": [1920, 1080], "fps": 30,
            "video": [
                {"kind": "clip", "src": "A001.mov", "t0": 0, "t1": 4, "sourceIn": 10, "sourceOut": 14},
                {"kind": "clip", "src": "B002.mov", "t0": 4, "t1": 6, "sourceIn": 0, "sourceOut": 2,
                 "lumetri": {"saturation": 80, "contrast": 10}},
                {"kind": "photo", "src": "portrait.jpg", "t0": 1, "t1": 3, "box": [960, 0, 960, 1080],
                 "slide": {"from_x": 1600, "to_x": 1440, "t": [1, 2]}},
            ],
            "audio": [
                {"src": "song.wav", "t0": 0, "t1": 6, "sourceIn": 0, "sourceOut": 6, "gain": -6, "fin": 0.5,
                 "env": [[3, -12]]},
                {"src": "interview.mov", "t0": 2, "t1": 5, "sourceIn": 30, "sourceOut": 33, "role": "secondary"},
            ],
            "markers": [{"time": 4, "name": "chapter 2"}],
        }))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def build(self, *extra, **env):
        p = subprocess.run([sys.executable, str(SCRIPT), "--plan", str(self.plan), "--name", "Test v01",
                            "--pkg", str(self.pkg), "--project", str(self.project), "--expect-project", "Sandbox.prproj",
                            "--assume-lease", "--timeout", "20", *extra],
                           capture_output=True, text=True, env={**self.env, **env}, timeout=120)
        return p.returncode, p.stdout, p.stderr

    def calls(self, tool=None):
        msgs = [json.loads(l) for l in self.log.read_text().splitlines()]
        return [m["params"] for m in msgs if m.get("method") == "tools/call" and (tool is None or m["params"]["name"] == tool)]

    def test_full_build_removes_linked_halves_and_reads_back_clean(self):
        rc, out, err = self.build()
        self.assertEqual(rc, 0, out + err)
        report = json.loads((self.tmp / "build_Test_v01.json").read_text())
        self.assertEqual(report["readback_problems"], [])
        self.assertEqual(report["linked_halves_removed"], 3)     # A001 and B002 audio, interview.mov video
        self.assertFalse(report["saved"])
        self.assertEqual(self.calls("save_project"), [])
        removes = self.calls("remove_clip")
        self.assertTrue(all(r["arguments"]["includeLinked"] is False for r in removes))
        # cover-fit used Premiere's dimensions (portrait), not ffprobe's
        info = self.calls("get_project_item_info")
        self.assertEqual(len(info), 1)
        # Lumetri by index, never by name
        props = [c["arguments"]["property"] for c in self.calls("set_effect_property")]
        self.assertEqual(sorted(props), [16, 20])
        # picture locked during audio placement and unlocked after
        locks = [c["arguments"]["locked"] for c in self.calls("set_track_locked")]
        self.assertEqual(locks, [True] * (len(locks) // 2) + [False] * (len(locks) // 2))
        names = [c["arguments"]["name"] for c in self.calls("rename_track")]
        self.assertIn("GFX 1", names)
        self.assertIn("SECONDARY", names)

    def test_readback_catches_a_misplaced_clip(self):
        rc, out, err = self.build(FAKE_SHIFT="B002.mov")
        self.assertEqual(rc, 6, out + err)
        report = json.loads((self.tmp / "build_Test_v01.json").read_text())
        self.assertTrue(any("B002.mov" in p for p in report["readback_problems"]))

    def test_wrong_project_stops_before_any_mutation(self):
        rc, out, err = self.build(FAKE_PROJECT="Other Film.prproj")
        self.assertEqual(rc, 7, out + err)
        self.assertIn("never switch projects", err)
        self.assertEqual(self.calls("create_sequence"), [])

    def test_same_name_project_elsewhere_stops(self):
        rc, out, err = self.build(FAKE_PROJECT_PATH="/Volumes/Backup/Sandbox.prproj")
        self.assertEqual(rc, 7, out + err)
        self.assertIn("not inside the project root", err)
        self.assertEqual(self.calls("create_sequence"), [])

    def test_another_open_project_stops(self):
        rc, out, err = self.build(FAKE_OTHER_OPEN="Old.prproj")
        self.assertEqual(rc, 7, out + err)
        self.assertEqual(self.calls("create_sequence"), [])

    def test_new_sequence_must_become_active_before_any_placement(self):
        rc, out, err = self.build(FAKE_NO_ACTIVATE="yes")
        self.assertEqual(rc, 2, out + err)
        self.assertIn("active sequence", err)
        self.assertEqual(self.calls("overwrite_clip"), [])

    def test_ambiguous_item_names_stop(self):
        rc, out, err = self.build(FAKE_DUPLICATE="A001.mov")
        self.assertEqual(rc, 2, out + err)
        self.assertIn("named 'A001.mov'", err)

    def test_save_only_when_asked_and_clean(self):
        rc, out, err = self.build("--save")
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(len(self.calls("save_project")), 1)
        rc, out, err = self.build("--save", FAKE_SHIFT="B002.mov")
        self.assertEqual(rc, 6)

    def test_dry_run_needs_no_premiere(self):
        p = subprocess.run([sys.executable, str(SCRIPT), "--plan", str(self.plan), "--name", "x", "--pkg", str(self.pkg),
                            "--dry-run"], capture_output=True, text=True, env=self.env)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("title_type.mov", p.stdout)
        self.assertFalse(self.log.exists())

    def test_live_build_needs_the_lease(self):
        p = subprocess.run([sys.executable, str(SCRIPT), "--plan", str(self.plan), "--name", "x",
                            "--project", str(self.project), "--expect-project", "Sandbox.prproj"],
                           capture_output=True, text=True, env=self.env, timeout=60)
        self.assertEqual(p.returncode, 7, p.stdout + p.stderr)
        self.assertFalse(self.log.exists())


import premiere_levels as pl  # noqa: E402
import native_finish as nf  # noqa: E402


class Levels(unittest.TestCase):
    def test_clip_level_scale(self):
        self.assertAlmostEqual(pl.db_to_level(0), 0.17783, places=5)
        self.assertAlmostEqual(pl.db_to_level(3.0), 0.2512, places=4)
        self.assertAlmostEqual(pl.db_to_level(7.8), 0.4365, places=4)
        self.assertAlmostEqual(pl.db_to_level(15), 1.0)
        for db in (-30, -6, 0, 2.5, 15):
            self.assertAlmostEqual(pl.level_to_db(pl.db_to_level(db)), db)
        self.assertEqual(pl.level_to_db(0), float("-inf"))

    def test_hard_limiter_maximum_amplitude(self):
        self.assertAlmostEqual(pl.db_to_limiter(0), 1.0)
        self.assertAlmostEqual(pl.db_to_limiter(-2.5), 0.975)
        self.assertAlmostEqual(pl.db_to_limiter(-15), 0.85)
        self.assertAlmostEqual(pl.db_to_limiter(-100), 0.0)
        self.assertAlmostEqual(pl.limiter_to_db(0.85), -15)
        self.assertAlmostEqual(pl.limiter_to_db(0.975), -2.5)
        with self.assertRaises(ValueError):
            pl.db_to_limiter(1)
        with self.assertRaises(ValueError):
            pl.limiter_to_db(1.2)
        self.assertEqual(pl.LIMIT_TRUE_PEAK_INDEX, 7)

    def test_deliver_never_overwrites_and_falls_back_without_hard_links(self):
        tmp = Path(tempfile.mkdtemp(prefix="fe-dl-"))
        try:
            src, out = tmp / "f.r2.wav", tmp / "f.wav"
            src.write_bytes(b"new")
            real = os.link
            os.link = lambda *a, **k: (_ for _ in ()).throw(OSError(1, "Operation not permitted"))
            try:
                nf.deliver(src, out)
            finally:
                os.link = real
            self.assertEqual(out.read_bytes(), b"new")
            self.assertFalse(src.exists())
            src.write_bytes(b"newer")
            with self.assertRaises(nb.BuildError):
                nf.deliver(src, out)
            self.assertEqual(out.read_bytes(), b"new")
            self.assertTrue(src.exists())
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_correction(self):
        self.assertEqual(nf.correction({"I": -16.4, "TP": -3}, -16.5, -2, 0.5), (0.0, None))
        self.assertEqual(nf.correction({"I": -20, "TP": -8}, -16.5, -2, 0.5), (3.5, None))
        off, note = nf.correction({"I": -20, "TP": -4}, -16.5, -2, 0.5)
        self.assertEqual(off, 2.0)
        self.assertIn("true peak", note)
        self.assertEqual(nf.correction({"I": -14, "TP": -1}, -16.5, -2, 0.5), (-2.5, None))


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg not installed")
class Finish(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fe-nf-"))
        home = self.tmp / "home"
        home.mkdir()
        (home / "connector.json").write_text(json.dumps({"node": sys.executable, "server": str(FAKE)}))
        self.project = self.tmp / "Film"
        (self.project / ".claude").mkdir(parents=True)
        (self.project / "CLAUDE.md").write_text("# test\n")
        self.log = self.tmp / "requests.jsonl"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("FAKE_", "FILM_EDITOR_CONNECTOR_"))}
        self.env.update(FILM_EDITOR_HOME=str(home), FAKE_LOG=str(self.log), FAKE_SEQUENCE="Film v07",
                        FAKE_PROJECT_PATH=str(self.project / "Sandbox.prproj"))
        self.out = self.tmp / "exports" / "Film_v07.wav"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def finish(self, *extra, **env):
        p = subprocess.run([sys.executable, str(SKILL / "scripts" / "native_finish.py"), "--project", str(self.project),
                            "--expect-project", "Sandbox.prproj", "--sequence", "Film v07", "--out", str(self.out),
                            "--target", "-16.5", "--assume-lease", "--timeout", "60", *extra],
                           capture_output=True, text=True, env={**self.env, **env}, timeout=180)
        return p.returncode, p.stdout, p.stderr

    def volume_calls(self):
        msgs = [json.loads(l) for l in self.log.read_text().splitlines()]
        return [m["params"]["arguments"] for m in msgs
                if m.get("method") == "tools/call" and m["params"]["name"] == "set_track_volume"]

    def test_gain_only_same_offset_on_every_track_then_verified(self):
        rc, out, err = self.finish()
        self.assertEqual(rc, 0, out + err)
        qa = json.loads(Path(f"{self.out}.qa.json").read_text())
        self.assertTrue(qa["loudness_ok"] and qa["true_peak_ok"], qa)
        self.assertGreaterEqual(len(qa["rounds"]), 2)                  # corrected, then re-exported and measured
        self.assertAlmostEqual(nf.measure(self.out)["I"], qa["final"]["I"], places=1)
        vols = self.volume_calls()
        self.assertEqual(len(vols), 4)
        self.assertEqual(len({v["volumeDb"] for v in vols}), 1)        # one delta for every track: balance kept
        self.assertTrue(self.out.exists())

    def test_never_overwrites_an_export(self):
        self.out.parent.mkdir(parents=True)
        self.out.write_bytes(b"approved")
        rc, out, err = self.finish()
        self.assertEqual(rc, 1, out + err)
        self.assertIn("never overwritten", err)
        self.assertEqual(self.out.read_bytes(), b"approved")

    def test_track_gain_ceiling_never_turns_a_boost_into_a_cut(self):
        rc, out, err = self.finish("--max-track-gain", "6", FAKE_TRACK_DB="8")
        self.assertEqual(rc, 6, out + err)
        qa = json.loads(Path(f"{self.out}.qa.json").read_text())
        self.assertEqual(qa["gain_applied_db"], 0)
        self.assertEqual(self.volume_calls(), [])
        self.assertTrue(any("ceiling" in n for n in qa["notes"]))

    def test_wrong_project_path_stops(self):
        rc, out, err = self.finish(FAKE_PROJECT_PATH="/elsewhere/Sandbox.prproj")
        self.assertEqual(rc, 7, out + err)
        self.assertFalse(self.out.exists())

    def test_true_peak_ceiling_limits_the_offset_and_reports_it(self):
        rc, out, err = self.finish("--tp", "-15")
        self.assertEqual(rc, 6, out + err)
        qa = json.loads(Path(f"{self.out}.qa.json").read_text())
        self.assertFalse(qa["loudness_ok"])
        self.assertTrue(qa["true_peak_ok"])
        self.assertTrue(any("true peak" in n for n in qa["notes"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
