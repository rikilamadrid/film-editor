#!/usr/bin/env python3
"""creative_identity.py tests: CIEDE2000, fingerprints from synthetic productions (art direction + render manifests),
exact / near / distinct verdicts, the recent-film window, photo push monotony and a shared push habit, per-facet
approved reuse, a read-only and idempotent backfill, suggestions distinct from history, and the integrations in
creative_direction.py (check, record) and creative_styles.py (suggest). Temp home and temp productions only."""
import contextlib
import copy
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fe_testkit import ModuleEnv  # noqa: E402

ENV = ModuleEnv.temp_home()
ENV.install(globals())
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import creative_identity as ci  # noqa: E402
import creative_direction as cd  # noqa: E402
import creative_styles as cs  # noqa: E402
import identity_pixels as ip  # noqa: E402
import motion_kit as mk  # noqa: E402

_spec = importlib.util.spec_from_file_location("cd_tests", ROOT / "tests" / "test_creative_direction.py")
FILLED = (lambda m: (_spec.loader.exec_module(m), m.FILLED)[1])(importlib.util.module_from_spec(_spec))


def quiet(*argv):
    with contextlib.redirect_stdout(io.StringIO()):
        return ci.main(list(argv))


def card(name, push=None, layout="single", entrance="drop", exit_="lift-away"):
    content = {"image": "a.jpg"} | ({"push": push} if push is not None else {})
    return {"component": "photo_card", "name": name, "content": content,
            "treatment": {"component": "photo_card", "layout": layout, "entrance": entrance, "exit": exit_,
                          "border": 20, "background": "paper"},
            "lifecycle": {"graphic": [{"layers": [{"id": "p", "enter": entrance, "exit": exit_}]}]}}


def title(name, enter="rise", exit_="drop"):
    return {"component": "title", "name": name, "content": {"text": "T"},
            "lifecycle": {"graphic": [{"layers": [{"id": "t", "enter": enter, "exit": exit_}]}]}}


