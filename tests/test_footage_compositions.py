#!/usr/bin/env python3
"""Moving footage inside photographic compositions, and kinetic words timed to speech (Creative Lab).

Footage: a synthetic clip (ffmpeg) whose every frame carries its own frame number as a colour code, plus a magenta
block in a known focus box, plays inside editorial and polaroid-row slots. Sampled graphic frames must show exactly
the clip frame `in * fps + (graphic frame - slot start)`; the focus block stays whole; the graphic is transparent
outside its slots; a slot asked for sound emits a native_build audio item with role location.
Kinetic words: every word appears on its spoken onset (within a frame), phrases never show more than max_on_screen
words, the lifecycle audit is clean, and vertical and horizontal compositions differ.
Render checks need macOS with swiftc and ffmpeg and skip elsewhere.

    python3 tests/test_footage_compositions.py
"""
import json
import math
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import motion_kit as mk  # noqa: E402
import motion_lifecycle as life  # noqa: E402

HAS_FFMPEG = bool(shutil.which("ffmpeg"))
CAN_RENDER = platform.system() == "Darwin" and bool(shutil.which("swiftc")) and HAS_FFMPEG
FPS = 30
FOCUS = [0.78, 0.15, 0.14, 0.30]                       # the clip's magenta block
TD = {}


def setUpModule():
    TD["dir"] = Path(tempfile.mkdtemp(prefix="fe-clipcomp-"))
    os.environ.setdefault("FILM_EDITOR_HOME", str(TD["dir"] / "home"))
    if not HAS_FFMPEG:
        return
    code = "geq=r='mod(N\\,8)*32+16':g='mod(floor(N/8)\\,8)*32+16':b='mod(floor(N/64)\\,8)*32+16'"
    graph = (f"[0:v]split[a][t];[a]{code}[code];[t]scale=240:135[ins];[code][ins]overlay=x=W*0.06:y=H*0.62[c2];"
             f"[c2]drawbox=x=iw*{FOCUS[0]}:y=ih*{FOCUS[1]}:w=iw*{FOCUS[2]}:h=ih*{FOCUS[3]}:c=0xff00ff:t=fill[v]")
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s=960x540:r={FPS}:d=14",
                    "-f", "lavfi", "-i", "sine=f=330:d=14", "-filter_complex", graph, "-map", "[v]", "-map", "1:a",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-g", "48", "-c:a", "aac", str(TD["dir"] / "clip.mp4")],
                   check=True, capture_output=True)


def tearDownModule():
    shutil.rmtree(TD["dir"], ignore_errors=True)


def clip():
    return str(TD["dir"] / "clip.mp4")


def decode(rgb):
    """The clip frame number a pixel's colour code carries (steps of 32 survive compression and scaling)."""
    r, g, b = (int(round((v - 16) / 32)) for v in rgb[:3])
    return r + 8 * g + 64 * b


def style():
    return mk.make_style("travel-journal", 1)


def build(component, content, size=(960, 540)):
    out = tempfile.mkdtemp(dir=TD["dir"])
    k = mk.build(component, style(), content, size, FPS, out)
    return k, k.spec()


def editorial():
    return {"layout": "editorial", "bg": "transparent", "caption": "Lisbon, spring 1998",
            "images": [{"video": clip(), "in": 2.0, "focus": FOCUS}, {"video": clip(), "in": 4.0, "focus": FOCUS},
                       {"video": clip(), "in": 0.5}]}


def polaroids():
    return {"layout": "polaroid-row", "bg": "transparent",
            "images": [{"video": clip(), "in": 1.0, "focus": FOCUS, "caption": "the kitchen", "audio": True},
                       {"video": clip(), "in": 3.0, "focus": FOCUS, "caption": "the dog"},
                       {"video": clip(), "in": 5.0, "caption": "Sunday"}]}


def photos(spec):
    return [L for L in spec["layers"] if L["type"] == "photo"]


def entrance_frame(L):
    """The card's first frame: the last zero-opacity key before it starts to show."""
    ks = L["animate"]["opacity"]
    f = ks[0]["f"]
    for a in ks:
        if a["v"] > 0:
            break
        f = a["f"]
    return f


