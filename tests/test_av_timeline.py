#!/usr/bin/env python3
"""Tests for scripts/av_timeline.py: the shared audiovisual timeline (pure Python; the onset test needs ffmpeg).

    python3 tests/test_av_timeline.py
"""
import json
import math
import random
import shutil
import struct
import sys
import tempfile
import unittest
import wave
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
import av_timeline as av  # noqa: E402
import transition_select  # noqa: E402

FPS = 30.0


def tl(*events, duration=None):
    return av.timeline([dict({"source": "test"}, **e) for e in events], duration=duration)


class Schema(unittest.TestCase):
    def test_valid_and_invalid(self):
        good = tl({"t": 1.0, "kind": "cut", "id": "a"}, {"t": 2.0, "kind": "dialogue", "id": "d", "t1": 3.0})
        self.assertEqual(av.validate(good), [])
        bad = {"version": 1, "events": [{"t": -1, "kind": "boom", "id": "", "source": ""},
                                        {"t": 2, "kind": "silence", "id": "s", "source": "x", "t1": 1}]}
        probs = " ".join(av.validate(bad))
        for word in ("t must be", "kind 'boom'", "id must", "source must", "t1 must"):
            self.assertIn(word, probs)

    def test_duplicate_ids_refused(self):
        self.assertTrue(av.validate(tl({"t": 1, "kind": "cut", "id": "a"}, {"t": 2, "kind": "cut", "id": "a"})))


class Sources(unittest.TestCase):
    def test_web_events_alias_and_unknown(self):
        t = av.from_web({"dur": 4, "ev": [{"t": 0.5, "type": "in", "id": "t1"}, {"t": 1.0, "kind": "visual-hit"},
                                          {"t": 2.0, "type": "click"}]}, source="web:demo")
        kinds = [e["kind"] for e in t["events"]]
        self.assertEqual(kinds, ["graphic-in", "visual-hit", "sfx"])
        self.assertEqual(t["events"][2]["cue"], "click")
        self.assertEqual(t["duration"], 4.0)
        self.assertEqual(av.validate(t), [])

    def test_kit_cues(self):
        cues = {"events": [{"frame": 15, "t": 0.5, "event": "reveal-start", "layer": "title", "type": "title"},
                           {"frame": 30, "t": 1.0, "event": "land", "layer": "title"},
                           {"frame": 90, "t": 3.0, "event": "exit", "layer": "title"},
                           {"frame": 40, "t": 1.33, "event": "camera-move-start"}]}
        t = av.from_kit_cues(cues, source="kit:cues.json")
        self.assertEqual([e["kind"] for e in t["events"]], ["graphic-in", "visual-hit", "visual-hit", "graphic-out"])
        self.assertEqual(next(e for e in t["events"] if e["t"] == 1.33)["strength"], "weak")

    def test_transition_plan_carries_time(self):
        side = {"kind": "video", "audio": "ambience"}
        joins = [{"id": "j1", "t": 4.0, "intent": "continuity", "tone": "neutral", "pace": "medium", "out": side, "in": side}]
        plan = transition_select.plan(joins)
        t = av.from_joins(plan, source="joins:plan")
        self.assertEqual(t["events"][0]["t"], 4.0)
        self.assertIn(t["events"][0]["kind"], ("cut", "transition"))

    def test_music_beats_and_accents(self):
        m = {"bpm": 120, "beat_period_s": 0.5, "beats": [0.5, 1.0, 1.5, 2.0, 2.5], "bars": [0.5, 2.5], "phrases": [0.5],
             "sections": [{"start": 0.0, "end": 3.0}], "duration_s": 3.0}
        t = av.from_music(m, source="music:x")
        beats = [e for e in t["events"] if e["kind"] == "beat"]
        self.assertEqual(len(beats), 5)
        self.assertEqual([e["t"] for e in beats if e.get("accent")], [0.5, 2.5])
        self.assertEqual(beats[0]["strength"], "strong")
        self.assertEqual(len(av.from_music(m, which="bars")["events"]), 3)   # 2 bars + 1 section

    def test_sound_plan_round_trip(self):
        plan = {"fps": 30, "events": [{"id": "r1", "type": "reveal", "t": 2.0}],
                "cues": [{"id": "c1", "anchor": {"ref": "r1"}, "purpose": "impact", "why": "x", "relation": "sync",
                          "source": {"kind": "synth", "category": "tap"}}]}
        t = av.from_plan(plan, source="plan:p")
        self.assertEqual(sorted(e["kind"] for e in t["events"]), ["sfx", "visual-hit"])
        sfx = next(e for e in t["events"] if e["kind"] == "sfx")
        self.assertAlmostEqual(sfx["t"], 2.0)
        self.assertEqual(sfx["cue"], "tap")

    def test_detect_and_merge_with_provenance(self):
        with tempfile.TemporaryDirectory() as td:
            web = Path(td) / "events.json"
            web.write_text(json.dumps({"dur": 5, "ev": [{"t": 1.0, "kind": "cut", "id": "c"}, {"t": 2.0, "kind": "graphic-in"}]}))
            kit = Path(td) / "cues.json"
            kit.write_text(json.dumps({"events": [{"frame": 60, "t": 2.004, "event": "reveal-start", "layer": "x"}]}))
            dia = Path(td) / "dia.json"
            dia.write_text(json.dumps([[3.0, 4.0]]))
            merged = av.merge([av.load_source(str(web)), av.load_source(str(kit)), av.load_source(f"dialogue:{dia}")])
        self.assertEqual(av.validate(merged), [])
        ts = [e["t"] for e in merged["events"]]
        self.assertEqual(ts, sorted(ts))
        gin = [e for e in merged["events"] if e["kind"] == "graphic-in"]
        self.assertEqual(len(gin), 1, "the kit reveal 4 ms later is the same event")
        self.assertEqual(gin[0]["from"], ["web:events.json", "kit:cues.json"])
        self.assertEqual(merged["duration"], 5)
        self.assertTrue(any(e["kind"] == "dialogue" and e["t1"] == 4.0 for e in merged["events"]))


