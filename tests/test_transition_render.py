#!/usr/bin/env python3
"""Transition rendering tests: source-gated, independently rendered joins and their anchored sound cues.

Synthetic sources only (a cellular-automaton texture panned with crop, testsrc2, SMPTE bars, a still image), small
frames so the suite stays quick. Needs ffmpeg; the rendering tests skip without it."""
import json
import math
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import sound_plan as sp  # noqa: E402
import transition_render as tr  # noqa: E402
import transition_select as ts  # noqa: E402

SCRIPT = ROOT / "scripts" / "transition_render.py"
FPS, W, H = 30, 320, 180
HAVE_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def ff(*args):
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", *args], check=True)


def gray_frames(mov, w=160, h=90):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(mov), "-vf", f"scale={w}:{h}:flags=area,format=gray",
                          "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    n = len(raw) // (w * h)
    return [raw[k * w * h:(k + 1) * w * h] for k in range(n)], w, h


def hf_energy(f, w, h, axis="x"):
    """Mean absolute neighbour difference along the axis: drops as motion blur grows."""
    tot = 0
    if axis == "x":
        for y in range(h):
            row = f[y * w:(y + 1) * w]
            tot += sum(abs(row[x + 1] - row[x]) for x in range(w - 1))
        return tot / (h * (w - 1))
    for y in range(h - 1):
        tot += sum(abs(f[(y + 1) * w + x] - f[y * w + x]) for x in range(w))
    return tot / ((h - 1) * w)