def window_center(L, spec, frame, W, H):
    """Pixel centre of a photo layer's picture window at a frame of its hold (rotation about the card, camera zoom)."""
    unit = min(W, H) / 1080.0
    x, y, w, h = L["rect"]
    cx, cy = (x + w / 2) * W, (y + h / 2) * H
    bw, bb = L.get("border", 0) * unit, L.get("borderBottom", 0) * unit
    wy = y * H + bw + (h * H - bw - bb) / 2
    dx, dy = 0.0, wy - cy
    a = math.radians(L.get("rotation", 0))
    px, py = cx + dx * math.cos(a) - dy * math.sin(a), cy + dx * math.sin(a) + dy * math.cos(a)
    z = life._value_at(((spec.get("camera") or {}).get("animate") or {}).get("zoom"), frame, 1.0)
    return W / 2 + (px - W / 2) * z, H / 2 + (py - H / 2) * z


class Pixels:
    def __init__(self, raw, W, H):
        self.raw, self.W, self.H = raw, W, H

    def at(self, x, y, r=2):
        acc = [0, 0, 0, 0]
        n = 0
        for yy in range(int(y) - r, int(y) + r + 1):
            for xx in range(int(x) - r, int(x) + r + 1):
                i = (yy * self.W + xx) * 4
                for c in range(4):
                    acc[c] += self.raw[i + c]
                n += 1
        return [v / n for v in acc]

    def magenta_box(self, region):
        """Bounding box and count of magenta pixels inside region (x0, y0, x1, y1), searched with a margin around it."""
        xs, ys = [], []
        m = 6
        for y in range(max(0, int(region[1]) - m), min(self.H, int(region[3]) + m)):
            for x in range(max(0, int(region[0]) - m), min(self.W, int(region[2]) + m)):
                i = (y * self.W + x) * 4
                r, g, b, a = self.raw[i:i + 4]
                if a > 200 and r > 200 and g < 90 and b > 200:
                    xs.append(x)
                    ys.append(y)
        return (min(xs), min(ys), max(xs), max(ys), len(xs)) if xs else None


