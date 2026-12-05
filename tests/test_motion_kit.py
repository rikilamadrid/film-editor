#!/usr/bin/env python3
"""scripts/motion_kit.py and scripts/geodata.py. Pure parts (styles, history, place resolution, content refusals) run
anywhere; rendering needs macOS with swiftc and ffmpeg and skips otherwise. Everything uses a temporary FILM_EDITOR_HOME
with fixture geodata (fictional countries and places, generated tiny rasters) and generated images; nothing real is read.

    python3 tests/test_motion_kit.py
"""
import contextlib
import io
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
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fe_testkit import ModuleEnv  # noqa: E402
import geodata  # noqa: E402
import motion_kit as mk  # noqa: E402
import native_build as nb  # noqa: E402

ENV = ModuleEnv.temp_home(prefix="fe-kit-test-home-",
                          FILM_EDITOR_STORAGE_POLICY=os.environ.get("FILM_EDITOR_STORAGE_POLICY")
                          or str(Path(__file__).resolve().parent / "fixtures" / "storage-policy-tests.json"))
WORK = {}
CAN_RENDER = platform.system() == "Darwin" and bool(shutil.which("swiftc")) and bool(shutil.which("ffmpeg"))
needs_render = unittest.skipUnless(CAN_RENDER, "rendering needs macOS with swiftc and ffmpeg")


def _ring(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]


def write_geodata(home):
    raw = Path(home) / "geodata" / "raw"
    raw.mkdir(parents=True)
    land = [("Andoria", "AND", -80, -20, -70, 0), ("Boliland", "BOL", -70, -22, -60, -8), ("Seaward", "SEA", -85, -40, -75, -25)]
    feats = [{"type": "Feature", "properties": {"ADMIN": n, "NAME": n, "NAME_LONG": n, "ISO_A3": a, "ADM0_A3": a, "SOVEREIGNT": n},
              "geometry": {"type": "Polygon", "coordinates": [_ring(*b)]}} for n, a, *b in land]
    for name in ("ne_110m_admin_0_countries.geojson", "ne_50m_admin_0_countries.geojson"):
        (raw / name).write_text(json.dumps({"type": "FeatureCollection", "features": feats}))

    def pl(name, ascii_, country, a3, lon, lat, pop, nid):
        return {"type": "Feature", "properties": {"name": name, "nameascii": ascii_, "adm0name": country, "adm0_a3": a3, "iso_a2": a3[:2],
                                                  "sov0name": country, "pop_max": pop, "rank_max": 8, "ne_id": nid},
                "geometry": {"type": "Point", "coordinates": [lon, lat]}}
    places = [pl("Limaria", "Limaria", "Andoria", "AND", -77.0, -12.0, 9000000, 1), pl("Cuzco-Ü", "Cuzco-U", "Andoria", "AND", -72.0, -13.5, 360000, 2),
              pl("Santiago", "Santiago", "Andoria", "AND", -75.0, -14.0, 5000000, 3), pl("Santiago", "Santiago", "Boliland", "BOL", -65.0, -15.0, 1500000, 4),
              pl("Portoverde", "Portoverde", "Andoria", "AND", -74.0, -5.0, 9900000, 5), pl("Portoverde", "Portoverde", "Boliland", "BOL", -62.0, -20.0, 25000, 6),
              pl("Altoville", "Altoville", "Boliland", "BOL", -66.0, -17.0, 800000, 7)]
    (raw / "ne_10m_populated_places_simple.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": places}))
    for sub, name in (("sr50", "SR_50M.tif"), ("gray50", "GRAY_50M_SR_OB.tif")):
        d = Path(home) / "geodata" / "relief" / sub
        d.mkdir(parents=True)
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "gradients=s=360x180:c0=0x303030:c1=0xc8c8c8:seed=2",
                        "-frames:v", "1", str(d / name)], check=True, capture_output=True)


def write_images(d):
    d.mkdir(parents=True, exist_ok=True)
    for i, (w, h) in enumerate(((640, 427), (427, 640), (640, 480))):
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
                        f"gradients=s={w}x{h}:c0=0x2b4a5a:c1=0xd9b27c:x0=0:y0=0:x1={w}:y1={h}:seed={i + 3}", "-frames:v", "1", str(d / f"p{i + 1}.jpg")],
                       check=True, capture_output=True)
    chain = ["drawbox=x=60:y=70:w=300:h=20:c=0x2a2018@0.9:t=fill"] + [f"drawbox=x=60:y={130 + 34 * i}:w={380 + (i * 37) % 120}:h=9:c=0x2a2018@0.75:t=fill"
                                                                      for i in range(18)]
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0xf1e9d2:s=560x760", "-vf", ",".join(chain),
                    "-frames:v", "1", str(d / "doc.png")], check=True, capture_output=True)
    # a generated figure and its RGBA cut-out at the same size, for type_behind and cutout_depth (no Vision needed)
    import subject_mask
    w, h, photo, cut = 480, 320, bytearray(), bytearray()
    for y in range(h):
        for x in range(w):
            fx, fy = (x + 0.5) / w, (y + 0.5) / h
            on = math.hypot((fx - 0.5) * 1.5, fy - 0.26) <= 0.09 or (0.46 <= fx <= 0.54 and fy >= 0.36)
            photo += bytes((200, 60, 40) if on else (70 + int(60 * fx), 120 + int(60 * fy), 170))
            cut += bytes((200, 60, 40, 255) if on else (0, 0, 0, 0))
    subject_mask.write_png(d / "fig.png", w, h, photo, 3)
    subject_mask.write_png(d / "fig-cut.png", w, h, cut, 4)