class MergeRegressions(unittest.TestCase):
    def test_dialogue_regions_are_unioned_not_swallowed(self):
        a = av.timeline([{"t": 5.0, "t1": 5.5, "kind": "dialogue", "id": "d1", "source": "dialogue:a"}])
        b = av.timeline([{"t": 5.005, "t1": 9.0, "kind": "dialogue", "id": "d2", "source": "dialogue:b"},
                         {"t": 8.0, "kind": "visual-hit", "id": "h", "source": "web:p"}])
        m = av.merge([a, b])
        dia = [e for e in m["events"] if e["kind"] == "dialogue"]
        self.assertEqual(len(dia), 1)
        self.assertEqual((dia[0]["t"], dia[0]["t1"]), (5.0, 9.0))
        r = av.to_cues(m, "paper")
        self.assertEqual([x["id"] for x in r["blocked"]], ["h"], "no designed cue lands on the speech at 8 s")

    def test_overlapping_regions_from_one_source_union(self):
        a = av.timeline([{"t": 1.0, "t1": 3.0, "kind": "silence", "id": "s1", "source": "x"},
                         {"t": 2.0, "t1": 4.0, "kind": "silence", "id": "s2", "source": "x"}])
        m = av.merge([a])
        self.assertEqual([(e["t"], e["t1"]) for e in m["events"]], [(1.0, 4.0)])

    def test_different_sfx_and_transitions_are_not_folded(self):
        a = av.timeline([{"t": 2.0, "kind": "sfx", "id": "a", "source": "web:p", "cue": "shutter"},
                         {"t": 4.0, "kind": "transition", "id": "x", "source": "web:p", "transition": "whip"}])
        b = av.timeline([{"t": 2.004, "kind": "sfx", "id": "b", "source": "kit:c", "cue": "soft-impact"},
                         {"t": 4.002, "kind": "transition", "id": "y", "source": "kit:c", "transition": "wipe"},
                         {"t": 2.006, "kind": "sfx", "id": "c", "source": "plan:p", "cue": "shutter"}])
        m = av.merge([a, b])
        sfx = [e for e in m["events"] if e["kind"] == "sfx"]
        self.assertEqual(sorted(e["cue"] for e in sfx), ["shutter", "soft-impact"])
        self.assertEqual(next(e for e in sfx if e["cue"] == "shutter")["from"], ["web:p", "plan:p"])
        self.assertEqual(len([e for e in m["events"] if e["kind"] == "transition"]), 2)


