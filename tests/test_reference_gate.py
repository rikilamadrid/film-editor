#!/usr/bin/env python3
"""Reference conformance gate: synthetic fingerprints, and ffmpeg colour-bar clips with known cuts.

Covers tolerances, intent (declared divergence, undeclared deviation), the derivation guard and grammar extraction.

    python3 tests/test_reference_gate.py
"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
import reference_gate as G  # noqa: E402

GATE = SKILL / "scripts" / "reference_gate.py"
FINGERPRINT = SKILL / "scripts" / "reference_fingerprint.py"
HAVE_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def fp(durations, label="x", audio=None, text=None, blueprint=None, given=True):
    """A minimal fingerprint with the fields the gate reads, built from shot lengths."""
    shots, t = [], 0.0
    for i, d in enumerate(durations):
        shots.append({"n": i + 1, "start": round(t, 3), "end": round(t + d, 3), "duration": d,
                      "enters": "start" if i == 0 else "cut", "exits": "end" if i == len(durations) - 1 else "cut"})
        t += d
    dur = round(t, 3)
    out = {"schema": 2, "label": label, "source": {"file": f"/synthetic/{label}.mp4", "duration_s": dur, "fps": 25.0},
           "pacing": {"shot_count": len(shots), "cuts": {"strong": 0, "probable": 0, "given": len(shots) - 1 if given else 0},
                      "shot_changes_per_minute": round(60 * (len(shots) - 1) / dur, 1),
                      "curves_per_second": {"intensity": [0.5] * int(dur), "loudness": None}},
           "shots": shots, "black_segments": [], "black_total_s": 0.0, "audio": audio}
    if text is not None:
        out["on_screen_text"] = text
    if blueprint is not None:
        out["blueprint"] = blueprint
    return out


def result(rep, metric):
    return next(r for r in rep["metrics"] if r["metric"] == metric)


class Grading(unittest.TestCase):
    def test_relative_absolute_and_floor_bands(self):
        tol = G.tolerances()
        self.assertEqual(G.grade("median_shot_s", 2.0, 2.2, tol)[0], "PASS")
        self.assertEqual(G.grade("median_shot_s", 2.0, 2.5, tol)[0], "NEAR")
        self.assertEqual(G.grade("median_shot_s", 2.0, 3.0, tol)[0], "MISS")
        self.assertEqual(G.grade("share_under_1s", 0.2, 0.35, tol)[0], "NEAR")
        self.assertEqual(G.grade("pacing_curve_correlation", 1.0, 0.7, tol)[0], "PASS")
        self.assertEqual(G.grade("pacing_curve_correlation", 1.0, 0.1, tol)[0], "MISS")
        self.assertEqual(G.grade("section_shots", 1, 2, tol)[0], "PASS", "one shot either way is within the floor")
        self.assertEqual(G.grade("section_shots", 1, 4, tol)[0], "MISS")
        self.assertEqual(G.grade("median_shot_s", None, 2.0, tol)[0], "N/A")

    def test_tolerances_are_configurable_and_checked(self):
        tol = G.tolerances(overrides=["median_shot_s=0.5,0.9"])
        self.assertEqual(G.grade("median_shot_s", 2.0, 3.0, tol)[0], "PASS")
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "tol.json"
            f.write_text(json.dumps({"share_over_4s": {"pass": 0.0, "near": 0.01}}))
            self.assertEqual(G.grade("share_over_4s", 0.1, 0.2, G.tolerances(str(f)))[0], "MISS")
        with self.assertRaises(G.GateError):
            G.tolerances(overrides=["no_such_metric=1,2"])
        with self.assertRaises(G.GateError):
            G.tolerances(overrides=["median_shot_s=fast"])


class FingerprintComparison(unittest.TestCase):
    REF = [3, 3, 1, 1, 0.8, 0.7, 1, 3, 4, 3]

    def test_same_pacing_at_another_length_passes_the_pacing_rows(self):
        ref = fp(self.REF, "ref")
        ren = fp([d * 1.05 for d in self.REF], "ren")
        rep = G.build(ref, ren, G.tolerances())
        for m in ("shot_changes_per_minute", "median_shot_s", "share_under_1s", "share_over_4s", "pacing_curve_correlation"):
            self.assertEqual(result(rep, m)["result"], "PASS", m)
        self.assertEqual(result(rep, "pacing_curve_correlation")["render"], 1.0)

    def test_slow_cut_misses_with_directional_hints(self):
        rep = G.build(fp(self.REF, "ref"), fp([7, 7, 7], "slow"), G.tolerances())
        cpm = result(rep, "shot_changes_per_minute")
        self.assertEqual(cpm["result"], "MISS")
        self.assertIn("less often", cpm["what_to_adjust"])
        med = result(rep, "median_shot_s")
        self.assertEqual((med["reference"], med["render"], med["result"]), (2.0, 7.0, "MISS"))
        self.assertIn("runs longer", med["what_to_adjust"])
        self.assertEqual(result(rep, "share_over_4s")["render"], 1.0)
        self.assertGreater(rep["counts"]["MISS"], 3)

    def test_reversed_pace_shows_in_the_curve_and_names_the_fifth(self):
        shots = [4, 4, 2, 1, 1, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5]
        ref, ren = fp(shots, "accelerates"), fp(list(reversed(shots)), "decelerates")
        r = result(G.build(ref, ren, G.tolerances()), "pacing_curve_correlation")
        self.assertEqual(r["result"], "MISS")
        self.assertLess(r["render"], 0)
        self.assertRegex(r["what_to_adjust"], r"fifth [15]")
        self.assertEqual(len(r["fifths_mean_shot_s"]["render"]), 5)

    def test_missing_audio_ocr_and_beat_are_not_available_not_failures(self):
        rep = G.build(fp(self.REF), fp(self.REF), G.tolerances())
        na = {x["metric"] for x in rep["not_available"]}
        self.assertTrue({"integrated_lufs", "on_beat_share", "text_frame_share", "quiet_share"} <= na)
        self.assertEqual(rep["counts"]["MISS"], 0)
        self.assertIn("--music-json", next(x for x in rep["not_available"] if x["metric"] == "on_beat_share")["reason"])

    def test_cuts_on_beat_from_a_music_grid(self):
        grid = {"beats": [round(i * 0.5, 3) for i in range(60)], "bars": [i * 2.0 for i in range(15)],
                "phrases": [0.0, 16.0], "beat_period_s": 0.5, "tempo_confidence": 3.0, "bars_per_phrase_assumed": 8}
        on = fp([1.0] * 20, "on")                      # every cut on a beat
        off = fp([0.25] + [1.0] * 19, "off")           # every cut a quarter-beat late
        rep = G.build(on, off, G.tolerances(), music=grid, ref_music=grid)
        r = result(rep, "on_beat_share")
        self.assertEqual((r["reference"], r["render"], r["result"]), (1.0, 0.0, "MISS"))
        self.assertIn("Fewer cuts land on the beat", r["what_to_adjust"])
        self.assertIsNotNone(r["expected_by_chance"]["render"])
        weak = dict(grid, tempo_confidence=1.1)
        r = result(G.build(on, off, G.tolerances(), music=weak, ref_music=grid), "on_beat_share")
        self.assertEqual(r["result"], "N/A")
        self.assertIn("unreliable", r["not_available"])

    def test_sound_and_text_profiles(self):
        def audio(lufs, quiet):
            return {"integrated_lufs": lufs, "lra_lu": 6.0, "true_peak_dbfs": -2.0, "quiet_moments": quiet}
        ref = fp(self.REF, "r", audio=audio(-16.0, [{"start": 5.0, "end": 6.0}]),
                 text=[{"text": [{"string": "A"}]}, {"text": []}, {"text": []}, {"text": []}])
        ren = fp(self.REF, "v", audio=audio(-23.0, []), text=[{"text": [{"string": "A"}]}] * 4)
        rep = G.build(ref, ren, G.tolerances())
        self.assertEqual(result(rep, "integrated_lufs")["result"], "MISS")
        self.assertIn("delivery target", result(rep, "integrated_lufs")["what_to_adjust"])
        self.assertAlmostEqual(result(rep, "quiet_share")["reference"], 0.05, places=2)
        t = result(rep, "text_frame_share")
        self.assertEqual((t["reference"], t["render"], t["result"]), (0.25, 1.0, "MISS"))

    def test_report_separates_measured_interpret_and_unavailable_and_claims_no_quality(self):
        rep = G.build(fp(self.REF), fp([7, 7, 7]), G.tolerances())
        md = G.markdown(rep)
        for h in ("## Measured", "## To interpret", "## Not available"):
            self.assertIn(h, md)
        self.assertIn("not a judgement of quality", md)
        low = md.lower()
        for word in ("great", "excellent", "cinematic", "better film", "good edit"):
            self.assertNotIn(word, low)


class SelfCheck(unittest.TestCase):
    BP = {"target_duration_s": 10.0, "time_scale": 0.5, "uses_your_music_phrases": False, "sections": [
        {"start_s": 0.0, "end_s": 2.0, "reference_mean_shot_s": 2.0, "suggested_shots": 1, "relative_intensity": 0.2, "reference_black_share": 0.0},
        {"start_s": 2.0, "end_s": 4.0, "reference_mean_shot_s": 1.0, "suggested_shots": 2, "relative_intensity": 0.5, "reference_black_share": 0.0},
        {"start_s": 4.0, "end_s": 6.0, "reference_mean_shot_s": 0.5, "suggested_shots": 4, "relative_intensity": 0.9, "reference_black_share": 0.0},
        {"start_s": 6.0, "end_s": 8.0, "reference_mean_shot_s": 1.0, "suggested_shots": 2, "relative_intensity": 0.5, "reference_black_share": 0.0},
        {"start_s": 8.0, "end_s": 10.0, "reference_mean_shot_s": 2.0, "suggested_shots": 1, "relative_intensity": 0.2, "reference_black_share": 0.0}]}

    def test_export_cut_to_its_blueprint_passes_and_one_that_ignores_it_misses(self):
        follows = fp([2, 1, 1, 0.5, 0.5, 0.5, 0.5, 1, 1, 2], "follows")
        rep = G.build(self.BP, follows, G.tolerances(), self_check=True)
        self.assertEqual(rep["mode"], "self-check")
        self.assertEqual(rep["counts"]["MISS"], 0, [r for r in rep["metrics"] if r["result"] == "MISS"])
        ignores = fp([5, 5], "ignores")
        rep = G.build(self.BP, ignores, G.tolerances(), self_check=True)
        mid = [r for r in rep["metrics"] if r["metric"] == "section_mean_shot_s" and "section 3" in r["label"]][0]
        self.assertEqual(mid["result"], "MISS")
        self.assertIn("tighten", mid["what_to_adjust"])

    def test_bare_blueprint_switches_to_self_check_and_fingerprint_without_one_refuses(self):
        rep = G.build(self.BP, fp([2] * 5), G.tolerances())
        self.assertEqual(rep["mode"], "self-check")
        with self.assertRaises(G.GateError):
            G.build(fp([2] * 5), fp([2] * 5), G.tolerances(), self_check=True)
        with self.assertRaises(G.GateError):
            G.build({"nothing": 1}, fp([2] * 5), G.tolerances())

    def test_running_time_against_target(self):
        rep = G.build(self.BP, fp([2] * 7, "long"), G.tolerances(), self_check=True)
        r = result(rep, "duration_s")
        self.assertEqual((r["result"], r["render"]), ("MISS", 14.0))
        self.assertIn("4.0 s long", r["what_to_adjust"])


class Cli(unittest.TestCase):
    def test_cli_writes_json_and_markdown_and_strict_exit(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            (t / "ref.json").write_text(json.dumps(fp([3, 1, 1, 3], "ref")))
            (t / "ren.json").write_text(json.dumps(fp([8], "ren")))
            run = lambda *a: subprocess.run([sys.executable, str(GATE), *map(str, a)], capture_output=True, text=True)
            p = run(t / "ref.json", t / "ren.json", t / "out")
            self.assertEqual(p.returncode, 0, p.stderr)
            rep = json.loads((t / "out" / "ren.conformance.json").read_text())
            self.assertEqual(rep["mode"], "reference")
            self.assertTrue((t / "out" / "ren.conformance.md").read_text().startswith("# Conformance to a reference"))
            self.assertEqual(run(t / "ref.json", t / "ren.json", t / "out", "--strict").returncode, 2)
            bad = run(t / "missing.json", t / "ren.json", t / "out")
            self.assertNotEqual(bad.returncode, 0)
            self.assertIn("not a local file", bad.stderr)
            self.assertNotIn("Traceback", bad.stderr)


def intent(take=(), diverge=()):
    return [G.intent_item(x, "take") for x in take] + [G.intent_item(x, "diverge") for x in diverge]


class Intent(unittest.TestCase):
    REF = [3, 3, 1, 1, 0.8, 0.7, 1, 3, 4, 3]

    def test_declared_divergence_is_not_a_miss(self):
        brief = intent(take=["cuts land on phrase starts"], diverge=["our subject is slower: longer holds, fewer cuts"])
        self.assertEqual((brief[1]["dimensions"], brief[1]["direction"]), (["pace"], "up"))
        rep = G.build(fp(self.REF), fp([7, 7, 7]), G.tolerances(), intent=brief)
        for m in ("median_shot_s", "shot_changes_per_minute", "share_over_4s"):
            r = result(rep, m)
            self.assertEqual((r["result"], r["measured_result"]), ("DECLARED-DIVERGENCE", "MISS"), m)
            self.assertNotIn("undeclared", r)
            self.assertIn("Declared in the brief", r["intent"])
        self.assertGreaterEqual(rep["counts"]["DECLARED-DIVERGENCE"], 3)
        self.assertEqual(rep["counts"]["undeclared"], rep["counts"]["MISS"])
        self.assertIn("DECLARED-DIVERGENCE", G.markdown(rep))

    def test_a_divergence_in_the_other_direction_stays_a_miss(self):
        rep = G.build(fp(self.REF), fp([7, 7, 7]), G.tolerances(), intent=intent(diverge=["we cut faster and tighter"]))
        r = result(rep, "median_shot_s")
        self.assertEqual(r["result"], "MISS")
        self.assertTrue(r["undeclared"])
        self.assertIn("other way", r["intent"])

    def test_undeclared_large_deviation_is_flagged(self):
        rep = G.build(fp(self.REF), fp([7, 7, 7]), G.tolerances())
        r = result(rep, "median_shot_s")
        self.assertTrue(r["undeclared"])
        self.assertIn("Undeclared: decide whether intentional", r["intent"])
        self.assertIn("No intent brief", r["intent"])
        rep = G.build(fp(self.REF), fp([7, 7, 7]), G.tolerances(), intent=intent(take=["restraint and long holds"]))
        self.assertIn("we take this from the reference", result(rep, "median_shot_s")["intent"])

    def test_brief_from_markdown_with_tags_and_unmeasurable_lines(self):
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "intent.md"
            f.write_text("# Intent\n\n## What we take\n- typography enters late and quietly\n- cuts land on phrase starts\n\n"
                         "## Where we diverge\n- our subject is warmer\n- [pace slower] the market scenes breathe\n")
            items = G.parse_intent(f)
            self.assertEqual([i["kind"] for i in items], ["take", "take", "diverge", "diverge"])
            self.assertEqual(items[0]["dimensions"], ["text"])
            self.assertEqual(items[1]["dimensions"], ["beat"])
            self.assertEqual(items[2]["dimensions"], [])
            self.assertEqual((items[3]["dimensions"], items[3]["direction"]), (["pace"], "up"))
            rep = G.build(fp(self.REF), fp([7, 7, 7]), G.tolerances(), intent=items)
            self.assertEqual(rep["intent"]["not_measurable"], ["our subject is warmer"])
            self.assertIn("not measurable by this gate", G.markdown(rep))
            (Path(t) / "empty.md").write_text("nothing here")
            with self.assertRaises(G.GateError):
                G.parse_intent(Path(t) / "empty.md")


class DerivationGuard(unittest.TestCase):
    REF = [3, 3, 1, 1, 0.8, 0.7, 1, 3, 4, 3]

    def test_same_timing_at_any_length_is_too_close(self):
        for ren in (fp(self.REF), fp([round(d * 0.6, 2) for d in self.REF])):
            g = G.build(fp(self.REF), ren, G.tolerances())["derivation_guard"]
            self.assertEqual(g["status"], "TOO-CLOSE")
            self.assertIn("mechanical copy risk", g["message"])
            self.assertIn("Vary at least 2", g["hint"])
            self.assertTrue(g["signals"]["same_shot_length_sequence"])

    def test_same_principle_with_its_own_timing_is_not_flagged(self):
        own = fp([2.6, 3.4, 0.9, 1.2, 0.6, 1.1, 0.8, 1.4, 3.6, 2.2, 2.7])     # long-short-long, different cut times
        g = G.build(fp(self.REF), own, G.tolerances(), vary_min=3)["derivation_guard"]
        self.assertEqual(g["status"], "OK", g)
        self.assertEqual(G.build(fp(self.REF), fp([7, 7, 7]), G.tolerances())["derivation_guard"]["status"], "OK")

    def test_strict_fails_on_too_close(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            (t / "a.json").write_text(json.dumps(fp(self.REF, "a")))
            (t / "b.json").write_text(json.dumps(fp(self.REF, "b")))
            p = subprocess.run([sys.executable, str(GATE), t / "a.json", t / "b.json", t / "o", "--strict"], capture_output=True, text=True)
            self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
            self.assertIn("TOO CLOSE", p.stdout)
            self.assertIn("## Derivation guard", (t / "o" / "b.conformance.md").read_text())


class Grammar(unittest.TestCase):
    def test_principles_come_with_their_measurements(self):
        ref = fp([4, 4, 3, 2, 1, 1, 0.5, 0.5, 0.5, 0.5, 2.5], "accel",
                 audio={"integrated_lufs": -16, "lra_lu": 5, "quiet_moments": [{"start": 16.0, "end": 17.0}]})
        rep = G.build(ref, fp([2] * 10), G.tolerances())
        pr = rep["grammar"]["principles"]
        text = " ".join(x["principle"] for x in pr)
        self.assertIn("accelerates toward the end", text)
        self.assertIn("before the final cut", text)
        self.assertTrue(all(x["measured"] and x["basis"] == "interpreted from measurements" for x in pr))
        md = G.markdown(rep)
        self.assertIn("## Grammar of the reference (measured, then interpreted)", md)
        self.assertIn("Questions the numbers cannot answer", md)
        self.assertIn("is the hierarchy clear", md)


SOURCES = ["smptebars", "testsrc", "color=c=red", "rgbtestsrc", "color=c=yellow", "smptehdbars", "color=c=green",
           "testsrc2", "color=c=blue", "color=c=white"]


def make_clip(path, durations, quiet=()):
    """Colour bars and test patterns joined by hard cuts at known times, with a tone that dips at `quiet`."""
    args = ["ffmpeg", "-nostdin", "-v", "error", "-y"]
    for i, d in enumerate(durations):
        src = SOURCES[i % len(SOURCES)]
        args += ["-f", "lavfi", "-i", f"{src}{':' if '=' in src else '='}s=320x180:r=25:d={d}"]
    vol = "+".join(f"between(t,{a},{b})" for a, b in quiet) or "0"
    args += ["-f", "lavfi", "-i", f"sine=f=440:d={sum(durations)}"]
    n = len(durations)
    graph = "".join(f"[{i}:v]format=yuv420p,setsar=1[v{i}];" for i in range(n))
    graph += "".join(f"[v{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0[v];[{n}:a]volume='if({vol},0.0005,0.5)':eval=frame[a]"
    subprocess.run(args + ["-filter_complex", graph, "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "ultrafast",
                           "-c:a", "aac", str(path)], check=True)
    cuts, t = [], 0.0
    for d in durations[:-1]:
        t += d
        cuts.append(round(t, 3))
    return cuts


@unittest.skipUnless(HAVE_FFMPEG, "ffmpeg and ffprobe needed")
class EndToEnd(unittest.TestCase):
    """reference_fingerprint.py on generated clips, then the gate on its JSON."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="fe-gate-"))
        cls.out = cls.tmp / "fp"

        def fingerprint(name, durations, *extra, quiet=()):
            clip = cls.tmp / f"{name}.mp4"
            cuts = make_clip(clip, durations, quiet)
            (cls.tmp / f"{name}.cuts").write_text("\n".join(map(str, cuts)))
            subprocess.run([sys.executable, str(FINGERPRINT), str(clip), str(cls.out), "--label", name,
                            "--cuts-file", str(cls.tmp / f"{name}.cuts"), *extra], check=True, capture_output=True)
            return cls.out / f"{name}.fingerprint.json"
        ref = [3, 3, 1, 1, 0.8, 0.7, 1, 3, 4, 3]
        cls.ref = fingerprint("ref", ref, "--blueprint", "14", quiet=[(9.5, 10.5)])
        # the same shape compressed to 14 s: every shot about two thirds as long
        cls.close = fingerprint("close", [round(d * 14 / 20.5, 2) for d in ref], "--review", quiet=[(6.5, 7.2)])
        cls.slow = fingerprint("slow", [6, 7, 7], "--review")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def gate(self, *args):
        p = subprocess.run([sys.executable, str(GATE), *map(str, args), str(self.tmp / "gate")], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        label = Path(str(args[-1])).name.split(".")[0]
        return json.loads((self.tmp / "gate" / f"{label}.conformance.json").read_text())

    def test_known_cuts_are_measured_and_compared(self):
        ref = json.loads(self.ref.read_text())
        self.assertEqual(ref["pacing"]["shot_count"], 10, "the cut list makes the reference's shots exact")
        close, slow = self.gate(self.ref, self.close), self.gate(self.ref, self.slow)
        self.assertEqual(result(close, "pacing_curve_correlation")["result"], "PASS")
        med = result(close, "median_shot_s")
        self.assertNotEqual(med["result"], "PASS")
        self.assertIn("shorter", med["what_to_adjust"])
        self.assertEqual(result(close, "integrated_lufs")["result"], "PASS")
        for m in ("shot_changes_per_minute", "median_shot_s", "share_over_4s"):
            self.assertEqual(result(slow, m)["result"], "MISS", m)
        self.assertGreater(slow["counts"]["MISS"], close["counts"]["MISS"])
        self.assertEqual(close["derivation_guard"]["status"], "TOO-CLOSE", "the same cuts scaled to 14 s are a copy")
        self.assertEqual(slow["derivation_guard"]["status"], "OK")

    def test_self_check_against_the_reference_blueprint(self):
        rep = self.gate("--self-check", self.ref, self.close)
        self.assertEqual(rep["mode"], "self-check")
        self.assertEqual(rep["reference"]["blueprint_target_s"], 14.0)
        self.assertEqual(result(rep, "duration_s")["result"], "PASS")
        self.assertTrue(any(r["metric"] == "section_shots" for r in rep["metrics"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