def setUpModule():
    ENV.apply()
    home = Path(os.environ["FILM_EDITOR_HOME"])
    WORK["tmp"] = Path(tempfile.mkdtemp(prefix="fe-kit-work-"))
    write_geodata(home)
    write_images(WORK["tmp"] / "img")
    WORK["saved_bin"] = os.environ.get("FE_MOTION_BIN")
    if CAN_RENDER:
        binp = WORK["tmp"] / "motion_render"
        r = subprocess.run(["swiftc", "-O", str(ROOT / "scripts" / "motion_render.swift"), "-o", str(binp)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr[-800:]
        os.environ["FE_MOTION_BIN"] = str(binp)


def tearDownModule():
    if WORK.get("saved_bin") is None:
        os.environ.pop("FE_MOTION_BIN", None)
    else:
        os.environ["FE_MOTION_BIN"] = WORK["saved_bin"]
    shutil.rmtree(WORK.get("tmp", ""), ignore_errors=True)
    shutil.rmtree(os.environ.get("FILM_EDITOR_HOME", ""), ignore_errors=True)
    ENV.restore()


def img(name):
    return str(WORK["tmp"] / "img" / name)


def content_for(component):
    return {
        "title": {"text": "The Long Way to Cusco and Back Again Across the Altiplano", "sub": "A journey in four crossings"},
        "lower_third": {"name": "Marta Quispe", "role": "Guide, Sacred Valley"},
        "location": {"place": "Limaria", "date": "14 June 2019", "coord": [-77.0, -12.0], "locator": True},
        "date_ticker": {"items": [{"t": 0, "day": 7, "text": "Limaria"}, {"t": 9, "day": 8, "text": "Altoville"}, {"t": 18, "day": 10, "text": "Seaward"}]},
        "route_map": {"places": [{"name": "Limaria"}, {"name": "Cuzco-Ü", "sub": "day 4"}, {"name": "Altoville", "lon": -66.0, "lat": -17.0}],
                      "route_kind": "symbolic", "highlight": ["Andoria"], "counter": ["Boliland"], "title": "The route"},
        "globe_zoom": {"to": "Limaria", "highlight": ["Andoria"]},
        "region_highlight": {"regions": ["Andoria"], "counter": ["Boliland"], "label": "Two neighbours"},
        "annotate": {"items": [{"kind": "arrow", "at": [0.6, 0.45], "text": "you are here", "hand": True}, {"kind": "circle", "at": [0.3, 0.6]},
                               {"kind": "underline", "rect": [0.35, 0.2, 0.3, 0.05]}, {"kind": "bracket", "rect": [0.5, 0.6, 0.2, 0.2], "text": "the gap"},
                               {"kind": "box", "rect": [0.1, 0.1, 0.2, 0.1]}]},
        "document": {"image": img("doc.png"), "focus_rect": [0.08, 0.24, 0.8, 0.12], "highlight_rects": [[0.1, 0.25, 0.5, 0.03]],
                     "circle_rect": [0.1, 0.3, 0.3, 0.03], "label": "Letter to Elena, 1953"},
        "photo_card": {"image": img("p1.jpg"), "caption": "Plaza de Armas, 1998"},
        "photo_stack": {"images": [img("p1.jpg"), img("p2.jpg"), img("p3.jpg")], "layout": "scatter", "focus": 1},
        "map_window": {"map": {"places": [{"name": "Limaria"}, {"name": "Cuzco-Ü"}], "route_kind": "symbolic"}, "window": "circle",
                       "window_rect": [0.2, 0.2, 0.6, 0.6]},
        "chapter": {"number": 2, "title": "Crossing the Altiplano", "sub": "Four days at four thousand metres"},
        "counter": {"from": 0, "to": 3200, "unit": "metres above the sea", "label": "The highest pass"},
        "type_behind": {"text": "Summer road", "image": img("fig.png"), "cutout": img("fig-cut.png")},
        "cutout_depth": {"image": img("fig.png"), "cutout": img("fig-cut.png")},
        "kinetic_words": {"words": [{"w": "We", "t0": 0.4, "t1": 0.6}, {"w": "never", "t0": 0.7, "t1": 1.0},
                                    {"w": "thought.", "t0": 1.1, "t1": 1.5}], "emphasis": ["never"]},
    }[component]


def make_style(family="night-atlas", seed=0, name="film"):
    p = WORK["tmp"] / f"style-{family}-{seed}.json"
    p.write_text(json.dumps(mk.make_style(family, seed, name)))
    return p


def render(component, content, out, family="night-atlas", size=(640, 360), **kw):
    c = WORK["tmp"] / f"content-{Path(out).name}.json"
    c.write_text(json.dumps(content))
    kw.setdefault("do_preview", False)
    return mk.render_component(component, make_style(family), c, out, size=size, **kw)


def fresh(name):
    p = WORK["tmp"] / "out" / name
    shutil.rmtree(p, ignore_errors=True)
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


# ====================================================================== pure parts
class StyleTests(unittest.TestCase):
    def test_style_generation_is_deterministic(self):
        a, b = mk.make_style("sand-relief", 5, "x"), mk.make_style("sand-relief", 5, "x")
        self.assertEqual(json.dumps(a, sort_keys=True), json.dumps(b, sort_keys=True))
        self.assertEqual(mk.style_hash(a), mk.style_hash(b))
        self.assertNotEqual(mk.style_hash(a), mk.style_hash(mk.make_style("sand-relief", 6, "x")))

    def test_style_hash_is_the_shared_definition(self):
        import hashlib
        st = mk.make_style("archive-desk", 2)
        want = hashlib.sha256(json.dumps({"palette": st["palette"], "type": st["type"], "map": st["map"]}, sort_keys=True,
                                         separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()
        self.assertEqual(mk._local_style_hash(st), want)
        self.assertEqual(mk.style_hash(st), want)

    def test_every_family_keeps_ink_readable_and_has_the_schema(self):
        for fam in mk.FAMILIES:
            for seed in range(0, 8):
                st = mk.make_style(fam, seed)
                self.assertGreaterEqual(mk.contrast(st["palette"]["ink"], st["palette"]["ground"]), 4.5, (fam, seed))
                for role in ("subject", "counter", "accent"):
                    self.assertGreaterEqual(mk.contrast(st["palette"][role], st["palette"]["ground"]), 3.0, (fam, seed, role))
                for k in ("type", "palette", "map", "texture", "motion", "annotation", "photo", "sound"):
                    self.assertIn(k, st)
                for role in ("display", "editorial", "label", "hand", "mono"):
                    self.assertTrue(st["type"][role]["font"])
                self.assertIn(st["sound"]["palette"], ("paper", "digital-minimal", "silent"))

    def test_seed_varies_fonts_and_hues_inside_the_family(self):
        hashes = {mk.style_hash(mk.make_style("night-atlas", s)) for s in range(6)}
        self.assertEqual(len(hashes), 6)
        fonts = {mk.make_style("night-atlas", s)["type"]["display"]["font"] for s in range(12)}
        self.assertGreater(len(fonts), 1)
        for s in range(6):
            self.assertLess(mk.lum(mk.make_style("night-atlas", s)["palette"]["ground"]), 0.1)

    def test_families_differ_in_identity(self):
        self.assertEqual(mk.make_style("field-notebook")["motion"]["step"], 2)
        self.assertEqual(mk.make_style("clean-editorial")["annotation"]["style"], "clean")
        self.assertTrue(mk.make_style("night-atlas")["map"]["glow"])
        self.assertTrue(mk.make_style("sand-relief")["map"]["tiltShift"])
        self.assertEqual(mk.make_style("archive-desk")["photo"]["frame"], "print")
        self.assertEqual(mk.make_style("travel-journal")["photo"]["frame"], "polaroid")
        with self.assertRaises(mk.KitError):
            mk.make_style("nope")

    def test_style_history_refuses_the_previous_films_style(self):
        st = mk.make_style("night-atlas", 3, "Film A")
        mk.check_history(st)
        mk.record_history(st, "proj")
        line = json.loads(mk.history_path().read_text().splitlines()[-1])
        self.assertEqual(set(line), {"date", "project", "film", "family", "style_hash"})
        again = mk.make_style("night-atlas", 3, "Film B")
        with self.assertRaises(mk.KitError):
            mk.check_history(again)
        mk.check_history(again, allow_same=True)
        mk.check_history(mk.make_style("night-atlas", 4, "Film B"))
        mk.check_history(st)                                  # the same film re-running its own style is not "the previous film"

    def test_style_command_writes_the_file_and_refuses_a_repeat(self):
        out = WORK["tmp"] / "art.json"
        quiet = contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO())
        with quiet[0], quiet[1]:
            self.assertEqual(mk.main(["style", "--family", "clean-editorial", "--seed", "9", "--name", "Cmd One", "--out", str(out)]), 0)
            st = json.loads(out.read_text())
            self.assertEqual(st["family"], "clean-editorial")
            self.assertEqual(mk.main(["style", "--family", "clean-editorial", "--seed", "9", "--name", "Cmd Two", "--out", str(WORK["tmp"] / "b.json")]), 2)
            self.assertEqual(mk.main(["style", "--family", "clean-editorial", "--seed", "9", "--name", "Cmd Two", "--allow-same",
                                      "--out", str(WORK["tmp"] / "b.json")]), 0)


class GeodataTests(unittest.TestCase):
    def test_place_resolution(self):
        r = geodata.place("Limaria")
        self.assertEqual((r["lon"], r["lat"], r["country"]), (-77.0, -12.0, "Andoria"))
        self.assertEqual(geodata.place("cuzco-u")["ne_id"], 2)                       # ASCII name
        self.assertEqual(geodata.place("Cuzco-Ü")["ne_id"], 2)
        self.assertEqual(geodata.place("Santiago", "Boliland")["lon"], -65.0)       # country filter
        self.assertEqual(geodata.place("Portoverde")["ne_id"], 5)                         # one place is 10x the other
        with self.assertRaises(geodata.Ambiguous) as cm:
            geodata.place("Santiago")
        self.assertEqual(len(cm.exception.candidates), 2)
        with self.assertRaises(geodata.GeodataError):
            geodata.place("Atlantis")

    def test_country_lookup_and_aliases(self):
        self.assertEqual(geodata.country("andoria")["admin"], "Andoria")
        self.assertEqual(geodata.country("BOL")["admin"], "Boliland")
        with self.assertRaises(geodata.GeodataError):
            geodata.country("Nowhere")

    def test_place_cli_ambiguous_exit_code(self):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(geodata.main(["place", "Santiago"]), 3)
            self.assertEqual(geodata.main(["place", "Limaria", "--json"]), 0)

    def test_fetch_refuses_a_file_that_misses_its_pin(self):
        with tempfile.TemporaryDirectory() as td:
            Path(td, "ne_110m_admin_0_countries.geojson").write_text("{}")
            home = tempfile.mkdtemp(prefix="fe-geo-")
            prev = os.environ["FILM_EDITOR_HOME"]
            os.environ["FILM_EDITOR_HOME"] = home
            try:
                with self.assertRaises(geodata.GeodataError):
                    geodata.fetch(["countries_110m"], base_override="file://" + td, log=lambda *_: None)
                left = list((Path(home) / "geodata" / "raw").glob("*"))
                self.assertEqual(left, [], "a failed download leaves nothing behind")
            finally:
                os.environ["FILM_EDITOR_HOME"] = prev
                shutil.rmtree(home, ignore_errors=True)

    def test_status_lists_every_asset(self):
        keys = {r["key"] for r in geodata.status()}
        self.assertIn("relief_sr50", keys)
        self.assertEqual(len(keys), len(geodata.ASSETS))


class ContentRefusals(unittest.TestCase):
    def build(self, comp, content, size=(640, 360)):
        d = WORK["tmp"] / "scratch"
        d.mkdir(exist_ok=True)
        return mk.build(comp, mk.load_style(make_style()), content, size, 30, d)

    def test_route_map_refuses_places_without_coordinates(self):
        with self.assertRaises(mk.KitError) as cm:
            self.build("route_map", {"places": [{"name": "Atlantis"}, {"name": "Limaria"}]})
        self.assertIn("never invents", str(cm.exception))

    def test_route_map_refuses_an_ambiguous_place(self):
        with self.assertRaises(mk.KitError) as cm:
            self.build("route_map", {"places": [{"name": "Santiago"}, {"name": "Limaria"}]})
        self.assertIn("ambiguous", str(cm.exception))

    def test_actual_route_needs_points(self):
        with self.assertRaises(mk.KitError):
            self.build("route_map", {"places": [{"name": "Limaria"}, {"name": "Altoville"}], "route_kind": "actual"})

    def test_places_resolve_from_natural_earth_and_the_source_is_reported(self):
        k = self.build("route_map", {"places": [{"name": "Limaria"}, {"name": "Altoville", "lon": -66.0, "lat": -17.0}]})
        src = {p["name"]: p["source"] for p in k.meta["honesty"]["places"]}
        self.assertTrue(src["Limaria"].startswith("natural-earth"))
        self.assertEqual(src["Altoville"], "content")
        self.assertTrue(k.meta["honesty"]["symbolic_route"])

    def test_symbolic_route_is_dashed_and_marked_in_the_spec(self):
        k = self.build("route_map", {"places": [{"name": "Limaria"}, {"name": "Altoville"}], "route_kind": "symbolic"})
        routes = [r for L in k.spec()["layers"] for r in L.get("routes", [])]
        self.assertEqual(len(routes), 1)
        self.assertEqual(routes[0]["kind"], "symbolic")
        self.assertTrue(routes[0]["dash"])

    def test_unknown_names_and_bad_content_are_refused(self):
        with self.assertRaises(mk.KitError):
            mk.resolve_component("nope")
        with self.assertRaises(Exception):
            self.build("region_highlight", {"regions": ["Narnia"]})
        with self.assertRaises(mk.KitError):
            self.build("annotate", {"items": [{"kind": "squiggle", "at": [0.5, 0.5]}]})
        with self.assertRaises(mk.KitError):
            self.build("document", {"image": img("doc.png"), "focus_rect": [0.5, 0.5, 0.9, 0.9]})
        with self.assertRaises(mk.KitError):
            self.build("photo_card", {"image": "/no/such/file.jpg"})

    def test_every_component_has_a_schema_and_an_example(self):
        for name, comp in mk.COMPONENTS.items():
            self.assertTrue(comp["schema"] and comp["job"], name)
            content_for(name)
        self.assertEqual(mk.resolve_component("label"), "lower_third")
        self.assertEqual(mk.resolve_component("contact_sheet"), "photo_stack")

    def test_spec_text_is_sized_for_phone_legibility(self):
        for name in ("title", "lower_third", "chapter", "counter", "location"):
            k = self.build(name, content_for(name), (360, 640))
            for L in k.spec()["layers"]:
                if L["type"] == "text" and L.get("id", "").startswith(("title", "name", "place", "chapter-title", "count")):
                    self.assertGreaterEqual(L["size"], 54, (name, L["id"]))


# ====================================================================== rendering
@needs_render
class RenderTests(unittest.TestCase):
    def test_every_component_passes_the_strict_safe_area_check_in_both_orientations(self):
        for name in mk.COMPONENTS:
            for label, size in (("h", (640, 360)), ("v", (360, 640))):
                with self.subTest(component=name, orientation=label):
                    out = fresh(f"{name}_{label}")
                    r = render(name, content_for(name), out, size=size, spec_only=True)
                    spec = json.loads((out / "spec.json").read_text())
                    self.assertEqual(spec["size"], list(size))
                    self.assertGreater(spec["frames"], 30)
                    man = json.loads((out / "manifest.json").read_text())
                    self.assertEqual(man["component"], name)
                    self.assertEqual(man["kit_version"], mk.KIT_VERSION)
                    self.assertEqual(man["style"]["hash"], mk.style_hash(json.loads(make_style().read_text())))
                    self.assertTrue((out / "package.json").is_file())
                    self.assertFalse(list(out.glob("*.mov")))
                    self.assertAlmostEqual(r["duration_s"], spec["frames"] / spec["fps"], places=2)

    def test_every_family_renders_a_route_map_and_a_title(self):
        for fam in mk.FAMILIES:
            for name in ("route_map", "title", "photo_card"):
                with self.subTest(family=fam, component=name):
                    render(name, content_for(name), fresh(f"{fam}_{name}"), family=fam, spec_only=True)

    def test_cue_sheet_is_not_empty_where_it_should_not_be(self):
        out = fresh("cues_route")
        render("route_map", content_for("route_map"), out, spec_only=True)
        ev = json.loads((out / "cues.json").read_text())["events"]
        kinds = {e["event"] for e in ev}
        self.assertIn("marker", kinds)
        self.assertIn("draw-start", kinds)
        self.assertTrue(any(e["event"] == "draw-start" and e.get("route") == 0 and e.get("kind") == "symbolic" for e in ev))
        out = fresh("cues_photo")
        render("photo_card", content_for("photo_card"), out, spec_only=True)
        self.assertIn("land", {e["event"] for e in json.loads((out / "cues.json").read_text())["events"]})

    def test_reveal_order_is_base_highlight_markers_route_labels(self):
        out = fresh("order")
        render("route_map", content_for("route_map"), out, spec_only=True)
        tl = json.loads((out / "manifest.json").read_text())["timeline"]
        self.assertLess(tl["base"], tl["hi"])
        self.assertLess(tl["hi"], tl["markers"])
        self.assertLess(tl["markers"], tl["route"])
        self.assertLess(tl["route"] + tl["route_dur"], tl["labels"])
        self.assertGreaterEqual(tl["route_dur"], 2.5)
        self.assertLessEqual(tl["route_dur"], 6.0)

    def test_manifest_records_geodata_and_honesty(self):
        out = fresh("honest")
        render("route_map", content_for("route_map"), out, spec_only=True)
        man = json.loads((out / "manifest.json").read_text())
        self.assertTrue(man["geodata_sources"])
        self.assertIn("Natural Earth", man["attribution"])
        self.assertTrue(man["honesty"]["symbolic_route"])
        self.assertEqual({p["name"] for p in man["honesty"]["places"]}, {"Limaria", "Cuzco-Ü", "Altoville"})

    def test_movie_stills_preview_and_sfx(self):
        out = fresh("title_movie")
        r = render("title", {"text": "Limaria", "sub": "by night", "hold_s": 1.0}, out, size=(320, 180), sfx=True, seq_in=12.0, do_preview=True)
        mov = out / "title_movie.mov"
        self.assertTrue(mov.is_file() and mov.stat().st_size > 1000)
        pr = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name,width,height,r_frame_rate",
                             "-of", "csv=p=0", str(mov)], capture_output=True, text=True).stdout.strip()
        self.assertTrue(pr.startswith("prores,320,180,30/1"), pr)
        self.assertTrue((out / "preview.jpg").stat().st_size > 5000)
        self.assertTrue((out / "sfx.wav").is_file())
        pkg = json.loads((out / "package.json").read_text())
        self.assertEqual(pkg["graphics_layers"][0]["seq_in"], 12.0)
        self.assertEqual(pkg["audio"][0]["role"], "secondary sfx")
        self.assertAlmostEqual(pkg["graphics_layers"][0]["seq_out"] - 12.0, r["duration_s"], places=2)

    def test_render_refuses_a_non_empty_output_folder(self):
        out = fresh("twice")
        render("title", {"text": "Once"}, out, spec_only=True)
        with self.assertRaises(mk.KitError):
            render("title", {"text": "Twice"}, out, spec_only=True)

    def test_failed_render_leaves_no_half_written_folder(self):
        out = fresh("failed")
        with self.assertRaises(mk.KitError):
            render("route_map", {"places": [{"name": "Atlantis"}, {"name": "Limaria"}]}, out, spec_only=True)
        self.assertFalse(out.exists())

    def test_package_json_loads_through_native_build(self):
        out = fresh("pkg")
        render("lower_third", content_for("lower_third"), out, spec_only=True, seq_in=5.0)
        (out / "pkg.mov").write_bytes(b"")                   # spec-only wrote no movie; native_build only needs the file to exist
        plan = WORK["tmp"] / "plan.json"
        plan.write_text(json.dumps({"size": [1920, 1080], "fps": 30, "video": [], "audio": []}))
        _, fps, vids, _ = nb.load_plan(plan, [str(out / "package.json")], project=str(out))
        self.assertEqual(len(vids), 1)
        v = vids[0]
        self.assertEqual((v["kind"], v["role"], v["src"]), ("mov", "gfx", "pkg.mov"))
        self.assertAlmostEqual(v["t0"], 5.0, places=2)
        self.assertGreater(v["t1"], v["t0"])

    def test_map_window_movie_has_a_transparent_hole_where_the_window_is_open(self):
        out = fresh("window")
        render("map_window", {"map": content_for("map_window")["map"], "window": "circle", "window_rect": [0.2, 0.2, 0.6, 0.6],
                              "open_at_s": 6.0, "close_at_s": 9.0}, out, size=(320, 180))
        man = json.loads((out / "manifest.json").read_text())
        self.assertEqual(man["window"]["kind"], "circle")
        alpha_png = WORK["tmp"] / "alpha.png"

        def alpha_at(t, x, y):
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", str(t), "-i", str(out / "window.mov"), "-frames:v", "1", "-vf", "alphaextract",
                            str(alpha_png)], check=True, capture_output=True)
            raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(alpha_png), "-vf", f"crop=1:1:{x}:{y},format=gray", "-f", "rawvideo", "-"],
                                 capture_output=True, check=True).stdout
            return raw[0]
        mov = out / "window.mov"             # the movie is named after the folder
        self.assertTrue(mov.is_file())
        self.assertGreater(alpha_at(2.0, 160, 90), 240, "closed: opaque map")
        self.assertLess(alpha_at(8.0, 160, 90), 15, "open: the footage below shows through")
        self.assertGreater(alpha_at(8.0, 8, 8), 240, "the map stays around the window")
        self.assertGreater(alpha_at(man["duration_s"] - 0.2, 160, 90), 240, "closed again: the same framing")

    def test_no_writes_outside_the_output_folder_and_temp(self):
        cwd = Path(tempfile.mkdtemp(prefix="fe-kit-cwd-"))
        home = Path(os.environ["FILM_EDITOR_HOME"])

        def snap(root):
            return {str(p.relative_to(root)) for p in Path(root).rglob("*")}
        before_home = snap(home)
        prev = os.getcwd()
        try:
            os.chdir(cwd)
            out = cwd / "graphics" / "g_v01"
            out.parent.mkdir()
            render("photo_card", content_for("photo_card"), out, spec_only=True)
            self.assertEqual(snap(cwd), {str(p.relative_to(cwd)) for p in cwd.rglob("*") if out in p.parents or p == out or p == out.parent})
            self.assertEqual({p.name for p in out.parent.iterdir()}, {"g_v01"})
        finally:
            os.chdir(prev)
            shutil.rmtree(cwd, ignore_errors=True)
        new_in_home = snap(home) - before_home
        self.assertFalse([p for p in new_in_home if not p.startswith(("cache", "style-history"))], new_in_home)

    def test_originals_are_copied_not_referenced(self):
        out = fresh("assets")
        render("photo_card", content_for("photo_card"), out, spec_only=True)
        spec = json.loads((out / "spec.json").read_text())
        images = [L["image"] for L in spec["layers"] if L.get("image")]
        self.assertTrue(images and all(i.startswith("assets/") and (out / i).is_file() for i in images))
        self.assertNotIn(str(WORK["tmp"] / "img"), json.dumps(spec))

    def _text_contrast_over_bright(self, family, component, content, t, bg_hex="d8d2c4"):
        """Median luminance contrast of the text pixels against what the pool leaves of a bright facade (#d8d2c4)."""
        out = fresh(f"contrast_{family}_{component}")
        render(component, content, out, family=family, size=(640, 360), spec_only=True)
        spec = json.loads((out / "spec.json").read_text())
        pool_only = dict(spec, layers=[L for L in spec["layers"] if L["type"] != "text"])
        (out / "spec_pool.json").write_text(json.dumps(pool_only))
        frame = int(t * spec["fps"])
        bg = WORK["tmp"] / "bright.png"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=0x{bg_hex}:s=640x360", "-frames:v", "1", str(bg)], check=True)

        def comp(name):
            png = mk.render_still(out, name, frame, (640, 360), WORK["tmp"] / f"st_{family}_{component}_{name}")
            raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(bg), "-i", str(png), "-filter_complex", "[0][1]overlay,format=rgb24",
                                  "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
            return raw
        a, b = comp("spec.json"), comp("spec_pool.json")
        ratios = []
        for i in range(0, len(a), 3):
            pa, pb = a[i:i + 3], b[i:i + 3]
            if sum(abs(x - y) for x, y in zip(pa, pb)) < 200:
                continue
            la, lb = mk.lum("#%02x%02x%02x" % tuple(pa)), mk.lum("#%02x%02x%02x" % tuple(pb))
            ratios.append((max(la, lb) + 0.05) / (min(la, lb) + 0.05))
        self.assertGreater(len(ratios), 40, "glyph pixels found")
        ratios.sort()
        return ratios[len(ratios) // 2], out

    def test_ink_pool_makes_overlay_text_legible_over_a_bright_frame(self):
        cases = [("location", {"place": "Limaria", "date": "14 June 2019", "coord": [-77.0, -12.0]}, 5.5),
                 ("title", {"text": "The Long Way", "sub": "A journey in four crossings"}, 4.5),
                 ("lower_third", {"name": "Marta Quispe", "role": "Guide, Sacred Valley", "kind": "rule"}, 3.0),
                 ("date_ticker", {"items": [{"t": 0, "day": 7, "text": "Limaria"}], "duration_s": 6}, 3.0),
                 ("annotate", {"items": [{"kind": "arrow", "at": [0.6, 0.45], "text": "you are here", "hand": True}]}, 3.5)]
        for fam in ("night-atlas", "sand-relief"):
            for comp, content, t in cases:
                with self.subTest(family=fam, component=comp):
                    med, out = self._text_contrast_over_bright(fam, comp, content, t)
                    self.assertGreaterEqual(med, 4.5, f"{fam} {comp}: median text contrast {med:.1f}:1")
                    self.assertTrue(any(L.get("id", "").startswith("pool-") for L in json.loads((out / "spec.json").read_text())["layers"]))

    def test_scrim_false_removes_the_pool_and_opaque_cards_have_none(self):
        out = fresh("noscrim")
        render("title", {"text": "Bare", "scrim": False}, out, spec_only=True)
        self.assertFalse([L for L in json.loads((out / "spec.json").read_text())["layers"] if L.get("id", "").startswith("pool-")])
        out = fresh("opaque_title")
        render("title", {"text": "Card", "bg": "ground"}, out, spec_only=True)
        self.assertFalse([L for L in json.loads((out / "spec.json").read_text())["layers"] if L.get("id", "").startswith("pool-")])

    def test_scrim_is_a_feathered_rounded_rectangle_hugging_the_text(self):
        out = fresh("scrim_shape")
        render("title", {"text": "The Long Way", "sub": "A journey"}, out, family="sand-relief", spec_only=True)
        spec = json.loads((out / "spec.json").read_text())
        pools = [L for L in spec["layers"] if L.get("id", "").startswith("pool-")]
        self.assertEqual(len(pools), 1)
        P = pools[0]
        self.assertEqual(P["type"], "rect")
        self.assertLessEqual(P["effects"]["blur"], 30)
        self.assertLessEqual(max(k_["v"] for k_ in P["animate"]["opacity"]), 0.6)
        self.assertLess(P["rect"][2] * P["rect"][3], 0.3)                    # a block around the text, not a pool over the frame
        self.assertEqual(json.loads((out / "manifest.json").read_text())["honesty"] is not None, True)

    def test_ground_scrim_keeps_dark_type_legible_over_dark_footage(self):
        for fam in ("sand-relief", "clean-editorial"):
            with self.subTest(family=fam):
                med, out = self._text_contrast_over_bright(fam, "title", {"text": "The Long Way", "sub": "A journey in four crossings", "scrim": "ground"}, 4.5,
                                                           bg_hex="14181c")
                self.assertGreaterEqual(med, 4.5, f"{fam}: {med:.1f}:1")
                P = [L for L in json.loads((out / "spec.json").read_text())["layers"] if L.get("id", "").startswith("pool-")][0]
                self.assertGreater(mk.lum(P["color"]), 0.5)                   # ground-coloured, light

    def test_globe_zoom_honours_region_span_deg(self):
        for span in (7, 24):
            out = fresh(f"globe_span_{span}")
            render("globe_zoom", {"to": {"name": "Limaria", "lon": -77.0, "lat": -12.0}, "region_span_deg": span}, out, family="sand-relief", size=(1920, 1080), spec_only=True)
            spec = json.loads((out / "spec.json").read_text())
            base = [L for L in spec["layers"] if L.get("id", "").startswith("base")][0]
            zoom = base["view"][2]
            ppd = 1080 * zoom / 100.0
            visible = 1920 / (math.cos(math.radians(-12.0)) * ppd)
            self.assertAlmostEqual(visible, span, delta=span * 0.03, msg=f"asked {span} deg, frame shows {visible:.1f}")
        bad = fresh("globe_span_bad")
        with self.assertRaises(mk.KitError):
            render("globe_zoom", {"to": {"name": "Limaria", "lon": -77.0, "lat": -12.0}, "region_span_deg": 0.1}, bad, spec_only=True)

    def test_empty_highlight_means_no_country_fill_and_no_border_emphasis(self):
        for hl, expect_none in (([], True), (["Andoria"], False)):
            out = fresh(f"globe_hl_{len(hl)}")
            render("globe_zoom", {"to": {"name": "Limaria", "lon": -77.0, "lat": -12.0}, "highlight": hl}, out, spec_only=True)
            spec = json.loads((out / "spec.json").read_text())
            hi = [L for L in spec["layers"] if L.get("highlight")]
            globe = [L for L in spec["layers"] if L.get("projection") == "ortho"][0]
            if expect_none:
                self.assertFalse(hi)
                self.assertEqual(globe["stroke"], globe["fill"])
            else:
                self.assertTrue(hi)
                self.assertNotEqual(globe["stroke"], globe["fill"])

    def test_families_have_their_own_layout_and_motion_grammar(self):
        sts = {f: mk.make_style(f) for f in mk.FAMILIES}
        for key, n in (("title_reveal", 5), ("location_style", 4), ("stack_layout", 4), ("marker", 4), ("route_style", 4), ("camera", 3), ("title_align", 3)):
            self.assertGreaterEqual(len({s["kit"][key] for s in sts.values()}), n, key)
        self.assertEqual({s["annotation"]["style"] for s in sts.values()} >= {"pen", "clean", "marker"}, True)
        self.assertLess(sts["night-atlas"]["motion"]["tempo"], sts["travel-journal"]["motion"]["tempo"])
        self.assertGreater(sts["night-atlas"]["motion"]["hold"], 1.2)
        self.assertNotEqual(mk.make_style("night-atlas", 5)["kit"], mk.make_style("night-atlas", 6)["kit"])

    def test_photo_entrance_auto_rotates_by_card_index(self):
        st = mk.make_style("travel-journal")
        k = mk.K(st, 640, 360, opaque=True)
        modes = [mk.pick_entrance(k, {"from": "auto"}, "a.jpg", i) for i in range(5)]
        self.assertGreaterEqual(len(set(modes)), 3, modes)
        self.assertEqual(modes, [mk.pick_entrance(k, {}, "a.jpg", i) for i in range(5)])      # deterministic
        self.assertEqual(mk.pick_entrance(k, {"from": "slide"}, "a.jpg", 0), "slide")
        with self.assertRaises(mk.KitError):
            mk.pick_entrance(k, {"from": "teleport"}, "a.jpg", 0)

    def test_new_variants_render_and_pass_the_safe_check(self):
        cases = [("location", {"place": "Limaria", "date": "14 June 2019", "coord": [-77.0, -12.0], "style": s}) for s in ("block", "inline-rule", "plate", "stamp")]
        cases += [("photo_stack", {"images": [img("p1.jpg"), img("p2.jpg"), img("p3.jpg")], "layout": lay}) for lay in ("pile", "strip", "fan", "grid")]
        cases += [("photo_card", {"image": img("p1.jpg"), "caption": "x", "from": f}) for f in ("drop", "slide", "fade-up", "tape", "develop")]
        cases += [("route_map", {"places": [{"name": "Limaria"}, {"name": "Cuzco-Ü"}], "route_style": rs}) for rs in ("dashed", "solid", "solid-glow", "beads", "double")]
        cases += [("title", {"text": "The Long Way", "sub": "Four crossings", "ornament": o, "align": a}) for o, a in
                  (("bar", "left"), ("dots", "center"), ("scribble", "lower-left"), ("double", "left"))]
        for i, (comp, content) in enumerate(cases):
            with self.subTest(component=comp, content=str(content)[:60]):
                render(comp, content, fresh(f"variant_{i}"), family="clean-editorial", spec_only=True)

    def test_symbolic_route_is_never_a_solid_line(self):
        for rs in ("solid", "solid-glow", "double", "beads", "dashed"):
            out = fresh(f"sym_{rs}")
            render("route_map", {"places": [{"name": "Limaria"}, {"name": "Cuzco-Ü"}], "route_style": rs}, out, spec_only=True)
            routes = [r for L in json.loads((out / "spec.json").read_text())["layers"] for r in L.get("routes", [])]
            self.assertTrue(routes and all(r.get("dash") for r in routes), rs)

    def test_location_sub_lines_are_at_least_34_px(self):
        out = fresh("loc_sizes")
        render("location", content_for("location"), out, spec_only=True)
        sizes = [L["size"] for L in json.loads((out / "spec.json").read_text())["layers"] if L.get("id", "").startswith("meta")]
        self.assertTrue(sizes and min(sizes) >= 34, sizes)

    def test_photos_arrive_from_frame_zero_and_land_by_about_a_second(self):
        for name in ("photo_card", "photo_stack"):
            out = fresh(f"arrive_{name}")
            render(name, content_for(name), out, spec_only=True)
            spec = json.loads((out / "spec.json").read_text())
            first = [L for L in spec["layers"] if L["type"] == "photo"][0]
            keys = (first["animate"].get("cardY") or first["animate"].get("cardX") or first["animate"].get("cardScale"))
            self.assertEqual(keys[0]["f"], 0, name)
            self.assertLessEqual(keys[1]["f"] / spec["fps"], 0.8, name)        # keys[1]: landed (later keys are the exit)

    def test_pile_cards_are_big_and_overlap(self):
        for size, lo, hi in (((640, 360), 0.27, 0.37), ((360, 640), 0.54, 0.66)):
            for layout in ("stack", "scatter"):
                with self.subTest(size=size, layout=layout):
                    out = fresh(f"pile_{layout}_{size[0]}")
                    render("photo_stack", {"images": [img("p1.jpg"), img("p3.jpg"), img("p1.jpg")], "layout": layout}, out, size=size, spec_only=True)
                    cards = [L for L in json.loads((out / "spec.json").read_text())["layers"] if L["type"] == "photo"]
                    widths = [L["rect"][2] for L in cards]
                    self.assertTrue(all(lo <= w <= hi for w in widths), widths)
                    r = [L["rect"] for L in cards]
                    overlap = any(a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3] for i, a in enumerate(r) for b in r[i + 1:])
                    self.assertTrue(overlap)
        out = fresh("pile_focus")
        render("photo_stack", dict(content_for("photo_stack"), layout="scatter", focus=2), out, spec_only=True)
        spec = json.loads((out / "spec.json").read_text())
        foc = [L for L in spec["layers"] if L.get("id", "").startswith("focus")][0]
        w0 = foc["rect"][2]
        self.assertGreaterEqual(w0 * max(k["v"] for k in foc["animate"]["cardScale"]), 0.55)

    def test_long_text_never_clips_in_vertical(self):
        out = fresh("long_v")
        render("chapter", {"number": 12, "title": "An Extraordinarily Long Chapter Title That Keeps Going Past Any Sensible Line",
                           "sub": "and an equally long subtitle that has to wrap onto more lines than it would like to"}, out, size=(360, 640), spec_only=True)


if __name__ == "__main__":
    unittest.main(verbosity=1)