class ToCues(unittest.TestCase):
    def test_hits_beat_uses_the_beat_time(self):
        t = tl({"t": 2.0, "kind": "beat", "id": "b"}, {"t": 2.02, "kind": "visual-hit", "id": "h"})
        r = av.to_cues(t, "paper", fps=30)
        c = r["plan"]["cues"][0]
        self.assertEqual(c["music"], {"relation": "hits-beat", "beat_t": 2.0})
        self.assertEqual(r["check"]["problems"], [])
        c["anchor"] = {"event": "moved", "t": 2.1}            # off the beat: sound_plan now catches it
        import sound_plan
        probs = sound_plan.check(r["plan"])["problems"]
        self.assertTrue(any(p["rule"] == "music" for p in probs))


    def test_motivated_defaults(self):
        t = tl({"t": 0.5, "kind": "graphic-in", "id": "g"}, {"t": 2.0, "kind": "visual-hit", "id": "h"},
               {"t": 3.0, "kind": "visual-hit", "id": "w", "strength": "weak"},
               {"t": 4.0, "kind": "beat", "id": "b1", "accent": True}, {"t": 4.5, "kind": "beat", "id": "b2"},
               {"t": 6.0, "kind": "transition", "id": "x", "transition": "whip"}, duration=8.0)
        r = av.to_cues(t, "paper")
        by = {c["anchor"]["timeline_event"]: c for c in r["plan"]["cues"]}
        self.assertEqual(by["g"]["purpose"], "reveal")
        self.assertEqual(by["h"]["purpose"], "impact")
        self.assertEqual(by["h"]["relation"], "sync")
        self.assertEqual(by["b1"]["purpose"], "music-sync")
        self.assertEqual(by["b1"]["music"]["relation"], "hits-beat")
        self.assertEqual(by["x"]["relation"], "lead")
        self.assertNotIn("w", by)
        self.assertNotIn("b2", by, "plain beats are not cues")
        self.assertEqual(r["check"]["problems"], [])

    def test_silent_palette_gives_no_graphic_sound(self):
        t = tl({"t": 0.5, "kind": "graphic-in", "id": "g"}, {"t": 2.0, "kind": "visual-hit", "id": "h"})
        r = av.to_cues(t, "silent")
        self.assertEqual(r["plan"]["cues"], [])
        self.assertTrue(any("palette silent" in x["reason"] for x in r["left_out"]))

    def test_dialogue_blocks_unless_protected(self):
        t = tl({"t": 1.0, "kind": "dialogue", "id": "d", "t1": 3.0}, {"t": 2.0, "kind": "visual-hit", "id": "h"},
               {"t": 6.0, "kind": "visual-hit", "id": "ok"})
        r = av.to_cues(t, "paper")
        self.assertEqual([b["id"] for b in r["blocked"]], ["h"])
        self.assertEqual([c["anchor"]["timeline_event"] for c in r["plan"]["cues"]], ["ok"])
        t["events"][1]["protect"] = True
        r2 = av.to_cues(t, "paper")
        prot = next(c for c in r2["plan"]["cues"] if c["anchor"]["timeline_event"] == "h")
        self.assertEqual(prot["dialogue"], {"protect": True, "duck_db": 6.0})
        self.assertEqual(r2["blocked"], [])

    def test_spacing_keeps_the_earlier_cue(self):
        t = tl({"t": 1.0, "kind": "visual-hit", "id": "a"}, {"t": 1.5, "kind": "visual-hit", "id": "b"})
        r = av.to_cues(t, "paper")
        self.assertEqual([c["anchor"]["timeline_event"] for c in r["plan"]["cues"]], ["a"])
        self.assertIn("needs 2 s", r["left_out"][0]["reason"])

    def test_no_voice_ever(self):
        t = tl({"t": 1.0, "kind": "sfx", "id": "v", "cue": "crowd-laugh"})
        r = av.to_cues(t, "paper")
        self.assertEqual(r["plan"]["cues"], [])

    def test_export(self):
        t = tl({"t": 1.0, "kind": "graphic-in", "id": "g"}, {"t": 2.0, "kind": "dialogue", "id": "d", "t1": 2.5},
               {"t": 3.0, "kind": "transition", "id": "x", "transition": "whip"})
        ev = av.export(t, "ev")
        back = av.from_web(ev, source="web:back")
        self.assertEqual([e["kind"] for e in back["events"]], ["graphic-in", "dialogue", "transition"])
        se = av.export(t, "sound-events")
        self.assertEqual([e["type"] for e in se], ["title-in", "transition"])
        self.assertEqual(av.export(t, "dialogue"), {"regions": [{"t0": 2.0, "t1": 2.5}]})


