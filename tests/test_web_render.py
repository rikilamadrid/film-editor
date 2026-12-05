#!/usr/bin/env python3
"""Tests for scripts/web_render.py, the optional procedural web backend.

The pure parts (readcheck analysis, URLs, the unavailable exit) run everywhere. The browser tests run only where node,
playwright-core (npm ci --prefix scripts/web) and a local Chrome or Playwright Chromium exist, and skip cleanly
elsewhere (CI has none of them).

    python3 tests/test_web_render.py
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
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fe_testkit import ModuleEnv, permissive_storage_policy  # noqa: E402

ENV = ModuleEnv.temp_home(prefix="fe-web-test-home-", FILM_EDITOR_STORAGE_POLICY=permissive_storage_policy())
ENV.install(globals())
import web_render as wr  # noqa: E402
import av_timeline as av  # noqa: E402

SWISS = SKILL / "assets" / "web" / "kinetic-swiss"
CRT = SKILL / "assets" / "web" / "crt-overlay"
HAVE = wr.available()
SIZE = (320, 180)

PROBE_PAGE = """<!doctype html><html><head><meta charset="utf-8"></head><body><script>
const tries = {net: 'https://example.org/', file: 'file:///etc/hosts', link: 'outside/secret.txt', own: 'own.txt'};
const res = {};
Promise.all(Object.entries(tries).map(([k, u]) => fetch(u).then(r => r.ok ? r.text() : 'status ' + r.status)
  .then(x => { res[k] = x; }, e => { res[k] = 'blocked'; }))).then(() => {
  window.EV = Object.entries(res).map(([k, v], i) => ({t: i, kind: 'sfx', id: k, cue: String(v).slice(0, 40)}));
  window.READY = true; });