def rgba(path, W, H, frame=None):
    args = ["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(path)]
    if frame is not None:
        args += ["-vf", f"select=eq(n\\,{frame})", "-frames:v", "1"]
    raw = subprocess.run(args + ["-f", "rawvideo", "-pix_fmt", "rgba", "-"], capture_output=True).stdout
    assert len(raw) == W * H * 4, (len(raw), W, H)
    return Pixels(raw, W, H)


# ---------------------------------------------------------------- footage: specs
@unittest.skipUnless(HAS_FFMPEG, "needs ffmpeg")
class FootageSpec(unittest.TestCase):
    def test_slots_carry_their_clip_and_provenance(self):
        k, s = build("photo_stack", editorial())
        ph = photos(s)
        self.assertEqual(len(ph), 3)
        rows = mk.footage_manifest(k)[0]
        self.assertEqual([r["in"] for r in rows], [2.0, 4.0, 0.5])
        for L, row in zip(ph, rows):
            self.assertEqual(L["frameStart"], entrance_frame(L), "the clip starts as its card arrives")
            self.assertTrue((k.out / (L["frames"] % 1)).is_file() and (k.out / (L["frames"] % L["frameCount"])).is_file())
            self.assertEqual(row["source"], str(Path(clip()).resolve()))
            self.assertAlmostEqual(row["out"], row["in"] + L["frameCount"] / FPS, places=3)
            self.assertEqual(row["layers"], [L["id"]])
            self.assertFalse(row["held_last_frame"])
            self.assertGreaterEqual(L["frameStart"] + L["frameCount"], s["frames"], "frames cover the slot to the end")
        self.assertEqual(life.audit(s), [])

    def test_focus_box_drives_the_crop_and_photo_card_takes_video(self):
        k, s = build("photo_stack", editorial())
        hero = photos(s)[0]
        self.assertGreater(hero["focus"][0], 0.5, "the cover crop is anchored toward the focus box on the right")
        k2, s2 = build("photo_card", {"video": clip(), "in": 3.0, "focus": FOCUS, "bg": "transparent"})
        L = photos(s2)[0]
        self.assertIn("frames", L)
        self.assertEqual(L["frameStart"], 0)

    def test_audio_is_muted_unless_asked(self):
        k, s = build("photo_stack", polaroids())
        rows, audio = mk.footage_manifest(k, seq_in=10.0)
        self.assertEqual(len(audio), 1)
        a = audio[0]
        self.assertEqual(a["role"], "location")
        self.assertEqual(a["sourceIn"], 1.0)
        self.assertAlmostEqual(a["t0"], 10.0 + rows[0]["graphic_t0"], places=3)
        self.assertAlmostEqual(a["sourceOut"] - a["sourceIn"], a["t1"] - a["t0"], places=3)
        self.assertTrue(rows[1]["audio"].startswith("muted"))

    def test_same_clip_and_in_point_in_two_slots_play_from_their_own_entrances(self):
        k, s = build("photo_stack", dict(polaroids(), images=[{"video": clip(), "in": 2.0}, {"video": clip(), "in": 2.0}]))
        a, b = photos(s)
        self.assertNotEqual(a["frameStart"], b["frameStart"])
        self.assertEqual([a["frameStart"], b["frameStart"]], [entrance_frame(a), entrance_frame(b)])
        self.assertNotEqual(a["frames"], b["frames"], "each slot has its own frames")
        for L in (a, b):                                 # each slot's first frame is the clip's frame at `in`
            raw = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(k.out / (L["frames"] % 1)), "-vf", "scale=8:8",
                                  "-f", "rawvideo", "-pix_fmt", "rgba", "-"], capture_output=True).stdout
            self.assertEqual(decode(list(raw[4 * 27:4 * 27 + 4])), 2 * FPS)
        self.assertEqual(len(mk.footage_manifest(k)[0]), 2)

    def test_refusals_and_short_clip_hold(self):
        with self.assertRaises(mk.KitError):
            build("photo_stack", dict(editorial(), images=[{"video": clip(), "in": 30.0}, {"video": clip()}]))
        with self.assertRaises(mk.KitError):
            build("photo_stack", dict(editorial(), images=[{"video": str(TD["dir"] / "none.mov")}, {"video": clip()}]))
        k, s = build("photo_stack", dict(editorial(), images=[{"video": clip(), "in": 12.0}, {"video": clip(), "in": 1.0}]))
        rows = mk.footage_manifest(k)[0]
        self.assertTrue(rows[0]["held_last_frame"])
        self.assertTrue(any("last frame holds" in w for w in k.warnings))


