#!/usr/bin/env python3
"""SPLICE 87 Studio generator tests. Standard library only; a temporary FILM_EDITOR_HOME, never the real one.

    python3 tests/test_studio.py

The site is built with --no-render (no Swift, no ffmpeg needed). One render test runs only where macOS, swiftc and
ffmpeg are present.
"""
import html.parser
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fe_testkit import ModuleEnv  # noqa: E402

ENV = ModuleEnv.temp_home(prefix="studio-test-home-")
ENV.install(globals())
CAN_RENDER = platform.system() == "Darwin" and bool(shutil.which("swiftc")) and bool(shutil.which("ffmpeg"))
STATUSES = {"working", "verified", "experimental", "planned"}
SITE = {}


class Links(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self.refs, self.ids = [], set()

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "id" in a:
            self.ids.add(a["id"])
        for k in ("href", "src", "poster"):
            if a.get(k):
                self.refs.append(a[k])


def build(*extra, out=None):
    out = out or Path(tempfile.mkdtemp(prefix="studio-site-")) / "site"
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "studio.py"), "build", "--out", str(out), *extra],
                       capture_output=True, text=True, env=dict(os.environ))
    return r, out


def site():
    if "out" not in SITE:
        r, out = build("--no-render")
        assert r.returncode == 0, r.stderr[-1500:]
        SITE.update(out=out, stdout=r.stdout, html=(out / "index.html").read_text(encoding="utf-8"),
                    registry=json.loads((out / "registry.json").read_text()))
    return SITE


class StudioSite(unittest.TestCase):
    def test_build_prints_the_index_and_writes_valid_html(self):
        s = site()
        self.assertEqual(Path(s["stdout"].strip()), s["out"] / "index.html")
        h = s["html"]
        self.assertTrue(h.startswith("<!doctype html>"))
        for tag in ("html", "head", "body", "main", "section", "details", "table", "article"):
            opens = len(re.findall(rf"<{tag}[\s>]", h))
            closes = h.count(f"</{tag}>")
            self.assertEqual(opens, closes, f"<{tag}> opened {opens} times, closed {closes}")
        for sid in ("families", "motion", "maps", "sound", "techniques", "plan", "roadmap"):
            self.assertIn(f'<section id="{sid}"', h)

    def test_every_technique_card_is_present(self):
        import technique_search
        h = site()["html"]
        cards = technique_search.load_cards()
        self.assertGreater(len(cards), 40)
        for cid in cards:
            self.assertIn(f'id="t-{cid}"', h, cid)

    def test_every_component_and_family_is_present(self):
        import motion_kit
        h = site()["html"]
        for c in motion_kit.COMPONENTS:
            self.assertIn(f'id="c-{c}"', h)
        for f in motion_kit.FAMILIES:
            self.assertIn(f'id="fam-{f}"', h)

    def test_every_registry_entry_has_a_status_and_is_shown(self):
        s = site()
        reg = s["registry"]
        self.assertTrue(reg)
        ids = [e["id"] for e in reg]
        self.assertEqual(len(ids), len(set(ids)), "registry ids are unique")
        for e in reg:
            self.assertIn(e.get("status"), STATUSES, e["id"])
            self.assertTrue(f'data-entry="{e["id"]}" data-status="{e["status"]}"' in s["html"].replace("&#x27;", "'"), f"{e['id']} not shown")

    def test_planned_items_are_flagged_and_adobe_is_planned(self):
        s = site()
        planned = [e for e in s["registry"] if e["status"] == "planned"]
        apps = {e.get("app") for e in planned}
        for app in ("after-effects", "photoshop", "media-encoder", "illustrator"):
            self.assertIn(app, apps)
        for e in s["registry"]:
            if e.get("app") in ("after-effects", "photoshop", "media-encoder", "illustrator"):
                self.assertEqual(e["status"], "planned", f"{e['id']} must not be shown as working yet")
        h = s["html"]
        for e in planned:
            m = re.search(rf'data-entry="{re.escape(e["id"])}" data-status="planned">(.{{0,600}})', h, re.S)
            self.assertTrue(m and "b-planned" in m.group(1), f"{e['id']} lacks a planned badge")

    def test_no_external_urls_and_no_personal_paths(self):
        out = site()["out"]
        home = str(Path.home())
        for p in out.rglob("*"):
            if p.suffix in (".html", ".css", ".js", ".json"):
                text = p.read_text(encoding="utf-8")
                if p.suffix != ".json":
                    self.assertIsNone(re.search(r"https?://", text), f"external URL in {p.name}")
                self.assertNotIn(home, text, p.name)
                self.assertIsNone(re.search(r"(?<![\w<])/(?:Users|home)/[a-z][\w.-]+", text), p.name)
                self.assertNotIn(os.environ["FILM_EDITOR_HOME"], text, p.name)

    def test_relative_links_resolve(self):
        s = site()
        lp = Links()
        lp.feed(s["html"])
        bad = []
        for ref in lp.refs:
            if ref.startswith("#"):
                if ref != "#" and ref[1:] not in lp.ids:
                    bad.append(ref)
                continue
            self.assertFalse(re.match(r"^[a-z]+:", ref), ref)
            if not (s["out"] / ref.split("#")[0]).exists():
                bad.append(ref)
        self.assertFalse(bad, f"broken links: {bad[:10]}")
        css = (s["out"] / "brand" / "tokens.css").read_text()
        for u in re.findall(r'url\("([^"]+)"\)', css):
            self.assertTrue((s["out"] / "brand" / u).is_file(), u)

    def test_site_without_media_and_fonts_is_small(self):
        out = site()["out"]
        size = sum(p.stat().st_size for p in out.rglob("*") if p.is_file() and "media" not in p.parts and p.suffix != ".ttf")
        self.assertLess(size, 1_000_000)

    def test_planner_data_mirrors_creative_direction_suggest(self):
        import creative_direction
        h = site()["html"]
        m = re.search(r'<script type="application/json" id="plan-data">(.*?)</script>', h, re.S)
        data = json.loads(m.group(1))["plan"]
        for ft, has in (("travel", ["maps", "photos"]), ("family", []), ("documentary", ["narration", "archive"])):
            key = ft + "|" + ",".join(x for x in data["has"] if x in has)
            got = [data["ids"][i] for i in data["suggest"][key]]
            self.assertEqual(got, [i for i, _ in creative_direction.suggest(ft, has)])

    def test_reduced_motion_and_theme_hooks(self):
        out = site()["out"]
        js = (out / "studio.js").read_text()
        self.assertIn("prefers-reduced-motion", js)
        self.assertIn('data-theme="dark"', site()["html"])
        self.assertNotIn("autoplay", site()["html"])

    def test_refuses_a_foreign_output_folder(self):
        d = Path(tempfile.mkdtemp(prefix="studio-foreign-"))
        (d / "keep.txt").write_text("x")
        r, _ = build("--no-render", out=d)
        self.assertEqual(r.returncode, 2)
        self.assertTrue((d / "keep.txt").is_file())

    def test_bad_registry_entry_is_refused_and_extra_catalog_loads(self):
        d = Path(tempfile.mkdtemp(prefix="studio-cat-"))
        (d / "registry").mkdir()
        good = {"id": "x-test", "section": "motion", "title": "Test capability", "app": "none", "status": "experimental",
                "summary": "s", "requires": [], "command": "true", "evidence": "test",
                "preview": {"kind": "image", "generate": "exit 3", "path": ""}, "editable_source": None}
        (d / "registry" / "x-test.json").write_text(json.dumps(good))
        r, out = build("--catalog", str(d), "--families", "night-atlas", "--quick", "--no-render")
        self.assertEqual(r.returncode, 0, r.stderr[-800:])
        self.assertIn('data-entry="x-test" data-status="experimental"', (out / "index.html").read_text())
        (d / "registry" / "x-test.json").write_text(json.dumps(dict(good, status="done")))
        r, _ = build("--catalog", str(d), "--no-render")
        self.assertEqual(r.returncode, 2)
        self.assertIn("status must be one of", r.stderr)