def route(name, treatment):
    return {"component": "route_map", "name": name, "content": {}, "map_treatment": {"name": treatment}}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ci-test-"))
        ci.catalogue_path().unlink(missing_ok=True)
        (Path(ENV["FILM_EDITOR_HOME"]) / "style-history.jsonl").unlink(missing_ok=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def prod(self, name, art, mans=(), direction=None, root=None):
        p = (root or self.tmp) / name
        p.mkdir(parents=True, exist_ok=True)
        if art is not None:
            (p / "editing").mkdir(parents=True, exist_ok=True)
            (p / "editing" / "art-direction.json").write_text(json.dumps(art))
        for m in mans:
            (p / "graphics" / m["name"]).mkdir(parents=True, exist_ok=True)
            (p / "graphics" / m["name"] / "manifest.json").write_text(json.dumps(m))
        if direction is not None:
            (p / "editing").mkdir(parents=True, exist_ok=True)
            (p / "editing" / "creative-direction.md").write_text(direction)
        return p

    @staticmethod
    def archive(film="x"):
        return mk.make_style("archive-desk", film=film)


class Colour(unittest.TestCase):
    def test_ciede2000_matches_published_pairs(self):
        # Sharma, Wu and Dalal (2005), test pairs 1, 7 and 17
        self.assertAlmostEqual(ci.de2000((50, 2.6772, -79.7751), (50, 0, -82.7485)), 2.0425, places=3)
        self.assertAlmostEqual(ci.de2000((50, 0, 0), (50, -1, 2)), 2.3669, places=3)
        self.assertAlmostEqual(ci.de2000((50, 2.5, 0), (73, 25, -18)), 27.1492, places=3)
        self.assertEqual(ci.delta("#e6d8ba", "#E6D8BA"), 0.0)
        self.assertIsNone(ci.delta("#e6d8ba", "not a colour"))
        self.assertLess(ci.delta("#e6d8ba", "#e5d7b9"), 1.0)
        self.assertGreater(ci.delta("#e6d8ba", "#0a1520"), 50)


class Verdicts(Base):
    def test_exact_repeat_fails_with_evidence(self):
        art = self.archive()
        prev = self.prod("The Previous Film", art, [card("p1"), card("p2"), route("m1", "analogue-atlas")])
        ci.record(prev, "The Previous Film")
        cur = self.prod("Now", art, [card("p1"), route("m1", "analogue-atlas")])
        rep = ci.check(cur)
        self.assertFalse(rep["ok"])
        reps = {r["facet"] for r in rep["repeats"]}
        self.assertTrue({"ground", "palette", "typography", "motion", "titles", "maps"} <= reps, reps)
        g = rep["facets"]["ground"]
        self.assertIn("#e6d8ba paper 0.34", g["evidence"])
        self.assertIn("ΔE00 0.0", g["evidence"])
        self.assertIn("The Previous Film", g["evidence"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = ci.main(["check", "--project", str(cur)])
        self.assertEqual(code, 2)
        self.assertIn("REPEATS", out.getvalue())
        self.assertIn("try (ground)", out.getvalue())

    def test_near_repeat_by_delta_e(self):
        prev_art = self.archive()
        ci.record(self.prod("Prev", prev_art), "Prev")
        art = copy.deepcopy(prev_art)
        art["palette"]["ground"] = "#e3d6b6"                # a nudge no viewer separates
        art["type"]["display"]["font"] = "Didot"            # a new display face does not hide the paper
        art["kit"].update(title_reveal="hand", location_style="block", title_ornament="dots")
        self.assertNotEqual(cd.style_hash(art), cd.style_hash(prev_art))     # the exact-hash check would pass it
        rep = ci.check(self.prod("Now", art))
        g = rep["facets"]["ground"]
        self.assertEqual(g["verdict"], "repeat")
        self.assertLess(float(g["evidence"].split("ΔE00 ")[1].split(")")[0]), ci.GROUND_REPEAT)
        self.assertIn("ground", {r["facet"] for r in rep["repeats"]})
        self.assertNotIn("titles", {r["facet"] for r in rep["repeats"]})

    def test_close_ground_is_reported_not_failed(self):
        ci.record(self.prod("Prev", self.archive()), "Prev")
        art = mk.make_style("clean-editorial")              # cream ground, flat: related, not the same
        art["palette"]["ground"] = "#ecdcbb"
        rep = ci.check(self.prod("Now", art))
        self.assertIn(rep["facets"]["ground"]["verdict"], ("close", "distinct"))
        self.assertNotIn("ground", {r["facet"] for r in rep["repeats"]})

    def test_distinct_film_passes(self):
        ci.record(self.prod("Prev", self.archive(), [card("p1", 0.06), card("p2", 0.06)]), "Prev")
        night = mk.make_style("night-atlas")
        rep = ci.check(self.prod("Now", night, [card("p1", 0.09, layout="strip", entrance="slide", exit_="slide-back")]))
        self.assertTrue(rep["ok"], rep["repeats"])
        self.assertEqual(rep["facets"]["ground"]["verdict"], "distinct")
        self.assertEqual(rep["facets"]["palette"]["verdict"], "distinct")
        self.assertEqual(quiet("check", "--project", str(self.tmp / "Now")), 0)

    def test_window_only_recent_films_fail(self):
        ci.record(self.prod("Old", self.archive()), "Old")
        for i, fam in enumerate(["night-atlas", "sand-relief", "clean-editorial"]):
            ci.record(self.prod(f"F{i}", mk.make_style(fam)), f"F{i}")
        cur = self.prod("Now", self.archive())
        rep = ci.check(cur, window=3)
        self.assertTrue(rep["ok"])
        self.assertEqual(rep["facets"]["ground"]["film"], "Old")
        self.assertFalse(rep["facets"]["ground"]["recent"])
        self.assertFalse(ci.check(cur, window=5)["ok"])

    def test_record_replaces_the_same_film(self):
        p = self.prod("Film", self.archive())
        ci.record(p, "Film")
        ci.record(p, "Film")
        self.assertEqual([e["film"] for e in ci.load()], ["Film"])
        self.assertTrue(ci.check(p)["ok"])                  # never compared with itself


class Photos(Base):
    def test_same_push_on_every_card_is_monotony(self):
        art = mk.make_style("night-atlas")
        p = self.prod("Now", art, [card(f"p{i}") for i in range(4)] + [title("t1"), title("t2"), title("t3")])
        mono = ci.check(p)["monotony"]
        kinds = {m["kind"] for m in mono}
        self.assertIn("same-push", kinds)
        self.assertIn("repeated-treatment", kinds)
        self.assertIn("repeated-pair", kinds)
        self.assertTrue(any("photo push 6% on every card" in m["detail"] for m in mono))
        self.assertEqual(quiet("check", "--project", str(p)), 0)
        self.assertEqual(quiet("check", "--project", str(p), "--strict"), 2)
        varied = self.prod("Varied", art, [card("p1", 0.05, "single", "drop", "lift-away"), card("p2", 0.09, "strip", "slide", "slide-back"),
                                           card("p3", 0.07, "grid", "tape", "peel")])
        self.assertEqual(ci.check(varied)["monotony"], [])

    def test_push_habit_shared_by_previous_films_is_a_repeat(self):
        for i, fam in enumerate(["sand-relief", "clean-editorial"]):
            ci.record(self.prod(f"P{i}", mk.make_style(fam), [card("a", 0.06, "grid"), card("b", 0.06, "grid")]), f"P{i}")
        cur = self.prod("Now", mk.make_style("night-atlas"), [card("a", 0.06, "fan"), card("b", 0.06, "fan")])
        rep = ci.check(cur)
        f = rep["facets"]["photos"]
        self.assertEqual(f["verdict"], "repeat")
        self.assertIn("photo push 6% on every card as in 2 previous films", f["evidence"])
        self.assertIn("photos", {r["facet"] for r in rep["repeats"]})
        self.assertTrue(any("vary the push" in ln for ln in rep["suggestions"]["photos"]))


class Approval(Base):
    def test_per_facet_reuse_passes(self):
        prev_art = self.archive()
        ci.record(self.prod("Prev", prev_art), "Prev")
        art = copy.deepcopy(prev_art)
        art["palette"]["ground"] = "#e3d6b6"
        cur = self.prod("Now", art, direction="# x\n")
        rep = ci.check(cur)
        facets = sorted({r["facet"] for r in rep["repeats"]})
        self.assertTrue(facets)
        (cur / "editing" / "creative-direction.md").write_text(
            "# x\n" + "".join(f"Reuse {f} from Prev: the sequel keeps it on purpose\n" for f in facets[:-1]))
        self.assertEqual([r["facet"] for r in ci.check(cur)["repeats"]], facets[-1:])
        (cur / "editing" / "creative-direction.md").write_text(
            "# x\n" + "".join(f"Reuse {f} from Prev: the sequel keeps it on purpose\n" for f in facets))
        rep = ci.check(cur)
        self.assertTrue(rep["ok"], rep["repeats"])
        self.assertTrue(all(rep["facets"][f]["approved"] for f in facets))
        (cur / "editing" / "creative-direction.md").write_text("<!-- Reuse ground from Prev: a comment -->\n")
        self.assertFalse(ci.check(cur)["ok"])                       # a comment is not an approval
        (cur / "editing" / "creative-direction.md").write_text("Same look as Prev: approved by director\n")
        self.assertTrue(ci.check(cur)["ok"])                        # the whole-look approval covers every facet
        (cur / "editing" / "creative-direction.md").write_text("Reuse background from Prev: alias\n")
        self.assertTrue(ci.check(cur)["facets"]["ground"]["approved"])


class Backfill(Base):
    @staticmethod
    def snapshot(root):
        return sorted((str(p.relative_to(root)), p.stat().st_mtime_ns, p.stat().st_size if p.is_file() else -1)
                      for p in [root, *root.rglob("*")])

    def test_backfill_is_read_only_and_idempotent(self):
        roots = self.tmp / "roots"
        a = self.prod("Film A", self.archive(), [card("p1")], root=roots)
        self.prod("Film B", mk.make_style("night-atlas"), root=roots)
        bad = roots / "Broken"
        (bad / "editing").mkdir(parents=True)
        (bad / "editing" / "art-direction.json").write_text("{not json")
        (roots / "not-a-production").mkdir()
        os.utime(a / "editing" / "art-direction.json", (1700000000, 1700000000))
        before = self.snapshot(roots)
        res = ci.backfill([str(roots), str(self.tmp / "missing-root")])
        self.assertEqual(sorted(res["added"]), ["Film A", "Film B"])
        self.assertTrue(any("Broken" in n for n in res["notes"]))
        self.assertTrue(any("missing-root" in n for n in res["notes"]))
        self.assertEqual(self.snapshot(roots), before)              # nothing written in the scanned productions
        again = ci.backfill([str(roots)])
        self.assertEqual(again["added"], [])
        self.assertEqual(sorted(again["skipped"]), ["Film A", "Film B"])
        self.assertEqual(len(ci.load()), 2)
        self.assertEqual(self.snapshot(roots), before)
        self.assertEqual(ci.load()[0]["film"], "Film A")             # dated by its art direction: the older film first
        self.assertEqual(ci.load()[0]["date"], "2023-11-14")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(ci.main(["list"]), 0)
        self.assertIn("Film B", out.getvalue())

    def test_backfill_uses_the_productions_index_without_roots(self):
        p = self.prod("Indexed", self.archive(), root=self.tmp / "elsewhere")
        (Path(ENV["FILM_EDITOR_HOME"]) / "productions.json").write_text(json.dumps({"productions": {"k": {"path": str(p)}}}))
        try:
            res = ci.backfill()
        finally:
            (Path(ENV["FILM_EDITOR_HOME"]) / "productions.json").unlink()
        self.assertIn("Indexed", res["added"])


class Suggestions(Base):
    def test_suggestions_avoid_history(self):
        layouts = ["grid", "fan"]
        for i, fam in enumerate(["archive-desk", "sand-relief"]):
            st = mk.make_style(fam)
            st["map"]["treatment"] = "analogue-atlas"
            ci.record(self.prod(f"P{i}", st, [card("a", 0.06, layouts[i]), card("b", 0.06, layouts[i])]), f"P{i}")
        cur = self.prod("Now", self.archive(), [card("a", 0.06, "grid"), card("b", 0.06, "grid")])
        rep = ci.check(cur)
        hist = ci.load()
        cands = ci.palette_candidates(hist)
        self.assertTrue(cands)
        for c in cands:
            for e in hist:
                self.assertGreaterEqual(ci.delta(c["ground"], e["facets"]["ground"]["color"]), ci.GROUND_CLOSE)
        sug = rep["suggestions"]
        self.assertIn("ground", sug)
        photo = " ".join(sug["photos"])
        self.assertNotIn("grid", photo.split("not used recently:")[1].split("(")[0])
        self.assertNotIn("fan", photo.split("not used recently:")[1].split("(")[0])
        maps = " ".join(sug.get("maps", []))
        if maps:
            self.assertNotIn("analogue-atlas", maps)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(ci.main(["suggest", "--project", str(cur)]), 0)
        self.assertIn("ground:", out.getvalue())


class Integration(Base):
    def test_creative_direction_check_and_record(self):
        prev_art = self.archive()
        prev = self.prod("Prev", prev_art, direction=FILLED)
        cd.record(prev, "Prev")                                      # style history and identity catalogue
        self.assertEqual([e["film"] for e in ci.load()], ["Prev"])
        art = copy.deepcopy(prev_art)
        art["palette"]["ground"] = "#e3d6b6"
        cur = self.prod("Now", art, direction=FILLED)
        probs, info = cd.check(cur)
        ident = [p for p in probs if p.startswith("identity:")]
        self.assertTrue(any('ground repeats "Prev"' in p and "Reuse ground from Prev" in p and "try" in p for p in ident), ident)
        self.assertFalse(any("same look" in p for p in probs))      # the exact hash differs: only the identity catches it
        self.assertEqual(info["identity"]["ground"]["verdict"], "repeat")
        facets = [p.split(":")[1].split()[0] for p in ident]
        (cur / "editing" / "creative-direction.md").write_text(
            FILLED + "".join(f"Reuse {f} from Prev: a deliberate sequel\n" for f in facets))
        self.assertEqual(cd.check(cur)[0], [])

    def test_check_without_catalogue_is_unchanged(self):
        cur = self.prod("Now", self.archive(), direction=FILLED)
        probs, info = cd.check(cur)
        self.assertEqual(probs, [])
        self.assertNotIn("identity", info)
        self.assertFalse(ci.catalogue_path().exists())

    def test_creative_styles_suggest_down_ranks_recent_styles(self):
        styles = cs.load_all()
        base = cs.suggest(styles, "family", "nostalgic", limit=20, history=[])
        top = base[0]["id"]
        st = cs.compose(styles, top, film="Prev")
        ci.record(self.prod("Prev", st), "Prev")
        hist = ci.load()
        ranked = cs.suggest(styles, "family", "nostalgic", limit=20, history=hist)
        mine = next(r for r in ranked if r["id"] == top)
        self.assertLess(mine["score"], base[0]["score"])
        self.assertIn("a recent film used it", mine["why"])
        self.assertEqual(cs.suggest(styles, "family", "nostalgic", limit=20), ranked)   # None reads the catalogue
        used = cs.suggest(styles, "family", "nostalgic", limit=20, used=(top,), history=[])
        self.assertIn("a previous film already used it", next(r for r in used if r["id"] == top)["why"])


def media(path, ground, card="0x3a5a7a", box=(200, 70, 240, 220), noise=0, seconds=2.0, size="640x360"):
    """A synthetic ground with an inset card: a PNG still, or a short mpeg4 movie (.mp4 / .mov)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    x, y, w, h = box
    vf = f"color=c={ground}:s={size}" + (f":d={seconds}" if path.suffix != ".png" else "")
    vf += (f",noise=alls={noise}:allf=t" if noise else "") + f",drawbox=x={x}:y={y}:w={w}:h={h}:c={card}:t=fill"
    out = ["-frames:v", "1"] if path.suffix == ".png" else ["-c:v", "mpeg4", "-q:v", "3"]
    import subprocess
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", vf, *out, str(path)], check=True)
    return path


@unittest.skipUnless(ip.available(), "ffmpeg and ffprobe needed")
class Pixels(Base):
    def test_repeated_ground_across_films_via_pixels(self):
        a = self.prod("Earlier Film", None)
        media(a / "exports" / "Earlier Film_final.mp4", "0xe6d8ba", noise=8)
        ci.record(a, "Earlier Film")
        e = ci.load()[0]
        self.assertEqual(e["facets"]["pixels"]["source"], "pixels")
        self.assertFalse(e["declared"])
        b = self.prod("Now", None)                                   # built in AE / Photoshop: no manifest, no art direction
        media(b / "exports" / "Now_review_v03.mp4", "0xe4d7b8", box=(60, 40, 300, 260), noise=8)
        media(b / "graphics" / "ae" / "opening.png", "0xe4d7b8", card="0x8a5a3a")
        rep = ci.check(b)
        g = rep["facets"]["pixel_ground"]
        self.assertEqual(g["verdict"], "repeat", g)
        self.assertIn("pixels: ground", g["evidence"])
        self.assertIn("Earlier Film", g["evidence"])
        self.assertIn("pixel_ground", {r["facet"] for r in rep["repeats"]})
        self.assertIn("ground", rep["suggestions"])                  # pixel facets borrow the declared suggestions
        (b / "editing").mkdir()
        (b / "editing" / "creative-direction.md").write_text(
            "Reuse ground from Earlier Film: the same house, on purpose\nReuse palette from Earlier Film: same house\n")
        self.assertNotIn("pixel_ground", {r["facet"] for r in ci.check(b)["repeats"]})
        c = self.prod("Night", None)
        media(c / "exports" / "Night.mp4", "0x16324a", card="0xd08a3a")
        self.assertTrue(ci.check(c)["ok"])
        self.assertEqual(ci.check(c)["facets"]["pixel_ground"]["verdict"], "distinct")

    def test_in_film_repetition_from_pixels(self):
        p = self.prod("Now", None)
        for i in range(4):
            media(p / "graphics" / "ps" / f"card_{i}.png", "0xe6d8ba", card=["0x8a5a3a", "0x3a5a7a", "0x5a7a3a", "0x7a3a5a"][i])
        media(p / "graphics" / "studies" / "other.png", "0x1d3b2a", card="0xf0e0c0", box=(40, 40, 560, 120))
        mono = ci.check(p)["monotony"]
        hit = [m for m in mono if m["kind"] == "pixel-repetition"]
        self.assertTrue(hit, mono)
        self.assertIn("4 of 5 sampled graphics frames share ground", hit[0]["detail"])
        self.assertIn("inset photo card", hit[0]["detail"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = ci.main(["check", "--project", str(p), "--strict"])   # empty catalogue: in-film checks still run
        self.assertEqual(code, 2)
        self.assertIn("in-film checks only", out.getvalue())
        self.assertIn("pixel-repetition", out.getvalue())
        self.assertIn("MONOTONOUS", out.getvalue())

    def test_backfill_from_exports_only_and_cache(self):
        roots = self.tmp / "roots"
        old = roots / "Old Film"
        media(old / "exports" / "Old Film_final.mov", "0xe6d8ba")
        media(old / "exports" / "Old Film_vertical.mp4", "0xe6d8ba", box=(60, 200, 240, 300), size="360x640")
        media(old / "exports" / "Old Film_v01_superseded.mp4", "0x000000")
        os.utime(old / "exports" / "Old Film_v01_superseded.mp4", (1600000000, 1600000000))
        (roots / "empty").mkdir()
        before = Backfill.snapshot(roots)
        res = ci.backfill([str(roots)])
        self.assertEqual(res["added"], ["Old Film"])
        self.assertEqual(Backfill.snapshot(roots), before)            # read-only
        e = ci.load()[0]
        px = e["facets"]["pixels"]
        self.assertEqual(sorted(px["exports"]), ["Old Film_final.mov", "Old Film_vertical.mp4"])  # newest per orientation
        self.assertLessEqual(px["frames"], ip.MAX_FRAMES)
        self.assertLess(ci.delta(px["grounds"][0]["color"], "#e6d8ba"), 2.0)
        self.assertTrue(list(ip.cache_dir().glob("*.json")))
        self.assertEqual(ci.backfill([str(roots)])["added"], [])
        real = ip.grab
        ip.grab = lambda *a, **k: (_ for _ in ()).throw(AssertionError("decoded again despite the cache"))
        try:
            self.assertEqual(ip.film_pixels(old)["grounds"], px["grounds"])
        finally:
            ip.grab = real

    def test_black_letterbox_is_not_a_ground(self):
        p = self.prod("Footage", None)
        media(p / "exports" / "Footage.mp4", "0x000000", card="0x808060", box=(0, 45, 640, 270))
        px = ip.film_pixels(p)
        self.assertEqual(px["grounds"], [])
        self.assertIsNone(px["repetition"])


class EmptyCatalogue(Base):
    def test_strict_check_runs_in_film_checks_without_history_or_art_direction(self):
        p = self.prod("Now", None, [card(f"p{i}") for i in range(4)])
        self.assertFalse(ci.catalogue_path().exists())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = ci.main(["check", "--project", str(p), "--strict", "--no-pixels"])
        self.assertEqual(code, 2, out.getvalue())
        self.assertIn("repeated-treatment", out.getvalue())
        self.assertIn("same-push", out.getvalue())
        self.assertEqual(quiet("check", "--project", str(p), "--no-pixels"), 0)


class ReviewFixes(Base):
    def two_identical(self):
        art = self.archive()
        ci.record(self.prod("FilmA", art), "FilmA")
        ci.record(self.prod("FilmB", art), "FilmB")
        return art

    def test_approving_one_film_does_not_hide_a_repeat_of_another(self):
        art = self.two_identical()
        cur = self.prod("Now", art, direction="# x\n")
        facets = sorted({r["facet"] for r in ci.check(cur)["repeats"]})
        self.assertTrue(facets)
        (cur / "editing" / "creative-direction.md").write_text(
            "".join(f"Reuse {f} from FilmA: on purpose\n" for f in facets))
        rep = ci.check(cur)
        self.assertFalse(rep["ok"], "FilmB still repeats, unapproved")
        self.assertEqual({r["film"] for r in rep["repeats"]}, {"FilmB"})
        (cur / "editing" / "creative-direction.md").write_text(
            "".join(f"- Reuse {f} from FilmA: x\n- Reuse {f} from FilmB: x\n" for f in facets))
        self.assertTrue(ci.check(cur)["ok"])

    def test_push_habit_needs_every_film_approved(self):
        for i, fam in enumerate(["sand-relief", "clean-editorial"]):
            ci.record(self.prod(f"P{i}", mk.make_style(fam), [card("a", 0.06, "grid"), card("b", 0.06, "grid")]), f"P{i}")
        cur = self.prod("Now", mk.make_style("night-atlas"), [card("a", 0.06, "fan"), card("b", 0.06, "fan")],
                        direction="Reuse photos from P0: x\n")
        self.assertIn("photos", {r["facet"] for r in ci.check(cur)["repeats"]})
        (cur / "editing" / "creative-direction.md").write_text("Reuse photos from P0: x\nReuse photos from P1: x\n")
        self.assertNotIn("photos", {r["facet"] for r in ci.check(cur)["repeats"]})

    def test_override_must_start_a_line_and_not_be_negated(self):
        art = self.two_identical()
        cur = self.prod("Now", art)
        facets = sorted({r["facet"] for r in ci.check(cur)["repeats"]})
        for text in ("We will not Reuse ground from FilmA: on purpose\n", "Never reuse ground from FilmA: no\n",
                     "see: Reuse ground from FilmA: x\n", "Reuse ground from FilmA:\n"):
            (cur / "editing").mkdir(exist_ok=True)
            (cur / "editing" / "creative-direction.md").write_text(text)
            self.assertNotIn(("ground", "filma"), ci.approvals(cur, ["FilmA"]), text)
        (cur / "editing" / "creative-direction.md").write_text("  * Reuse ground from FilmA: bullet\n")
        self.assertIn(("ground", "filma"), ci.approvals(cur, ["FilmA"]))
        (cur / "editing" / "creative-direction.md").write_text("Not approved. Same look as FilmA: approved by director\n")
        self.assertEqual(ci.approvals(cur, ["FilmA"]), set())
        self.assertTrue(facets)

    def test_film_names_with_colons_stay_whole(self):
        ci.record(self.prod("Cairo", self.archive()), "Cairo: Part 2")
        cur = self.prod("Now", self.archive(), direction="")
        facets = sorted({r["facet"] for r in ci.check(cur)["repeats"]})
        (cur / "editing" / "creative-direction.md").write_text(
            "".join(f"Reuse {f} from Cairo: Part 2: sequel\n" for f in facets))
        self.assertTrue(ci.check(cur)["ok"], ci.check(cur)["repeats"])
        self.assertIn(("ground", "cairo: part 2"), ci.approvals(cur, ["Cairo: Part 2", "Cairo"]))
        self.assertNotIn(("ground", "cairo"), ci.approvals(cur, ["Cairo: Part 2", "Cairo"]))

    def test_renamed_and_moved_production_does_not_repeat_itself(self):
        art = dict(self.archive(), production_id="prod-123")
        old = self.prod("Old Name", art)
        ci.record(old, "Old Name")
        other = self.prod("Elsewhere", dict(self.archive(), production_id="prod-999"))
        ci.record(other, "Other")
        moved = self.prod("Moved", art, root=self.tmp / "new-root")
        ci.record(moved, "New Name")
        self.assertEqual(sorted(e["film"] for e in ci.load()), ["New Name", "Other"])
        rep = ci.check(moved, film="Third Name")
        self.assertNotIn("New Name", rep["compared"])
        self.assertIn("Other", rep["compared"])
        legacy = {"film": "Old", "project": "/nowhere", "facets": {"ground": {}}}
        self.assertTrue(ci._same(legacy, "old", None, "prod-1"))        # an old line without an id: by name
        self.assertFalse(ci._same(dict(legacy, production_id="x"), "old", None, "prod-1"))

    def test_catalogue_writes_are_locked_and_atomic(self):
        import threading
        import time
        real_load = ci.load

        def slow():
            out = real_load()
            time.sleep(0.03)
            return out
        ci.load = slow
        try:
            ps = [self.prod(f"C{i}", mk.make_style("night-atlas")) for i in range(6)]
            ts = [threading.Thread(target=ci.record, args=(p, p.name)) for p in ps]
            [t.start() for t in ts]
            [t.join() for t in ts]
        finally:
            ci.load = real_load
        self.assertEqual(sorted(e["film"] for e in ci.load()), sorted(p.name for p in ps))
        self.assertTrue(ci.catalogue_path().with_name(ci.CATALOGUE + ".lock").exists())
        self.assertEqual([p.name for p in ci.catalogue_path().parent.iterdir() if p.name.endswith(".tmp")], [])
        used = []
        real_replace = os.replace
        os.replace = lambda a, b: (used.append(Path(a).name), real_replace(a, b))[1]
        try:
            ci._write([])
        finally:
            os.replace = real_replace
        self.assertNotEqual(used, [ci.CATALOGUE + ".tmp"])

    def test_unreadable_media_is_skipped_and_walk_cap_stops_everything(self):
        p = self.prod("Now", self.archive())
        (p / "exports").mkdir()
        os.symlink(p / "missing.mp4", p / "exports" / "dangling.mp4")
        self.assertEqual(ip.frames_of(p / "exports" / "dangling.mp4", 1, "export"), [])
        self.assertEqual(ip.exports(p), [])
        orig = ip.available
        ip.available = lambda: True
        try:
            self.assertIsNone(ip.film_pixels(p))
        finally:
            ip.available = orig
        old = ip.WALK_CAP
        ip.WALK_CAP = 3
        try:
            for d in ("a", "b", "c"):
                for i in range(4):
                    (p / "graphics" / d).mkdir(parents=True, exist_ok=True)
                    (p / "graphics" / d / f"f{i}.png").write_bytes(b"x")
            self.assertEqual(len(ip.graphics_files(p)), 3)
        finally:
            ip.WALK_CAP = old

    def test_media_timeout_is_a_reported_problem_and_record_is_atomic(self):
        import subprocess
        p = self.prod("Now", self.archive(), direction=FILLED)
        (p / "exports").mkdir()
        (p / "exports" / "Now.mp4").write_bytes(b"not a movie")
        ci.record(self.prod("Prev", mk.make_style("night-atlas")), "Prev")
        seen = {}

        def hang(cmd, **kw):
            seen["timeout"] = kw.get("timeout")
            raise subprocess.TimeoutExpired(cmd, kw.get("timeout") or 0)
        real_run, real_av = ip.subprocess.run, ip.available
        ip.subprocess.run, ip.available = hang, lambda: True
        try:
            probs, _ = cd.check(p)
            before = ci.catalogue_path().read_text()
            hist = Path(ENV["FILM_EDITOR_HOME"]) / "style-history.jsonl"
            with self.assertRaises(ip.MediaTimeout):
                cd.record(p, "Now")
        finally:
            ip.subprocess.run, ip.available = real_run, real_av
        self.assertTrue(seen["timeout"])
        self.assertTrue(any(x.startswith("identity: could not read") and "timed out" in x for x in probs), probs)
        self.assertFalse(hist.exists(), "style history must not be appended when the identity record fails")
        self.assertEqual(ci.catalogue_path().read_text(), before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