@unittest.skipUnless(HAVE_FFMPEG, "needs ffmpeg")
class Render(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.td = Path(tempfile.mkdtemp(prefix="s87-trtest-"))
        td = cls.td
        tex = td / "tex.png"
        ff("-f", "lavfi", "-i", "cellauto=s=400x100:rule=110:r=1:seed=87,format=gray,scale=1600:400:flags=bicubic", "-frames:v", "1", str(tex))
        for name, x, hue in (("right_a", "t*240", 0), ("right_b", "500+t*240", 90), ("left", "900-t*240", 0)):
            ff("-loop", "1", "-i", str(tex), "-t", "3", "-r", str(FPS), "-vf",
               f"format=rgb24,colorchannelmixer=rr=0.9:gg=0.7:bb=0.5,hue=h={hue},crop=320:180:'{x}':100",
               "-pix_fmt", "yuv420p", str(td / f"{name}.mp4"))
        ff("-f", "lavfi", "-i", f"testsrc2=s={W}x{H}:r={FPS}:d=3", "-pix_fmt", "yuv420p", str(td / "still.mp4"))
        ff("-f", "lavfi", "-i", f"smptehdbars=s={W}x{H}:r={FPS}:d=3", "-pix_fmt", "yuv420p", str(td / "bars.mp4"))
        ff("-f", "lavfi", "-i", "testsrc2=s=480x360:r=1", "-frames:v", "1", str(td / "photo.png"))
        ff("-f", "lavfi", "-i", f"testsrc2=s={W}x{H}:r={FPS}:d=0.3", "-pix_fmt", "yuv420p", str(td / "short.mp4"))
        ff("-f", "lavfi", "-i", f"color=black:s={W}x{H}:r={FPS}:d=4", "-vf", "format=yuv420p,geq=lum='16+N*2':cb=128:cr=128",
           "-pix_fmt", "yuv420p", str(td / "ramp.mp4"))
        cls.joins = cls.make_joins()
        cls.done = {}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.td, ignore_errors=True)

    @classmethod
    def make_joins(cls):
        S = lambda n: str(cls.td / n)  # noqa: E731
        pan = {"kind": "video", "audio": "ambience"}
        return {
            "whip": {"id": "j1", "t": 10.0, "intent": "place-change", "tone": "energetic", "pace": "fast",
                     "transition": "whip", "out": dict(pan, src=S("right_a.mp4"), t_out=1.5),
                     "in": dict(pan, src=S("right_b.mp4"), t_in=1.0)},
            "zoom-through": {"id": "j2", "t": 12.0, "intent": "reveal", "tone": "energetic", "transition": "zoom-through",
                             "out": {"kind": "video", "src": S("still.mp4"), "t_out": 1.5, "luma": 0.5,
                                     "motion": {"dir": "in", "speed": 5, "type": "push"}, "subject": {"x": 0.5, "y": 0.5}},
                             "in": {"kind": "video", "src": S("bars.mp4"), "t_in": 1.0, "luma": 0.55}},
            "directional-wipe": {"id": "j3", "t": 14.0, "intent": "place-change", "tone": "neutral",
                                 "transition": "directional-wipe",
                                 "out": {"kind": "video", "src": S("still.mp4"), "t_out": 1.5, "lon": -9.14, "lat": 38.7},
                                 "in": {"kind": "video", "src": S("bars.mp4"), "t_in": 1.0, "lon": -3.7, "lat": 40.4}},
            "dissolve": {"id": "j4", "t": 16.0, "intent": "time-jump", "tone": "calm", "transition": "dissolve",
                         "out": {"kind": "video", "src": S("still.mp4"), "t_out": 1.5},
                         "in": {"kind": "video", "src": S("bars.mp4"), "t_in": 1.0}},
            "dip": {"id": "j5", "t": 18.0, "intent": "time-jump", "tone": "neutral", "transition": "dip",
                    "out": {"kind": "video", "src": S("still.mp4"), "t_out": 1.5},
                    "in": {"kind": "video", "src": S("bars.mp4"), "t_in": 1.0}},
            "photo-video": {"id": "j6", "t": 20.0, "intent": "memory", "tone": "nostalgic", "transition": "photo-video",
                            "out": {"kind": "photo", "src": S("photo.png"), "place": "P", "subject": {"x": 0.4, "y": 0.5}},
                            "in": {"kind": "video", "src": S("still.mp4"), "t_in": 1.0, "place": "P",
                                   "subject": {"x": 0.5, "y": 0.5}}},
            "freeze-intro": {"id": "j7", "t": 22.0, "intent": "introduce", "tone": "neutral", "transition": "freeze-intro",
                             "out": {"kind": "video", "src": S("bars.mp4"), "t_out": 1.5},
                             "in": {"kind": "video", "src": S("still.mp4"), "t_in": 1.0, "subject": {"x": 0.6, "y": 0.4}}},
        }

    def rendered(self, method):
        if method not in self.done:
            out = self.td / f"out-{method}"
            self.done[method] = (tr.render(self.joins[method], out, FPS, f"{W}x{H}"), out)
        return self.done[method]

    def cli(self, join, out):
        jf = self.td / f"join-{out.name}.json"
        jf.write_text(json.dumps(join))
        return subprocess.run([sys.executable, str(SCRIPT), "render", str(jf), "--out", str(out), "--size", f"{W}x{H}"],
                              capture_output=True, text=True)

    # -- refusal
    def test_refuses_when_conditions_fail(self):
        j = json.loads(json.dumps(self.joins["whip"]))
        j["in"]["src"] = str(self.td / "left.mp4")              # measured pan goes the other way
        out = self.td / "refused-whip"
        r = self.cli(j, out)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("same direction", r.stderr)
        self.assertFalse((out / "transition.mov").exists())

    def test_wipe_without_direction_is_refused(self):
        j = json.loads(json.dumps(self.joins["directional-wipe"]))
        for s in ("out", "in"):
            j[s].pop("lon")
            j[s].pop("lat")
        r = self.cli(j, self.td / "refused-wipe")
        self.assertEqual(r.returncode, 2)
        self.assertIn("direction", r.stderr)

    def test_edits_are_not_rendered(self):
        j = json.loads(json.dumps(self.joins["dissolve"]))
        j["transition"] = "l-cut"
        with self.assertRaises(tr.Refused):
            tr.render(j, self.td / "refused-edit", FPS, f"{W}x{H}")
        j["transition"] = "dissolve"
        j["intent"] = "continuity"                               # no motivation for a dissolve
        with self.assertRaises(tr.Refused) as cm:
            tr.render(j, self.td / "refused-diss", FPS, f"{W}x{H}")
        self.assertTrue(any("motivation" in m for m in cm.exception.missing))

    def test_join_times_outside_the_source_are_refused(self):
        j = json.loads(json.dumps(self.joins["dissolve"]))
        j["out"]["t_out"] = 9.0                                  # the outgoing clip is 3 s long
        with self.assertRaises(tr.Refused) as cm:
            tr.render(j, self.td / "refused-range", FPS, f"{W}x{H}")
        self.assertTrue(any("t_out 9 s inside" in m for m in cm.exception.missing), cm.exception.missing)
        r = self.cli(j, self.td / "refused-range-cli")
        self.assertEqual(r.returncode, 2, r.stderr)
        j = json.loads(json.dumps(self.joins["dissolve"]))
        j["in"]["t_in"] = 3.0                                    # t_in at the very end: nothing to enter
        with self.assertRaises(tr.Refused):
            tr.render(j, self.td / "refused-range2", FPS, f"{W}x{H}")

    def test_mostly_padding_is_refused(self):
        j = json.loads(json.dumps(self.joins["dissolve"]))       # calm: 30 frames, 15 each side of the cut
        j["out"].update(src=str(self.td / "short.mp4"), t_out=0.3)
        with self.assertRaises(tr.Refused) as cm:
            tr.render(j, self.td / "refused-pad", FPS, f"{W}x{H}")
        self.assertTrue(any("at least half" in m for m in cm.exception.missing), cm.exception.missing)

    def test_photo_from_video_is_the_frame_at_its_time(self):
        j = json.loads(json.dumps(self.joins["photo-video"]))
        j["out"].update(src=str(self.td / "ramp.mp4"), t_out=3.0)
        rec, out = tr.render(j, self.td / "photo-from-video", FPS, f"{W}x{H}"), self.td / "photo-from-video"
        got = gray_frames(out / "transition.mov")[0][0]
        src = gray_frames(self.td / "ramp.mp4")[0]
        mean = lambda f: sum(f) / len(f)  # noqa: E731
        want = mean(src[90])
        self.assertLess(abs(mean(got) - want), 6, (mean(got), want, mean(src[61])))

    # -- every method
    def test_each_method_renders_its_frames_with_the_cut_recorded(self):
        for m in tr.METHODS:
            with self.subTest(method=m):
                rec, out = self.rendered(m)
                L = tr.layout(self.joins[m], m, FPS)
                self.assertEqual(rec["frames"], L["frames"])
                self.assertEqual(rec["cut_frame"], L["cut"])
                saved = json.loads((out / "transition.json").read_text())
                self.assertEqual(saved["frames"], L["frames"])
                self.assertEqual(saved["method"], m)
                self.assertTrue(saved["native"])
                self.assertIn("not a native", saved["honesty"])
                self.assertTrue((out / "transition.jpg").stat().st_size > 500)
                pr = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                     "stream=codec_name,profile,width,height,pix_fmt", "-of", "json",
                                     str(out / "transition.mov")], capture_output=True, text=True)
                st = json.loads(pr.stdout)["streams"][0]
                self.assertEqual((st["codec_name"], st["width"], st["height"], st["pix_fmt"]),
                                 ("prores", W, H, "yuv422p10le"))
                self.assertIn("HQ", st.get("profile", ""))
                if m != "freeze-intro":
                    p = saved["placement"]
                    self.assertAlmostEqual(p["timeline_in_s"], self.joins[m]["t"] - L["cut"] / FPS, places=3)

    def test_whip_blur_peaks_at_the_cut(self):
        rec, out = self.rendered("whip")
        frames, w, h = gray_frames(out / "transition.mov")
        e = [hf_energy(f, w, h, "x") for f in frames]
        c, F = rec["cut_frame"], rec["frames"]
        self.assertEqual(rec["timing"]["peak_frames"], [c - 1, c])
        peak = max(e[c - 1], e[c])
        self.assertLess(peak, 0.5 * min(e[0], e[-1]), e)            # sharp at the ends, smeared at the cut
        self.assertGreater(e[0], e[2])                               # growing toward the cut ...
        self.assertGreater(e[2], e[c - 1])
        self.assertGreater(e[F - 1], e[F - 3])                       # ... and recovering after it
        self.assertGreater(e[F - 3], e[c])
        # blur is directional: along the pan, vertical detail survives better than horizontal
        self.assertLess(e[c] / hf_energy(frames[c], w, h, "y"), e[0] / hf_energy(frames[0], w, h, "y"))
        measured = rec["conditions"]["measured"]
        self.assertEqual({m["side"] for m in measured}, {"out", "in"})   # absent motion was measured, not assumed

    def test_dip_reaches_black(self):
        rec, out = self.rendered("dip")
        frames, w, h = gray_frames(out / "transition.mov")
        mean = [sum(f) / len(f) for f in frames]
        c = rec["cut_frame"]
        self.assertLess(mean[c], 20, mean)                           # limited-range black is 16
        self.assertGreater(mean[0], 60)
        self.assertGreater(mean[-1], 60)
        t = rec["timing"]
        held = mean[t["fade_out"]:t["fade_out"] + t["hold"]]
        self.assertTrue(all(v < 20 for v in held), held)

    def test_wipe_direction_comes_from_the_join(self):
        rec, out = self.rendered("directional-wipe")
        self.assertEqual(rec["timing"]["direction"], "left-to-right")      # Lisbon -> Madrid is eastward
        self.assertIn("east", rec["timing"]["direction_from"])
        j = json.loads(json.dumps(self.joins["directional-wipe"]))
        j["out"]["lon"], j["in"]["lon"] = j["in"]["lon"], j["out"]["lon"]
        self.assertEqual(tr.wipe_direction(j)[0], "x-")
        # mid-wipe the left side already shows the incoming bars, the right side still the outgoing frame
        frames, w, h = gray_frames(out / "transition.mov")
        A, B = gray_frames(self.td / "still.mp4")[0][45], gray_frames(self.td / "bars.mp4")[0][30]
        mid = frames[rec["cut_frame"]]
        diff = lambda f, g, x0, x1: sum(abs(f[y * w + x] - g[y * w + x]) for y in range(h) for x in range(x0, x1))  # noqa
        self.assertLess(diff(mid, B, 0, w // 4), diff(mid, A, 0, w // 4))
        self.assertLess(diff(mid, A, 3 * w // 4, w), diff(mid, B, 3 * w // 4, w))

    # -- sound
    def test_generated_cues_pass_sound_plan_check(self):
        for m in tr.METHODS:
            with self.subTest(method=m):
                rec, out = self.rendered(m)
                plan = json.loads((out / "transition.cues.json").read_text())
                res = sp.check(plan, duration=30)
                self.assertEqual((res["problems"], res["dropped"]), ([], []), res["problems"])
                if m == "dissolve":
                    self.assertEqual(plan["cues"], [])
                    self.assertTrue(any("l-cut" in n for n in plan["notes"]))
                if m == "dip":
                    self.assertEqual([c["purpose"] for c in plan["cues"]], ["silence"])

    def test_whoosh_leads_the_cut_and_peaks_on_it(self):
        rec, out = self.rendered("whip")
        plan_file = out / "transition.cues.json"
        res = sp.check(json.loads(plan_file.read_text()), duration=30)
        whoosh = [c for c in res["placed"] if c["source"]["kind"] == "synth"]
        self.assertEqual(len(whoosh), 1)
        cut_t = self.joins["whip"]["t"]
        lead_frames = round((cut_t - whoosh[0]["_onset"]) * FPS, 2)
        self.assertGreaterEqual(lead_frames, 4 - 1e-6)
        self.assertLessEqual(lead_frames, 8 + 1e-6)
        stem = self.td / "whip-stem.wav"
        rep, _ = sp.render(str(plan_file), 12.0, stem)
        self.assertEqual(len(rep["stem_events"]), 1)
        with wave.open(str(stem)) as wf:
            sr, n, ch, sw = wf.getframerate(), wf.getnframes(), wf.getnchannels(), wf.getsampwidth()
            raw = wf.readframes(n)
        if sw == 3:
            data = [int.from_bytes(raw[k:k + 3], "little", signed=True) for k in range(0, len(raw), 3)]
        else:
            data = struct.unpack(f"<{n * ch}{'h' if sw == 2 else 'i'}", raw)
        hop = sr // 100
        rms = [math.sqrt(sum(v * v for v in data[k * ch:(k + hop) * ch:ch]) / hop) for k in range(0, n - hop, hop)]
        t_peak = rms.index(max(rms)) * hop / sr
        self.assertLess(abs(t_peak - cut_t), 2.5 / FPS, t_peak)      # the whoosh peaks on the cut

    def test_plan_collects_cues_for_a_film(self):
        pan = {"kind": "video", "audio": "ambience", "motion": {"dir": "right", "speed": 20, "type": "pan"}, "luma": 0.5}
        film = {"fps": 30, "joins": [
            {"id": "a", "t": 5, "intent": "place-change", "tone": "energetic", "pace": "fast", "out": pan, "in": pan},
            {"id": "b", "t": 20, "intent": "time-jump", "tone": "neutral", "out": {"kind": "video"}, "in": {"kind": "video"}},
            {"id": "c", "t": 40, "intent": "emotion", "tone": "calm", "out": {"kind": "video", "audio": "dialogue"},
             "in": {"kind": "video"}}]}
        f, cues = self.td / "film.json", self.td / "film.cues.json"
        f.write_text(json.dumps(film))
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "transition_select.py"), "plan", str(f),
                            "--cues", str(cues)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        plan = json.loads(cues.read_text())
        self.assertEqual([c["id"] for c in plan["cues"]], ["a-whoosh"])
        self.assertTrue(any(n.startswith("b:") for n in plan["notes"]))
        self.assertTrue(any(n.startswith("c: l-cut") for n in plan["notes"]))
        chk = subprocess.run([sys.executable, str(ROOT / "scripts" / "sound_plan.py"), "check", str(cues),
                              "--duration", "60"], capture_output=True, text=True)
        self.assertEqual(chk.returncode, 0, chk.stdout + chk.stderr)


class CuePaths(unittest.TestCase):
    PAN = {"kind": "video", "audio": "ambience", "motion": {"dir": "right", "speed": 20, "type": "pan"}, "luma": 0.5}

    def test_cues_refuse_what_render_would_refuse(self):
        wipe = {"id": "w", "t": 30, "intent": "place-change", "tone": "neutral", "transition": "directional-wipe",
                "out": {"kind": "video"}, "in": {"kind": "video"}}      # no direction to express
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "j.json"
            f.write_text(json.dumps(wipe))
            r = subprocess.run([sys.executable, str(SCRIPT), "cues", str(f)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn("direction", r.stderr)
        plan = tr.film_cues([wipe], [{"id": "w", "choice": "directional-wipe"}])
        self.assertEqual(plan["cues"], [])
        self.assertTrue(any("would be refused" in n for n in plan["notes"]), plan["notes"])

    def test_freeze_shifts_later_cues(self):
        freeze = {"id": "f", "t": 10, "intent": "introduce", "tone": "neutral",
                  "out": {"kind": "video"}, "in": {"kind": "video", "subject": {"x": 0.5, "y": 0.5}}}
        whip = {"id": "w", "t": 20, "intent": "place-change", "tone": "energetic", "pace": "fast",
                "out": self.PAN, "in": self.PAN}
        plan = tr.film_cues([freeze, whip], [{"choice": "freeze-intro"}, {"choice": "whip"}], 30.0)
        ev = {e["id"]: e["t"] for e in plan["events"]}
        added = tr.layout(freeze, "freeze-intro", 30)["frames"] / 30
        self.assertAlmostEqual(ev["f-cut"], 10.0)
        self.assertAlmostEqual(ev["w-cut"], 20.0 + added, places=3)

    def test_whoosh_peak_lands_on_the_cut_at_any_fps(self):
        join = {"id": "w", "t": 5.0, "intent": "place-change", "tone": "energetic", "pace": "fast",
                "out": self.PAN, "in": self.PAN}
        with tempfile.TemporaryDirectory() as td:
            for fps in (24, 30, 60):
                with self.subTest(fps=fps):
                    plan = tr.cue_plan(join, "whip", float(fps))
                    res = sp.check(plan, duration=8)
                    self.assertEqual(res["problems"], [])
                    lead_s = 5.0 - res["placed"][0]["_onset"]
                    self.assertTrue(4 / 30 - 1e-6 <= lead_s <= 8 / 30 + 1e-6, lead_s)
                    pf = Path(td) / f"p{fps}.json"
                    pf.write_text(json.dumps(plan))
                    stem = Path(td) / f"s{fps}.wav"
                    sp.render(str(pf), 8.0, stem)
                    self.assertLess(abs(stem_peak(stem) - 5.0), 0.035, fps)


def stem_peak(path):
    with wave.open(str(path)) as wf:
        sr, n, ch, sw = wf.getframerate(), wf.getnframes(), wf.getnchannels(), wf.getsampwidth()
        raw = wf.readframes(n)
    if sw == 3:
        data = [int.from_bytes(raw[k:k + 3], "little", signed=True) for k in range(0, len(raw), 3)]
    else:
        data = struct.unpack(f"<{n * ch}{'h' if sw == 2 else 'i'}", raw)
    hop = sr // 200
    rms = [sum(v * v for v in data[k * ch:(k + hop) * ch:ch]) for k in range(0, n - hop, hop)]
    return (rms.index(max(rms)) + 0.5) * hop / sr


class Layout(unittest.TestCase):
    def test_lengths_are_motivated(self):
        j = {"intent": "time-jump", "out": {"kind": "video"}, "in": {"kind": "video"}}
        calm = tr.layout(dict(j, tone="calm"), "dissolve", 30)["frames"]
        fast = tr.layout(dict(j, tone="energetic", pace="fast"), "dissolve", 30)["frames"]
        self.assertGreater(calm, fast)
        self.assertTrue(12 <= fast <= calm <= 30)
        self.assertTrue(8 <= tr.layout(j, "whip", 30)["frames"] <= 14)
        self.assertTrue(10 <= tr.layout(j, "zoom-through", 30)["frames"] <= 16)
        self.assertEqual(tr.layout(j, "whip", 24)["frames"], 10)        # frame counts scale with fps

    def test_every_rendered_method_is_in_the_vocabulary(self):
        for m in tr.METHODS:
            self.assertIn(m, ts.T)


if __name__ == "__main__":
    unittest.main()