# ---------------------------------------------------------------- footage: rendered frames
@unittest.skipUnless(CAN_RENDER, "rendering needs macOS with swiftc and ffmpeg")
class FootageRender(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bin = TD["dir"] / "mr"
        r = subprocess.run(["swiftc", "-O", str(ROOT / "scripts" / "motion_render.swift"), "-o", str(cls.bin)], capture_output=True, text=True)
        if r.returncode:
            raise unittest.SkipTest("renderer did not compile: " + r.stderr[-300:])
        os.environ["FE_MOTION_BIN"] = str(cls.bin)

    def still(self, k, s, frame, W, H):
        sp = k.out / "spec.json"
        sp.write_text(json.dumps(s))
        out = k.out / f"st{frame}"
        r = subprocess.run([str(self.bin), str(sp), "--png", str(out), "--still", str(frame), "--size", f"{W}x{H}"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return rgba(out / f"still_{frame:04d}.png", W, H)

    def test_editorial_frames_are_exact_focus_whole_alpha_outside(self):
        W, H = 960, 540
        k, s = build("photo_stack", editorial(), (W, H))
        hero, sup = photos(s)[:2]
        checked = 0
        for L, src_in in ((hero, 2.0), (sup, 4.0)):
            for g in (L["frameStart"] + 40, L["frameStart"] + 77, s["frames"] - 60):
                px = self.still(k, s, g, W, H)
                cx, cy = window_center(L, s, g, W, H)
                got = decode(px.at(cx, cy))
                self.assertEqual(got, round(src_in * FPS) + g - L["frameStart"], f"{L['id']} at graphic frame {g}")
                checked += 1
        self.assertEqual(checked, 6)
        px = self.still(k, s, hero["frameStart"] + 60, W, H)
        rx, ry, rw, rh = hero["rect"]
        box = px.magenta_box(((rx + rw * 0.45) * W, ry * H, (rx + rw) * W, (ry + rh) * H))   # right of the clip's test-card inset
        self.assertIsNotNone(box, "the focus block is on screen")
        x0, y0, x1, y1, n = box
        self.assertTrue(rx * W + 1 < x0 and x1 < (rx + rw) * W - 1 and ry * H + 1 < y0 and y1 < (ry + rh) * H - 1, "block inside the window")
        want = (FOCUS[2] * 16) / (FOCUS[3] * 9)
        self.assertAlmostEqual(((x1 - x0 + 1) / (y1 - y0 + 1)) / want, 1.0, delta=0.08, msg="the block is whole, not cut")
        self.assertGreater(n / ((x1 - x0 + 1) * (y1 - y0 + 1)), 0.9)
        self.assertEqual(px.at(W * 0.97, H * 0.04)[3], 0, "transparent outside the slots")
        self.assertEqual(px.at((rx + rw) * W + 12, (ry + rh * 0.9) * H, r=1)[3], 0, "transparent between slots")
        self.assertGreater(px.at(*window_center(hero, s, hero["frameStart"] + 60, W, H))[3], 250)

    def test_decoded_frames_are_gated_and_claimed_before_they_are_written(self):
        cpath = TD["dir"] / "ed.json"
        cpath.write_text(json.dumps(editorial()))
        spath = TD["dir"] / "style-g.json"
        spath.write_text(json.dumps(style()))
        out = TD["dir"] / "gated_v01"
        seen = {"gates": [], "claims": []}
        real_gate, real_claim = mk.storage.gate, mk.resource_ledger.claim

        def gate(target, job, need_gb=0.0, **kw):
            seen["gates"].append(need_gb)
            return real_gate(target, job, need_gb=need_gb, **kw)

        def claim(agent, prod, nbytes, vol="/"):
            seen["claims"].append((prod, nbytes, len(list((out / "assets").rglob("[0-9]*.jpg"))) if (out / "assets").exists() else 0))
            return real_claim(agent, prod, nbytes, vol)
        mk.storage.gate, mk.resource_ledger.claim = gate, claim
        try:
            mk.render_component("photo_stack", spath, cpath, out, size=(480, 270), fps=FPS, spec_only=True, do_preview=False, log=lambda *a: None)
        finally:
            mk.storage.gate, mk.resource_ledger.claim = real_gate, real_claim
        man = json.loads((out / "manifest.json").read_text())
        actual = sum(f.stat().st_size for f in (out / "assets").rglob("[0-9]*.jpg"))
        fc = [c for c in seen["claims"] if c[0].endswith(":footage")]
        self.assertEqual(len(fc), 1)
        self.assertEqual(fc[0][2], 0, "no frame was decoded before the claim")
        self.assertGreaterEqual(fc[0][1], actual, "the claim covers the decoded frames")
        self.assertGreaterEqual(seen["gates"][0] * 1e9, actual, "the first gate covers the decoded frames")
        self.assertGreater(man["footage_bytes"], 0)
        self.assertGreaterEqual(man["footage_bytes"], actual)
        self.assertTrue(all(r["frames_bytes"] for r in man["footage"]))

    def test_polaroid_movie_is_prores_alpha_and_frame_accurate(self):
        W, H = 640, 360
        cpath = TD["dir"] / "pr.json"
        cpath.write_text(json.dumps(polaroids()))
        spath = TD["dir"] / "style.json"
        spath.write_text(json.dumps(style()))
        out = TD["dir"] / "polaroid_v01"
        mk.render_component("photo_stack", spath, cpath, out, size=(W, H), fps=FPS, seq_in=5.0, do_preview=False, log=lambda *a: None)
        mov = out / "polaroid_v01.mov"
        pr = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name,pix_fmt",
                             "-of", "csv=p=0", str(mov)], capture_output=True, text=True).stdout.strip()
        self.assertIn("prores", pr)
        self.assertIn("yuva444", pr)
        s = json.loads((out / "spec.json").read_text())
        man = json.loads((out / "manifest.json").read_text())
        self.assertEqual(len(man["footage"]), 3)
        self.assertEqual(man["lifecycle"]["audit"], [])
        for L, row in zip(photos(s), man["footage"]):
            self.assertEqual(row["layers"][0], L["id"])
            for g in (L["frameStart"] + 100, s["frames"] - 75):
                px = rgba(mov, W, H, g)
                got = decode(px.at(*window_center(L, s, g, W, H), r=1))
                self.assertEqual(got, round(row["in"] * FPS) + g - L["frameStart"], f"{L['id']} at movie frame {g}")
        last = rgba(mov, W, H, s["frames"] - 1)
        self.assertEqual(max(last.raw[3::4]), 0, "every card has left on the last frame")
        pkg = json.loads((out / "package.json").read_text())
        loc = [a for a in pkg.get("audio", []) if a["role"] == "location"]
        self.assertEqual(len(loc), 1)
        self.assertEqual(loc[0]["src"], str(Path(clip()).resolve()))
        self.assertAlmostEqual(loc[0]["t0"], 5.0 + man["footage"][0]["graphic_t0"], places=3)


# ---------------------------------------------------------------- kinetic words
def spoken(text, t=0.4, pause=1.8):
    words = []
    for w in text.split():
        d = 0.2 + 0.03 * len(w)
        words.append({"w": w, "t0": round(t, 3), "t1": round(t + d, 3)})
        t += d + 0.08
        if w.endswith((".", ",", "?")):
            t += pause
    return words


CALM = "We never thought. The road went on, all summer. And then the sea."


def kinetic(text=CALM, size=(1920, 1080), **extra):
    ct = dict({"words": spoken(text), "emphasis": ["never", "sea"], "max_on_screen": 4}, **extra)
    k, s = build("kinetic_words", ct, size)
    return k, s, [L for L in s["layers"] if L["type"] == "text"]


def value(keys, f):
    """Linear interpolation of a keyed property (the renderer's eases keep the sign between keys)."""
    if not keys:
        return 1.0
    if f <= keys[0]["f"]:
        return keys[0]["v"]
    for a, b in zip(keys, keys[1:]):
        if a["f"] <= f < b["f"]:
            return a["v"] + (b["v"] - a["v"]) * (f - a["f"]) / (b["f"] - a["f"])
    return keys[-1]["v"]


def visible(L, f):
    a = L.get("animate") or {}
    return value(a.get("opacity"), f) > 0 and value(a.get("fade"), f) > 0


class KineticWords(unittest.TestCase):
    def test_words_appear_on_their_onset(self):
        for size in ((1920, 1080), (1080, 1920)):
            with self.subTest(size=size):
                k, s, words = kinetic(size=size)
                spec_words = spoken(CALM)
                self.assertEqual(len(words), len(spec_words))
                for L, w in zip(words, spec_words):
                    first = next(f for f in range(-2, s["frames"]) if visible(L, f))
                    self.assertLessEqual(abs(first - w["t0"] * FPS), 1, f"{w['w']} appears at {first}, spoken at {w['t0'] * FPS:.1f}")

    def test_never_more_than_max_on_screen_and_audit_clean(self):
        for size in ((1920, 1080), (1080, 1920)):
            for cap in (2, 4):
                with self.subTest(size=size, cap=cap):
                    k, s, words = kinetic(size=size, max_on_screen=cap)
                    most = max(sum(visible(L, f) for L in words) for f in range(s["frames"]))
                    self.assertLessEqual(most, cap)
                    self.assertEqual(k.meta["kinetic"]["max_visible"], most)
                    if cap == 4:                       # phrases end on the speaker's pauses: every phrase is readable
                        self.assertEqual(life.audit(s), [], life.audit(s))
                    else:                              # two words at a time through continuous speech: reported, not hidden
                        short = [x for x in life.audit(s) if x["kind"] == "short-hold"]
                        self.assertEqual(len(short), len(k.meta["kinetic"]["short_holds"]))
                        self.assertEqual([x for x in life.audit(s) if x["kind"] != "short-hold"], [])
                    self.assertFalse(any(visible(L, s["frames"] - 1) for L in words), "all gone on the last frame")

    def test_phrases_leave_by_the_lifecycle_and_emphasis_stands_out(self):
        k, s, words = kinetic()
        lc = [x for x in k.meta["lifecycle"] if x.get("kind") == "kinetic"][0]
        self.assertEqual([p["phrase"] for p in lc["phrases"]], ["We never thought", "The road went on", "all summer", "And then the sea"])
        self.assertTrue(all(p["exit"] in life.EXITS for p in lc["phrases"]))
        by = {L["lines"][0]: L for L in words}
        self.assertGreater(by["never"]["size"], by["We"]["size"] * 1.2)
        self.assertNotEqual(by["never"]["color"], by["We"]["color"])
        self.assertNotEqual(by["never"]["font"], by["We"]["font"])
        self.assertIn("scale", by["never"]["animate"])
        self.assertEqual(by["thought"]["lines"], ["thought"], "trailing punctuation is not set")

    def test_orientations_differ(self):
        _, _, h = kinetic(size=(1920, 1080))
        kv, _, v = kinetic(size=(1080, 1920))
        self.assertGreater(min(L["position"][1] for L in h), 0.6, "horizontal sits low")
        self.assertLess(max(L["position"][1] for L in v), 0.55, "vertical sits mid-frame, clear of platform UI")
        self.assertEqual(kv.meta["kinetic"]["layout"]["max_lines"], 3)
        self.assertGreater(v[0]["size"], h[0]["size"])

    def test_fast_speech_reports_short_holds(self):
        fast = {"words": [{"w": w, "t0": round(0.2 + i * 0.22, 2), "t1": round(0.4 + i * 0.22, 2)}
                          for i, w in enumerate("one two three four five six seven eight nine ten".split())], "max_on_screen": 4}
        k, s = build("kinetic_words", fast)
        self.assertTrue(k.meta["kinetic"]["short_holds"])
        self.assertTrue(any("readable for" in w for w in k.warnings))
        self.assertTrue(any(x["kind"] == "short-hold" for x in life.audit(s)), "the audit reports it too")
        words = [L for L in s["layers"] if L["type"] == "text"]
        self.assertLessEqual(max(sum(visible(L, f) for L in words) for f in range(s["frames"])), 4)

    def test_transcript_word_timing_from_whisper_json(self):
        raw = {"result": {"language": "en"}, "transcription": [
            {"offsets": {"from": 11000, "to": 14000}, "text": " We never thought it.", "tokens": [
                {"text": "[_BEG_]", "offsets": {"from": 11000, "to": 11000}},
                {"text": " We", "offsets": {"from": 12100, "to": 12300}, "p": 0.9},
                {"text": " nev", "offsets": {"from": 12400, "to": 12550}, "p": 0.9},
                {"text": "er", "offsets": {"from": 12550, "to": 12700}, "p": 0.9},
                {"text": " thought", "offsets": {"from": 12800, "to": 13200}, "p": 0.9},
                {"text": " it", "offsets": {"from": 13300, "to": 13450}, "p": 0.9},
                {"text": ".", "offsets": {"from": 13450, "to": 13500}, "p": 0.9}]},
            {"offsets": {"from": 19000, "to": 20000}, "text": " Later.", "tokens": [
                {"text": " Later", "offsets": {"from": 19000, "to": 19500}, "p": 0.9}]}]}
        tp = TD["dir"] / "t.json"
        tp.write_text(json.dumps(raw))
        k, s = build("kinetic_words", {"transcript": str(tp), "from": 12.0, "to": 18.5, "emphasis": ["never"]})
        on = k.meta["kinetic"]["onsets"]
        self.assertEqual([o["w"] for o in on], ["We", "never", "thought", "it"])
        self.assertEqual([o["frame"] for o in on], [3, 12, 24, 39])
        self.assertIn("approximate", k.meta["kinetic"]["timing"])
        split = {"transcription": [{"offsets": {"from": 0, "to": 2000}, "text": " un café noir", "tokens": [
            {"text": " un", "offsets": {"from": 100, "to": 300}}, {"text": " caf\udcc3", "offsets": {"from": 400, "to": 600}},
            {"text": "\udca9", "offsets": {"from": 600, "to": 700}}, {"text": " noir", "offsets": {"from": 800, "to": 1100}}]}]}
        raw = json.dumps(split).encode().replace(b"\\udcc3", b"\xc3").replace(b"\\udca9", b"\xa9")   # raw bytes, as whisper.cpp writes them
        sp = TD["dir"] / "split.json"
        sp.write_bytes(raw)
        self.assertEqual([w["w"] for w in mk.words_from_transcript(sp)[0]], ["un", "café", "noir"])
        cached = TD["dir"] / "split-cached.json"           # transcribe.py's cache keeps the bytes as ASCII escapes
        cached.write_text(json.dumps(split))
        self.assertEqual([w["w"] for w in mk.words_from_transcript(cached)[0]], ["un", "café", "noir"])
        old = TD["dir"] / "split-old.json"                 # an older cache that already lost them: the segment text decides
        old.write_text(json.dumps(split).replace("\\udcc3", "\\ufffd").replace("\\udca9", "\\ufffd"))
        self.assertEqual([w["w"] for w in mk.words_from_transcript(old)[0]], ["un", "café", "noir"])
        seg = TD["dir"] / "seg.json"
        seg.write_text(json.dumps({"transcription": [{"offsets": {"from": 0, "to": 900}, "text": " hi"}]}))
        with self.assertRaises(mk.KitError):
            build("kinetic_words", {"transcript": str(seg)})

    def test_audit_checks_each_word_of_a_phrase(self):
        def word(lid, arrived, exit_f):
            return {"id": lid, "type": "text", "lines": [lid], "readGroup": "p0", "arrivedAt": arrived,
                    "animate": {"opacity": [{"f": arrived - 4, "v": 0}, {"f": arrived, "v": 1}],
                                "fade": [{"f": exit_f, "v": 1}, {"f": exit_f + 10, "v": 0}]}}
        ok = {"fps": 30, "frames": 200, "layers": [word("a", 4, 120), word("b", 20, 120)]}
        self.assertEqual(life.audit(ok), [])
        late = {"fps": 30, "frames": 200, "layers": [word("a", 4, 120), word("b", 119, 120)]}   # the phrase passes, the last word flashes
        found = life.audit(late)
        self.assertEqual([(x["layer"], x["kind"]) for x in found], [("b", "short-hold")])
        k, s, words = kinetic()
        self.assertEqual(life.audit(s), [], "the kit keeps every word at least 0.3 s")

    @unittest.skipUnless(CAN_RENDER, "rendering needs macOS with swiftc and ffmpeg")
    def test_rendered_onset_and_clear_end(self):
        binp = TD["dir"] / "mr-k"
        r = subprocess.run(["swiftc", "-O", str(ROOT / "scripts" / "motion_render.swift"), "-o", str(binp)], capture_output=True, text=True)
        if r.returncode:
            self.skipTest("renderer did not compile")
        k, s, words = kinetic(size=(1080, 1920))
        sp = k.out / "spec.json"
        sp.write_text(json.dumps(s))
        f0 = round(spoken(CALM)[0]["t0"] * FPS)

        def alpha_sum(f):
            out = k.out / f"a{f}"
            rr = subprocess.run([str(binp), str(sp), "--png", str(out), "--still", str(f), "--size", "270x480"], capture_output=True, text=True)
            self.assertEqual(rr.returncode, 0, rr.stderr)
            return sum(rgba(out / f"still_{f:04d}.png", 270, 480).raw[3::4])
        chk = subprocess.run([str(binp), str(sp), "--check", "--strict", "--size", "270x480"], capture_output=True, text=True)
        self.assertEqual(chk.returncode, 0, chk.stdout + chk.stderr)
        self.assertEqual(alpha_sum(f0 - 1), 0, "nothing before the first word is said")
        self.assertGreater(alpha_sum(f0), 0, "the first word shows on its onset frame")
        self.assertEqual(alpha_sum(s["frames"] - 1), 0)


if __name__ == "__main__":
    unittest.main(verbosity=1)
