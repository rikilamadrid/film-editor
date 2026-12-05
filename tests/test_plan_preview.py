#!/usr/bin/env python3
"""plan_preview.py on a real edit_build plan built from synthetic ffmpeg media (temp dir only)."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"
sys.path.insert(0, str(HERE))
from fe_testkit import ModuleEnv  # noqa: E402

ENV = ModuleEnv(FILM_EDITOR_STORAGE_POLICY=os.environ.get("FILM_EDITOR_STORAGE_POLICY") or str(HERE / "fixtures" / "storage-policy-tests.json"))
ENV.install(globals())

FPS = 30


def ff(*args):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", *map(str, args)], check=True)


def py(script, *args, ok=True):
    env = dict(os.environ, FILM_EDITOR_HOME=str(Path(args[0]).resolve().parent / "test-home"))
    p = subprocess.run([sys.executable, str(SCRIPTS / script), *map(str, args)], capture_output=True, text=True, env=env)
    if ok and p.returncode != 0:
        raise AssertionError(f"{script} {args}: {p.stdout}\n{p.stderr}")
    return p


def pixel(mp4, t, x, y):
    raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", str(t), "-i", str(mp4), "-frames:v", "1",
                          "-vf", f"format=rgb24,crop=1:1:{x}:{y}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, check=True).stdout
    return tuple(raw[:3])


def rms_db(mp4, t0, t1, freq=None):
    af = (f"bandpass=f={freq}:width_type=h:w=40,bandpass=f={freq}:width_type=h:w=40," if freq else "") + "astats=measure_overall=RMS_level:measure_perchannel=none"
    p = subprocess.run(["ffmpeg", "-nostdin", "-v", "info", "-ss", str(t0), "-t", str(t1 - t0), "-i", str(mp4), "-vn",
                        "-af", af, "-f", "null", "-"], capture_output=True, text=True)
    m = re.findall(r"RMS level dB: (-?[\d.]+|-inf)", p.stderr)
    return -120.0 if not m or m[-1] == "-inf" else float(m[-1])


def probe(mp4, entries):
    p = subprocess.run(["ffprobe", "-v", "error", "-show_entries", entries, "-of", "json", str(mp4)],
                       capture_output=True, text=True, check=True)
    return json.loads(p.stdout)


class PlanPreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        r = cls.root = Path(cls.tmp.name)
        src = r / "src"
        src.mkdir()
        ff("-f", "lavfi", "-i", "color=c=0x2060a0:s=640x360:r=30:d=4", "-f", "lavfi", "-i", "sine=f=440:d=4",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", src / "A.mp4")         # sync tone, 640x360
        ff("-f", "lavfi", "-i", "testsrc2=s=400x300:r=25:d=3", "-f", "lavfi", "-i", "sine=f=880:d=3",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", src / "B.mp4")         # 4:3, 25 fps
        ff("-f", "lavfi", "-i", "testsrc2=s=320x180:r=24:d=3", "-c:v", "libx264", "-pix_fmt", "yuv420p", src / "C.mp4")  # silent
        ff("-f", "lavfi", "-i", "color=c=red:s=320x180:r=30:d=2", "-f", "lavfi", "-i",
           "color=c=black:s=320x180:r=30:d=2,drawbox=x=100:y=60:w=120:h=60:color=white:t=fill,format=gray",
           "-filter_complex", "[0:v]format=yuva444p10le[a];[a][1:v]alphamerge", "-c:v", "prores_ks", "-profile:v", "4444",
           "-pix_fmt", "yuva444p10le", src / "card.mov")                                  # straight alpha: red box only
        ff("-f", "lavfi", "-i", "sine=f=220:d=6", "-c:a", "pcm_s16le", src / "music.wav")
        intent = {"name": "Preview Test", "size": [320, 180], "fps": FPS,
                  "media": {k: str(src / f) for k, f in (("A", "A.mp4"), ("B", "B.mp4"), ("C", "C.mp4"))},
                  "chapters": [{"name": "One",
                                "music": {"path": str(src / "music.wav"), "gain_db": -10, "tail": 2.0, "fade_out": 0.5},
                                "items": [
                                    {"clip": "C", "len": 1.0, "at": 0.5, "frame": "fill"},
                                    {"clip": "B", "len": 1.0, "at": 0.5, "frame": "fit", "audio": "bed"},
                                    {"card": str(src / "card.mov"), "len": 1.0, "over": True, "delay": 0.2},
                                    {"clip": "A", "len": 2.0, "at": 0.8, "audio": "sync", "a_lead": 0.5}]}]}
        (r / "intent.json").write_text(json.dumps(intent))
        cls.out = r / "out"
        py("edit_build.py", r / "intent.json", cls.out)
        cls.plan_path = cls.out / "Preview_Test.plan.json"
        ff("-f", "lavfi", "-i", "sine=f=1320:d=1", "-c:a", "pcm_s16le", src / "sfx.wav")
        cls.plan = json.loads(cls.plan_path.read_text())
        cls.plan["sfx"] = [{"path": str(src / "sfx.wav"), "rec_in": 2.6, "rec_out": 3.4, "gain_db": 0, "note": "stem"}]
        cls.plan_path.write_text(json.dumps(cls.plan))
        cls.r_label = r / "label.mp4"
        cls.r_plain = r / "plain.mp4"
        p = py("plan_preview.py", cls.plan_path, cls.r_label)
        cls.label_stdout = p.stdout
        cls.plain_stdout = py("plan_preview.py", cls.plan_path, cls.r_plain, "--no-label", "--max-inputs", 2).stdout

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_duration_and_streams(self):
        for f in (self.r_label, self.r_plain):
            j = probe(f, "format=duration:stream=codec_name,width,height,r_frame_rate,sample_rate,channels")
            self.assertAlmostEqual(float(j["format"]["duration"]), self.plan["duration"], delta=1.0 / FPS + 0.001)
            v = next(s for s in j["streams"] if s["codec_name"] == "h264")
            a = next(s for s in j["streams"] if s["codec_name"] == "aac")
            self.assertEqual((v["width"], v["height"], v["r_frame_rate"]), (320, 180, "30/1"))
            self.assertEqual((int(a["sample_rate"]), a["channels"]), (48000, 2))

    def test_segmented_render_was_split(self):
        self.assertIn("segment 2/", self.plain_stdout)
        self.assertNotIn("segment 2/", self.label_stdout)

    def test_card_over_shot_at_its_time_and_absent_before(self):
        card = next(c for c in self.plan["cards"])
        t_on, t_before = card["rec_in"] + 0.4, card["rec_in"] - 0.1
        for f in (self.r_label, self.r_plain):
            r, g, b = pixel(f, t_on, 160, 90)
            self.assertTrue(r > 180 and g < 80 and b < 80, (r, g, b))          # opaque red box of the card
            r, g, b = pixel(f, t_on, 20, 150)                                    # transparent part: the shot below
            self.assertTrue(b > r + 30, (r, g, b))
            r, g, b = pixel(f, t_before, 160, 90)
            self.assertTrue(b > r + 30, (r, g, b))                               # no card yet

    def test_black_outside_fit_shot(self):
        r, g, b = pixel(self.r_plain, 1.5, 4, 90)                                # B is 4:3 'fit': pillarbox
        self.assertTrue(max(r, g, b) < 24, (r, g, b))

    def test_j_cut_audio_leads_picture(self):
        a = next(s for s in self.plan["shots"] if s["clip"] == "A")
        self.assertGreater(a["a_lead"], 0.4)
        for f in (self.r_label, self.r_plain):
            before = rms_db(f, a["rec_in"] - 0.25, a["rec_in"] - 0.05, 440)
            earlier = rms_db(f, a["rec_in"] - a["a_lead"] - 0.2, a["rec_in"] - a["a_lead"] - 0.05, 440)
            after = rms_db(f, a["rec_in"] + 0.3, a["rec_in"] + 0.6, 440)
            self.assertGreater(before, earlier + 25)                              # sound starts before the cut
            self.assertGreater(after, before - 1)

    def test_music_ducks_under_sync(self):
        a = next(s for s in self.plan["shots"] if s["clip"] == "A")
        for f in (self.r_label, self.r_plain):
            free = rms_db(f, 0.3, 0.8, 220)                                       # music alone
            ducked = rms_db(f, a["rec_in"] + 0.3, a["rec_in"] + 0.8, 220)
            self.assertGreater(free - ducked, 9)                                  # 13 dB written in the plan

    def test_sfx_stem_placed_at_rec_in(self):
        for f in (self.r_label, self.r_plain):
            self.assertLess(rms_db(f, 2.1, 2.5, 1320), -60)
            self.assertGreater(rms_db(f, 2.7, 3.2, 1320), -40)

    def test_silent_source_is_skipped(self):
        self.assertLess(rms_db(self.r_plain, 0.3, 0.8, 440), -50)
        self.assertGreater(rms_db(self.r_plain, 0.3, 0.8, 220), -40)             # music still there

    def test_no_clipping(self):
        m = subprocess.run(["ffmpeg", "-nostdin", "-nostats", "-i", str(self.r_plain), "-vn", "-af", "ebur128=peak=true",
                            "-f", "null", "-"], capture_output=True, text=True).stderr
        peak = float(re.findall(r"Peak:\s+(-?[\d.]+) dBFS", m)[-1])
        self.assertLess(peak, -1.0)
        self.assertIn("integrated loudness", self.label_stdout)

    def test_label_default_and_no_label(self):
        # the plate sits top left: bright text pixels exist only in the labelled render
        def brightest(f):
            return max(max(pixel(f, 0.3, x, y)) for x in range(8, 100, 2) for y in range(6, 18, 2))
        self.assertGreater(brightest(self.r_label), 235)
        self.assertLess(brightest(self.r_label) - 0, 256)
        self.assertNotEqual([pixel(self.r_label, 0.3, x, 10) for x in range(6, 100, 3)],
                            [pixel(self.r_plain, 0.3, x, 10) for x in range(6, 100, 3)])
        self.assertIn("not a Premiere export", probe(self.r_plain, "format_tags=comment")["format"]["tags"]["comment"])
        self.assertIn("REMINDER", self.label_stdout)
        self.assertIn("REMINDER", self.plain_stdout)

    def test_refuses_to_overwrite_and_never_beside_sources(self):
        scratch = self.root / "scratch.mp4"
        shutil.copy(self.r_label, scratch)
        p = py("plan_preview.py", self.plan_path, scratch, ok=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("--replace", p.stderr)
        p = py("plan_preview.py", self.plan_path, self.root / "src" / "x.mp4", ok=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("source media", p.stderr)
        self.assertFalse((self.root / "src" / "x.mp4").exists())
        before = scratch.stat().st_mtime_ns
        py("plan_preview.py", self.plan_path, scratch, "--replace", "--range", 1, 2, "--size", "160x90")
        self.assertGreater(scratch.stat().st_mtime_ns, before)
        j = probe(scratch, "format=duration:stream=width,height")
        self.assertAlmostEqual(float(j["format"]["duration"]), 1.0, delta=1.0 / FPS + 0.001)
        self.assertEqual((j["streams"][0]["width"], j["streams"][0]["height"]), (160, 90))
        self.assertEqual([p.name for p in self.root.glob(".plan_preview_*")], [])   # no work folder left


if __name__ == "__main__":
    unittest.main(verbosity=1)