window.DUR = 1; window.render = () => {};
</script></body></html>"""

HANG_PAGE = """<!doctype html><html><body><script>window.DUR = 3; window.EV = [];
window.render = t => { if (t >= 0.2) { while (true) {} } }; window.READY = true;</script></body></html>"""

THROW_PAGE = """<!doctype html><html><body><script>window.DUR = 3; window.EV = [];
window.render = t => { if (t >= 0.2) throw new Error('boom at ' + t); }; window.READY = true;</script></body></html>"""

SHORT_TEXT_PAGE = """<!doctype html><html><head><meta charset="utf-8"><style>html,body{margin:0;background:#000}
#a{position:absolute;left:40px;top:60px;color:#fff;font:20px sans-serif;white-space:nowrap}
#b{position:absolute;left:300px;top:120px;color:#fff;font:20px sans-serif;white-space:nowrap}</style></head><body>
<div id="a">five words shown too briefly</div><div id="b">off the edge</div><script>
window.DUR = 2; window.EV = [{t: 0.2, kind: 'graphic-in', id: 'a'}];
const box = el => { const r = el.getBoundingClientRect(); return {x0: r.left, y0: r.top, x1: r.right, y1: r.bottom}; };
window.render = t => { document.getElementById('a').style.display = t >= 0.2 && t < 0.7 ? 'block' : 'none'; };
window.TEXTS = t => { const out = []; if (t >= 0.2 && t < 0.7) out.push({id: 'a', text: 'five words shown too briefly', ...box(document.getElementById('a'))});
  out.push({id: 'b', text: 'off the edge', ...box(document.getElementById('b'))}); return out; };
window.READY = true;</script></body></html>"""


def frame_rgba(mov, t, size):
    p = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t), "-i", str(mov), "-frames:v", "1", "-f", "rawvideo",
                        "-pix_fmt", "rgba", "-"], capture_output=True, check=True)
    assert len(p.stdout) == size[0] * size[1] * 4
    return p.stdout


class Pure(unittest.TestCase):
    def test_reading_rule_is_motion_lifecycle(self):
        samples = [{"t": round(i * 0.1, 3), "boxes": [{"id": "a", "text": "one two three four five", "x0": 20, "y0": 20,
                                                        "x1": 200, "y1": 40}] if i < 10 else []} for i in range(30)]
        res = wr.analyse_texts(samples, 320, 180, 0.1)
        self.assertEqual(res["seen"][0]["need_s"], 2.5)              # 1.0 + 0.3 x 5
        self.assertEqual(res["problems"][0]["kind"], "short-hold")

    def test_outside_frame_and_safe(self):
        samples = [{"t": 0.0, "boxes": [{"id": "edge", "text": "x", "x0": 300, "y0": 10, "x1": 340, "y1": 30},
                                        {"id": "unsafe", "text": "y", "x0": 2, "y0": 50, "x1": 40, "y1": 70},
                                        {"id": "free", "text": "z", "x0": 0, "y0": 0, "x1": 999, "y1": 9, "pass": True}]}]
        kinds = {p["id"]: p["kind"] for p in wr.analyse_texts(samples, 320, 180, 0.04)["problems"]}
        self.assertEqual(kinds["edge"], "outside-frame")
        self.assertIn("outside-safe", [p["kind"] for p in wr.analyse_texts(samples, 320, 180, 0.04)["problems"]
                                       if p["id"] == "unsafe"])
        self.assertNotIn("free", kinds)

    def test_page_spec_and_size(self):
        spec = wr.page_spec(SWISS, "words=A")
        self.assertEqual((spec["root"], spec["rel"], spec["query"]), (str(SWISS.resolve()), "index.html", "words=A"))
        self.assertNotIn("url", spec, "local pages are served from their folder, never by file:// URL")
        with self.assertRaises(wr.WebError):
            wr.page_spec("https://example.org/p")                  # remote needs --allow-remote
        self.assertEqual(wr.page_spec("https://example.org/p?x=1", "y=2", allow_remote=True),
                         {"url": "https://example.org/p?x=1&y=2", "allow_remote": True})
        with self.assertRaises(wr.WebError):
            wr.page_spec("file:///etc/hosts")
        with self.assertRaises(wr.WebError):
            wr.parse_size("321x180")
        with self.assertRaises(wr.WebError):
            wr.page_spec("/nonexistent/page")

    def test_unavailable_exits_3_with_hint(self):
        saved = os.environ.get("SPLICE_WEB_NODE")
        os.environ["SPLICE_WEB_NODE"] = "/nonexistent/node"
        try:
            p = subprocess.run([sys.executable, str(SKILL / "scripts" / "web_render.py"), "check"], capture_output=True,
                               text=True)
        finally:
            os.environ.pop("SPLICE_WEB_NODE") if saved is None else os.environ.__setitem__("SPLICE_WEB_NODE", saved)
        self.assertEqual(p.returncode, 3)
        self.assertIn("npm ci --prefix scripts/web", p.stdout + p.stderr)

    def test_package_pins_exact_version(self):
        pkg = json.loads((SKILL / "scripts" / "web" / "package.json").read_text())
        v = pkg["dependencies"]["playwright-core"]
        self.assertRegex(v, r"^\d+\.\d+\.\d+$", "exact version, no ^ or ~")
        self.assertTrue((SKILL / "scripts" / "web" / "package-lock.json").is_file())

    def test_demo_pages_use_no_external_assets(self):
        for page in (SWISS, CRT):
            html = (page / "index.html").read_text()
            self.assertNotRegex(html, r"(src|href)=\"https?://", page.name)
            self.assertNotIn("@font-face", html)


@unittest.skipUnless(HAVE, "optional web backend not available (node + playwright-core + local Chrome)")
class Browser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.td = Path(tempfile.mkdtemp(prefix="fe-web-test-"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.td, ignore_errors=True)

    def test_check(self):
        self.assertEqual(wr.main(["check"]), 0)

    def test_same_t_same_pixels(self):
        a = wr.stills(SWISS, [1.234, 1.234], self.td / "a", SIZE)
        self.assertEqual(len(set(a)), 1, "one file per time")
        b = wr.stills(SWISS, [1.234, 5.0], self.td / "b", SIZE)
        self.assertEqual(Path(a[0]).read_bytes(), Path(b[0]).read_bytes(), "a fresh page draws identical pixels")
        c = wr.stills(CRT, [0.9], self.td / "c", SIZE, q="glitch=0.85", alpha=True)
        d = wr.stills(CRT, [3.0, 0.9], self.td / "d", SIZE, q="glitch=0.85", alpha=True)
        self.assertEqual(Path(c[0]).read_bytes(), Path(sorted(d)[0]).read_bytes(), "order of drawing does not matter")

    def test_alpha_render_and_package(self):
        out = self.td / "crt_v01"
        man = wr.render(CRT, out, fps=30, size=SIZE, q="dur=1&glitch=0.5", alpha=True, log=lambda *_: None)
        mov = out / "crt_v01.mov"
        probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,profile,pix_fmt,nb_frames",
                                "-of", "json", str(mov)], capture_output=True, text=True, check=True)
        st = json.loads(probe.stdout)["streams"][0]
        self.assertEqual((st["codec_name"], st["profile"]), ("prores", "4444"))
        self.assertIn("yuva", st["pix_fmt"])
        alpha = frame_rgba(mov, 0.55, SIZE)[3::4]          # OSD text and a glitch are on
        self.assertLess(min(alpha), 128, "the overlay is see-through")
        self.assertGreater(max(alpha), 200, "and has opaque detail")
        self.assertEqual(man["frames"], 30)
        pkg = json.loads((out / "package.json").read_text())
        layer = pkg["graphics_layers"][0]
        self.assertEqual((layer["file"], layer["role"], layer["src_out"]), ("crt_v01.mov", "gfx", 1.0))
        tl = json.loads((out / "events.json").read_text())
        self.assertEqual(av.validate(tl), [])
        self.assertIn("visual-hit", [e["kind"] for e in tl["events"]])
        with self.assertRaises(wr.WebError):
            wr.render(CRT, out, size=SIZE, q="dur=1")          # never re-render into a used folder

    def test_opaque_render_is_422hq(self):
        out = self.td / "swiss_v01"
        man = wr.render(SWISS, out, fps=10, size=SIZE, q="words=Cut", log=lambda *_: None)
        self.assertEqual(man["codec"], "prores_422_hq")
        self.assertEqual(man["readcheck"]["problems"], [])
        probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=profile,pix_fmt", "-of", "json",
                                str(out / "swiss_v01.mov")], capture_output=True, text=True, check=True)
        st = json.loads(probe.stdout)["streams"][0]
        self.assertEqual((st["profile"], st["pix_fmt"]), ("HQ", "yuv422p10le"))

    def test_events_exported(self):
        raw, tl = wr.events(SWISS, "words=One|two;Three")
        self.assertGreater(raw["dur"], 0)
        kinds = [e["kind"] for e in tl["events"]]
        self.assertEqual(kinds.count("graphic-in"), 3)               # grid + two blocks
        self.assertEqual(kinds.count("cut"), 1)
        self.assertEqual(av.validate(tl), [])

    def test_readcheck_catches_short_and_off_frame_text(self):
        page = self.td / "short.html"
        page.write_text(SHORT_TEXT_PAGE)
        rc = wr.readcheck(page, size=SIZE, step=0.05)
        kinds = {p["id"]: p["kind"] for p in rc["problems"]}
        self.assertEqual(kinds.get("a"), "short-hold")
        self.assertEqual(kinds.get("b"), "outside-frame")
        self.assertEqual(wr.main(["readcheck", str(page), "--size", "320x180"]), 1)
        self.assertEqual(wr.main(["readcheck", str(SWISS), "--size", "640x360"]), 0)
        self.assertEqual(wr.main(["readcheck", str(CRT), "--size", "640x360"]), 0)


def tagged_processes(tag):
    p = subprocess.run(["pgrep", "-f", tag], capture_output=True, text=True)
    return [x for x in p.stdout.split() if x.strip()]


@unittest.skipUnless(HAVE, "optional web backend not available (node + playwright-core + local Chrome)")
class Isolation(unittest.TestCase):
    def setUp(self):
        self.td = Path(tempfile.mkdtemp(prefix="fe-web-iso-"))
        self.addCleanup(shutil.rmtree, self.td, True)

    def test_no_network_no_file_reads_no_escape(self):
        site, secret = self.td / "site", self.td / "secret"
        site.mkdir()
        secret.mkdir()
        (secret / "secret.txt").write_text("TOP-SECRET")
        (site / "outside").symlink_to(secret)                    # a symlink out of the page folder
        (site / "own.txt").write_text("mine")
        (site / "index.html").write_text(PROBE_PAGE)
        raw, _ = wr.events(site, size=SIZE)
        got = {e["id"]: e.get("cue") for e in raw["ev"]}
        self.assertEqual(got["own"], "mine", "the page's own folder is readable")
        self.assertEqual(got["net"], "blocked")
        self.assertEqual(got["file"], "blocked")
        self.assertNotIn("TOP-SECRET", json.dumps(got))
        self.assertEqual(got["link"], "status 403")

    def _env_tag(self):
        tag = f"fe-web-test-{os.getpid()}-{id(self)}"
        saved = os.environ.get("SPLICE_WEB_TAG")
        os.environ["SPLICE_WEB_TAG"] = tag
        self.addCleanup(lambda: os.environ.pop("SPLICE_WEB_TAG") if saved is None
                        else os.environ.__setitem__("SPLICE_WEB_TAG", saved))
        return tag

    def _assert_nothing_survives(self, tag):
        import time
        for _ in range(20):
            if not tagged_processes(tag):
                return
            time.sleep(0.25)
        self.fail(f"processes survived: {tagged_processes(tag)}")

    def test_forced_failure_leaves_no_chrome_or_ffmpeg(self):
        tag = self._env_tag()
        page = self.td / "throw.html"
        page.write_text(THROW_PAGE)
        with self.assertRaises(wr.WebError) as cm:
            wr.render(page, self.td / "out_v01", fps=10, size=SIZE, log=lambda *_: None)
        self.assertIn("boom", str(cm.exception))
        self._assert_nothing_survives(tag)
        self.assertFalse((self.td / "out_v01").exists(), "a failed render leaves nothing behind")

    def test_timeout_stops_the_whole_group(self):
        tag = self._env_tag()
        page = self.td / "hang.html"
        page.write_text(HANG_PAGE)
        mov = self.td / "hang.mov"
        with self.assertRaises(wr.WebError) as cm:
            wr.run_node("frames", {**wr.page_spec(page), "w": SIZE[0], "h": SIZE[1], "fps": 10, "alpha": False,
                                   "ffmpeg": wr.ffmpeg_args(10, SIZE, False, mov)}, timeout=8)
        self.assertIn("did not finish", str(cm.exception))
        self._assert_nothing_survives(tag)


if __name__ == "__main__":
    unittest.main(verbosity=1)
