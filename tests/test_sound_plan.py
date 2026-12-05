#!/usr/bin/env python3
"""Tests for scripts/sound_plan.py (standard library; synthetic plans only, no network, no ffmpeg needed).

    python3 tests/test_sound_plan.py
"""
import io
import json
import os
import sys
import tempfile
import unittest
import wave
from contextlib import redirect_stdout
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fe_testkit import ModuleEnv  # noqa: E402
import sound_plan as sp  # noqa: E402
import native_build as nb  # noqa: E402

ENV = ModuleEnv(FILM_EDITOR_STORAGE_POLICY=os.environ.get("FILM_EDITOR_STORAGE_POLICY") or str(Path(__file__).resolve().parent / "fixtures" / "storage-policy-tests.json"))
ENV.install(globals())

SR = sp.SR


def cue(id, t=None, purpose="impact", kind="synth", category="tap", ref=None, **kw):
    anchor = {"event": f"event for {id}"}
    if t is not None:
        anchor["t"] = t
    if ref is not None:
        anchor["ref"] = ref
    src = {"kind": kind}
    if kind == "synth":
        src["category"] = category
    src.update(kw.pop("source", {}))
    return dict({"id": id, "anchor": anchor, "purpose": purpose, "why": "a reason", "relation": "sync",
                 "source": src}, **kw)


def rules_of(res):
    return [(p["id"], p["rule"]) for p in res["problems"]]