def write_bursts(path, times, dur=4.0, sr=48000):
    rnd = random.Random(7)
    n = int(dur * sr)
    buf = [0.0] * n
    for t in times:
        s = int(round(t * sr))
        for i in range(int(0.04 * sr)):
            if s + i < n:
                buf[s + i] += rnd.uniform(-0.6, 0.6) * math.exp(-i / (0.012 * sr))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(b"".join(struct.pack("<h", int(max(-1, min(1, x)) * 32767)) for x in buf))


class Verify(unittest.TestCase):
    def test_matching_from_detected_onsets(self):
        t = tl({"t": 1.0, "kind": "sfx", "id": "a"}, {"t": 2.0, "kind": "sfx", "id": "b"},
               {"t": 3.0, "kind": "sfx", "id": "c"})
        r = av.verify(t, None, tolerance_ms=20, detected=[1.005, 2.05, 3.5])
        rows = {x["id"]: x for x in r["rows"]}
        self.assertTrue(rows["a"]["ok"])
        self.assertAlmostEqual(rows["b"]["error_ms"], 50.0, places=1)
        self.assertFalse(rows["b"]["ok"])
        self.assertIsNone(rows["c"]["actual"])
        self.assertEqual(r["extra_onsets"], [3.5])
        self.assertFalse(r["ok"])

    def test_ambiguous_match_fails(self):
        t = tl({"t": 1.0, "kind": "sfx", "id": "a"}, {"t": 3.0, "kind": "sfx", "id": "b"})
        r = av.verify(t, None, tolerance_ms=20, detected=[0.995, 1.09, 3.0])
        rows = {x["id"]: x for x in r["rows"]}
        self.assertTrue(rows["a"]["ambiguous"])
        self.assertEqual(rows["a"]["candidates"], 2)
        self.assertFalse(rows["a"]["ok"], "a nearby transient could be the cue")
        self.assertTrue(rows["b"]["ok"])
        self.assertEqual(r["ambiguous"], 1)
        self.assertFalse(r["ok"])

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg needed to decode the synthetic stem")
    def test_measures_a_known_offset(self):
        with tempfile.TemporaryDirectory() as td:
            wav = Path(td) / "stem.wav"
            write_bursts(wav, [1.0, 2.437, 3.2])
            planned = tl({"t": 1.0, "kind": "sfx", "id": "on"}, {"t": 2.4, "kind": "sfx", "id": "late"},
                         {"t": 3.2, "kind": "sfx", "id": "on2"}, {"t": 2.0, "kind": "cut", "id": "notaudio"})
            r = av.verify(planned, wav, tolerance_ms=20)
        rows = {x["id"]: x for x in r["rows"]}
        self.assertEqual(set(rows), {"on", "late", "on2"}, "only --kinds (sfx) are planned sounds")
        self.assertLess(abs(rows["on"]["error_ms"]), 3.0)
        self.assertLess(abs(rows["on2"]["error_ms"]), 3.0)
        self.assertAlmostEqual(rows["late"]["error_ms"], 37.0, delta=3.0)
        self.assertFalse(rows["late"]["ok"])
        self.assertEqual(r["within"], 2)

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg needed")
    def test_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as td:
            wav = Path(td) / "stem.wav"
            write_bursts(wav, [1.0], dur=2.0)
            p = Path(td) / "tl.json"
            p.write_text(json.dumps(tl({"t": 1.0, "kind": "sfx", "id": "on"})))
            self.assertEqual(av.main(["verify", "--planned", str(p), "--actual", str(wav)]), 0)
            p.write_text(json.dumps(tl({"t": 1.1, "kind": "sfx", "id": "on"})))
            self.assertEqual(av.main(["verify", "--planned", str(p), "--actual", str(wav), "--json"]), 1)


if __name__ == "__main__":
    unittest.main(verbosity=1)