@unittest.skipUnless(CAN_RENDER, "rendering needs macOS with swiftc and ffmpeg")
class StudioRender(unittest.TestCase):
    def test_render_one_component_preview_and_cache(self):
        import studio
        bin_dir = Path(tempfile.mkdtemp(prefix="studio-bin-"))
        binp = bin_dir / "motion_render"
        r = subprocess.run(["swiftc", "-O", str(ROOT / "scripts" / "motion_render.swift"), "-o", str(binp)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-800:])
        saved = os.environ.get("FE_MOTION_BIN")
        os.environ["FE_MOTION_BIN"] = str(binp)
        try:
            cache = Path(os.environ["FILM_EDITOR_HOME"]) / "cache" / "studio"
            content = {"text": "Studio test", "sub": "one line"}
            m = studio.render_motion("title", "clean-editorial", 0, content, cache, print)
            self.assertNotIn("error", m, m.get("error"))
            mp4 = m["dir"] / "preview.mp4"
            self.assertTrue(mp4.is_file() and (m["dir"] / "still.jpg").is_file())
            self.assertLess(mp4.stat().st_size, 2_000_000)
            self.assertFalse(list(cache.rglob("*.mov")), "the ProRes intermediate is deleted")
            probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,width", "-of", "csv=p=0", str(mp4)],
                                   capture_output=True, text=True).stdout
            self.assertIn("h264", probe)
            self.assertIn(str(studio.PREVIEW_W), probe)
            again = studio.render_motion("title", "clean-editorial", 0, content, cache, print)
            self.assertTrue(again.get("cached"))
        finally:
            if saved is None:
                os.environ.pop("FE_MOTION_BIN", None)
            else:
                os.environ["FE_MOTION_BIN"] = saved
            shutil.rmtree(bin_dir, ignore_errors=True)


if __name__ == "__main__":
    ENV.apply()
    try:
        unittest.main(verbosity=1)
    finally:
        ENV.restore()