class Check(unittest.TestCase):
    def test_clean_plan_passes(self):
        res = sp.check({"cues": [cue("a", 1.0), cue("b", ref="cut1", purpose="transition", relation="lead",
                                                      offset_ms=200, category="air-soft")]},
                       events=[{"id": "cut1", "type": "cut", "t": 4.0}], duration=10)
        self.assertEqual(res["problems"], [], res["problems"])
        self.assertEqual([round(c["_onset"], 3) for c in res["placed"]], [1.0, 3.8])

    def test_unplaced_cue_dropped_with_reason(self):
        res = sp.check({"cues": [cue("ok", 1.0), cue("nowhere"), cue("ghost", ref="missing-marker")]}, duration=10)
        self.assertEqual([c["id"] for c in res["placed"]], ["ok"])
        reasons = {d["id"]: d["reason"] for d in res["dropped"]}
        self.assertIn("no anchor time", reasons["nowhere"])
        self.assertIn("missing-marker", reasons["ghost"])
        self.assertIn(("nowhere", "unplaced"), rules_of(res))

    def test_density_violation(self):
        many = [cue(f"c{i}", 0.5 + i * 1.0, purpose="foley") for i in range(9)]   # 9 onsets in 10 s, cap 6.7
        res = sp.check({"cues": many}, duration=12)
        self.assertIn("density", [p["rule"] for p in res["problems"]])
        sparse = [cue(f"c{i}", 0.5 + i * 2.0, purpose="foley") for i in range(5)]
        self.assertNotIn("density", [p["rule"] for p in sp.check({"cues": sparse}, duration=12)["problems"]])
        loose = sp.check({"cues": many}, duration=12, rules={"density_per_s": 1.0})
        self.assertNotIn("density", [p["rule"] for p in loose["problems"]])

    def test_same_purpose_spacing(self):
        res = sp.check({"cues": [cue("a", 1.0), cue("b", 2.0)]}, duration=10)       # impacts 1 s apart, need 2 s
        self.assertIn(("b", "spacing"), rules_of(res))

    def test_impact_out_of_sync(self):
        res = sp.check({"cues": [cue("late", 2.0, relation="lag", offset_ms=120),
                                 cue("ok", 5.0, relation="lag", offset_ms=20)]}, duration=10)
        self.assertIn(("late", "sync"), rules_of(res))
        self.assertNotIn(("ok", "sync"), rules_of(res))

    def test_anticipation_must_lead(self):
        res = sp.check({"cues": [cue("lagging", 2.0, purpose="anticipation", relation="lag", offset_ms=200,
                                     category="swell"),
                                 cue("leading", 6.0, purpose="anticipation", relation="lead", offset_ms=400,
                                     category="swell")]}, duration=10)
        self.assertIn(("lagging", "lead"), rules_of(res))
        self.assertNotIn(("leading", "lead"), rules_of(res))

    def test_dialogue_overlap_flagged(self):
        plan = {"cues": [cue("over", 2.0), cue("protected", 5.0, dialogue={"protect": True, "duck_db": 9}),
                         cue("clear", 8.0)]}
        res = sp.check(plan, dialogue=[{"t0": 1.5, "t1": 6.0}], duration=10)
        self.assertIn(("over", "dialogue"), rules_of(res))
        self.assertNotIn(("protected", "dialogue"), rules_of(res))
        self.assertNotIn(("clear", "dialogue"), rules_of(res))

    def test_library_without_license(self):
        res = sp.check({"cues": [cue("lib", 1.0, kind="library", duration=1.0, source={"file": "door.wav"}),
                                 cue("lic", 4.0, kind="library", duration=1.0,
                                     source={"file": "door2.wav", "license": "CC0"})]}, duration=10)
        self.assertIn(("lib", "license"), rules_of(res))
        self.assertNotIn(("lic", "license"), rules_of(res))

    def test_voice_and_reaction_refused(self):
        res = sp.check({"cues": [cue("v", 1.0, kind="voice", duration=1.0),
                                 cue("r", 2.0, kind="reaction", duration=1.0),
                                 cue("fake", 3.0, kind="library", duration=1.0,
                                     source={"file": "crowd-laugh.wav", "license": "CC0"}),
                                 cue("real", 4.0, purpose="foley", kind="location", duration=1.5,
                                     source={"ref": "clip-07.mov"})]}, duration=10)
        self.assertEqual({d["id"] for d in res["dropped"]}, {"v", "r", "fake"})
        self.assertTrue(all("never" in d["reason"] for d in res["dropped"]))
        self.assertEqual([c["id"] for c in res["placed"]], ["real"])
        self.assertTrue(res["placed"][0]["_authentic"])

    def test_designed_cannot_claim_authentic(self):
        res = sp.check({"cues": [cue("a", 1.0, authentic=True)]}, duration=10)
        self.assertIn(("a", "honesty"), rules_of(res))
        self.assertFalse(res["placed"][0]["_authentic"])

    def test_past_duration_and_required_fields(self):
        bad = cue("late", 12.0)
        bad["why"] = " "
        bad["purpose"] = None
        res = sp.check({"cues": [bad, cue("nolen", 1.0, kind="library", source={"file": "x.wav", "license": "CC0"})]},
                       duration=10)
        self.assertEqual({d["id"] for d in res["dropped"]}, {"late", "nolen"})
        self.assertIn(("late", "why"), rules_of(res))
        self.assertIn(("late", "purpose"), rules_of(res))

    def test_silence_suggested_for_busy_plans(self):
        many = [cue(f"c{i}", 1.0 + i * 3.0, purpose="foley") for i in range(9)]
        res = sp.check({"cues": many}, duration=40)
        self.assertTrue(any("silence" in w["message"] for w in res["warnings"]))
        many.append(cue("hush", 29.0, purpose="silence", kind="silence", duration=1.0))
        self.assertFalse(any("silence" in w["message"] for w in sp.check({"cues": many}, duration=40)["warnings"]))

    def test_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as d:
            good, bad = Path(d) / "good.json", Path(d) / "bad.json"
            good.write_text(json.dumps({"cues": [cue("a", 1.0)]}))
            bad.write_text(json.dumps({"cues": [cue("a")]}))
            with redirect_stdout(io.StringIO()):
                self.assertEqual(sp.main(["check", str(good), "--duration", "5"]), 0)
                self.assertEqual(sp.main(["check", str(bad), "--duration", "5", "--json"]), 2)


class Render(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.dir = Path(self.td.name)

    def tearDown(self):
        self.td.cleanup()

    def test_stem_exact_length_and_onset_at_anchor(self):
        plan = {"fps": 30, "cues": [cue("hit", ref="door", category="tap", gain_db=-3.0,
                                        fades={"in_ms": 0, "out_ms": 30, "shape": "equal-power"}),
                                    cue("ghost")]}
        out = self.dir / "stem.wav"
        rep, frag = sp.render(plan, 4.0, out, events=[{"id": "door", "type": "impact", "t": 1.5}],
                              fragment=self.dir / "f.json", seq_in=10.0)
        with wave.open(str(out), "rb") as w:
            self.assertEqual((w.getnchannels(), w.getframerate(), w.getnframes()), (2, SR, 4 * SR))
            raw = w.readframes(w.getnframes())
        left = [int.from_bytes(raw[i:i + 3], "little", signed=True) for i in range(0, len(raw), 6)]
        first = next(i for i, v in enumerate(left) if abs(v) > 8388608 * 1e-3)
        self.assertLess(abs(first / SR - 1.5), 0.01)
        self.assertEqual(max(abs(v) for v in left[:int(1.49 * SR)]), 0)
        self.assertEqual([d["id"] for d in rep["dropped"]], ["ghost"])
        self.assertEqual(frag["audio"][0]["role"], "secondary sfx")
        self.assertAlmostEqual(frag["audio"][0]["t0"], 10.0)

    def test_unprotected_dialogue_cue_is_not_rendered(self):
        plan = {"cues": [cue("over", 2.0), cue("clear", 8.0)]}
        rep, frag = sp.render(plan, 10.0, self.dir / "s.wav", dialogue=[{"t0": 1.5, "t1": 6.0}],
                              fragment=self.dir / "f.json")
        self.assertIn("over", [d["id"] for d in rep["dropped"]])
        self.assertEqual(frag["audio"][0]["cues"], ["clear"])

    def test_cli_fps_wins_and_more_human_names_refused(self):
        res = sp.check({"fps": 25, "cues": [cue("a", 1.0)]}, rules={"fps": 30}, duration=5)
        self.assertEqual(res["fps"], 30)
        for name in ("people_talking.wav", "kids_giggle.wav", "audience_shout.wav"):
            r = sp.check({"cues": [cue("x", 1.0, kind="library", source={"file": name, "license": "CC0"})]}, duration=5)
            self.assertTrue(r["problems"] or r["dropped"], name)

    def test_lead_and_trim_apply(self):
        plan = {"cues": [cue("air", 2.0, purpose="transition", category="air-soft", relation="lead", offset_ms=200,
                             duration=0.3)]}
        rep, _ = sp.render(plan, 3.0, self.dir / "s.wav")
        ev = rep["stem_events"][0]
        self.assertEqual(ev["sample"], int(1.8 * SR))
        self.assertLessEqual(ev["samples"], int(0.3 * SR))

    def test_authentic_and_designed_preserved_in_fragment(self):
        plan = {"cues": [
            cue("bed", 0.0, purpose="ambience-bed", kind="location", duration=6.0, gain_db=-18,
                source={"ref": "street.wav", "src_in": 12.0}, fades={"in_ms": 500, "out_ms": 500}),
            cue("door", 2.0, purpose="foley", kind="location", duration=1.0, source={"ref": "door-take.wav"}),
            cue("lib", 4.0, purpose="texture", kind="library", duration=1.0,
                source={"file": "rain.wav", "license": "CC0 1.0"}),
            cue("tick", 5.0, purpose="foley", category="tick")]}
        rep, frag = sp.render(plan, 8.0, self.dir / "s.wav", fragment=self.dir / "f.json", seq_in=30.0)
        by = {i["id"]: i for i in frag["audio"]}
        self.assertEqual((by["bed"]["role"], by["bed"]["authentic"]), ("location ambience", True))
        self.assertEqual((by["door"]["role"], by["door"]["authentic"]), ("location", True))
        self.assertEqual((by["lib"]["role"], by["lib"]["authentic"], by["lib"]["license"]), ("secondary sfx", False, "CC0 1.0"))
        self.assertEqual((by["sound-plan-stem"]["authentic"], by["sound-plan-stem"]["cues"]), (False, ["tick"]))
        self.assertAlmostEqual(by["bed"]["t0"], 30.0)
        self.assertAlmostEqual(by["bed"]["sourceOut"] - by["bed"]["sourceIn"], 6.0)
        self.assertAlmostEqual(by["bed"]["fin"], 0.5)
        self.assertEqual([e["id"] for e in rep["stem_events"]], ["tick"])
        plan_file = self.dir / "plan.json"
        plan_file.write_text(json.dumps({"size": [1920, 1080], "fps": 30, "video": [], "audio": frag["audio"]}))
        _, _, _, auds = nb.load_plan(plan_file, [], 30)
        self.assertEqual({nb.audio_tier(a) for a in auds}, {"ambience", "spine", "secondary"})


EVENTS = [{"id": "e1", "type": "location-change", "t": 0.0, "audio": "street.wav", "label": "market"},
          {"id": "e2", "type": "cut", "t": 3.0},
          {"id": "e3", "type": "transition", "t": 6.0, "transition": "whip"},
          {"id": "e4", "type": "transition", "t": 9.0, "transition": "dissolve"},
          {"id": "e5", "type": "joke-beat", "t": 12.0, "label": "the dog steals the bread"},
          {"id": "e6", "type": "reaction", "t": 13.0},
          {"id": "e7", "type": "reveal", "t": 16.0},
          {"id": "e8", "type": "impact", "t": 19.0},
          {"id": "e9", "type": "title-in", "t": 22.0},
          {"id": "e10", "type": "joke-beat", "t": 25.0}]


class FromEvents(unittest.TestCase):
    def plan(self, tone, **kw):
        return sp.from_events(EVENTS, tone, duration=28.0, **kw)

    def test_comedic_vs_calm(self):
        com, calm = self.plan("comedic"), self.plan("calm")
        cp = [c["purpose"] for c in com["cues"]]
        self.assertIn("comedic", cp)
        self.assertIn("silence", cp)
        sil = next(c for c in com["cues"] if c["purpose"] == "silence")
        self.assertEqual((sil["relation"], sil["anchor"]["ref"]), ("lead", "e5"))
        self.assertNotIn("comedic", [c["purpose"] for c in calm["cues"]])
        self.assertTrue(all(c["source"]["kind"] in ("location", "silence") or c["purpose"] == "transition"
                            for c in calm["cues"]), calm["cues"])
        self.assertEqual(calm["cues"][0]["purpose"], "ambience-bed")
        self.assertTrue(calm["cues"][0]["source"]["kind"] == "location")
        self.assertLess(len(calm["cues"]), len(com["cues"]))

    def test_bounded_and_motivated(self):
        for tone in sp.TONES:
            p = self.plan(tone)
            heavy = [c for c in p["cues"] if c["purpose"] != "silence"]
            self.assertLessEqual(len(heavy), max(1, int(28.0 / 4.0)), tone)
            for c in p["cues"]:
                self.assertTrue(c["why"].strip() and c["anchor"]["ref"] and c["anchor"]["event"], c)
            whooshes = [c["anchor"]["ref"] for c in p["cues"] if c["purpose"] == "transition"]
            self.assertNotIn("e4", whooshes, tone)                    # a dissolve never gets a whoosh
            self.assertFalse(any(c["source"]["kind"] in ("synth", "library") and c["anchor"]["ref"] == "e6"
                                 for c in p["cues"]), tone)          # a reaction is never designed
            res = sp.check(p, duration=28.0)
            self.assertEqual(res["dropped"], [], tone)
            self.assertEqual(res["problems"], [], (tone, res["problems"]))
        self.assertIn("e3", [c["anchor"]["ref"] for c in self.plan("energetic")["cues"]])

    def test_documentary_is_sparser(self):
        self.assertLessEqual(len(self.plan("energetic", film_type="documentary")["cues"]),
                             len(self.plan("energetic")["cues"]))

    def test_cli_writes_plan(self):
        with tempfile.TemporaryDirectory() as d:
            ev, out = Path(d) / "ev.json", Path(d) / "plan.json"
            ev.write_text(json.dumps({"events": EVENTS}))
            with redirect_stdout(io.StringIO()):
                self.assertEqual(sp.main(["from-events", str(ev), "--tone", "comedic", "--duration", "28",
                                          "--out", str(out)]), 0)
                self.assertEqual(sp.main(["check", str(out), "--duration", "28"]), 0)


if __name__ == "__main__":
    unittest.main(verbosity=1)
