#!/usr/bin/env python3
"""technique_search.py and creative_direction.py tests: card parsing and filters, init -> filled -> READY,
each gate failure, style-history refusal and its approval escape, record. Temp home and projects only."""
import contextlib
import importlib.util
import io
import json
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


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


TS = load("technique_search")
CD = load("creative_direction")

FILLED = """# Creative direction: Test

Film type: travel

## Intention
A walk through Cairo at dawn; the protagonist is the river.
## Story spine
Scale ladder from the world to one face.
## Visual identity
editing/art-direction.json, family "paper", because the film is tactile.
## Musical identity
Oud and low strings, 70-90 bpm, sparse.
- Never: stock cinematic risers.
## Sound strategy
Ambience led; silence before the last shot.
## Photography opportunities
none: no stills supplied
## Motion-graphics opportunities
none: titles only
## Geography
Maps: yes, MP1 says the route is the story.
## Historical context
none: personal film
## Editorial rhythm
Fast open, slow middle, held ending.
## Opening
Cold open on the river.
## Ending
Back to the river.
## Platforms
Horizontal master; a vertical cut later.
## Techniques chosen
- ST1: a cold open suits the material
- ED6: rhythm plan
## Techniques left out
- MP7: no globe, the film is one city
"""
ART = {"family": "paper", "palette": {"bg": "#111"}, "type": {"title": "Serif"}, "motion": {"ease": "out"}}


def run(mod, *argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = mod.main(list(argv))
        except SystemExit as e:
            code = e.code
    return code, out.getvalue()


class SearchTests(unittest.TestCase):
    def test_every_index_row_has_a_card(self):
        cards = TS.load_cards()
        self.assertGreaterEqual(len(cards), 50)
        for c in cards.values():
            self.assertTrue(c["text"].startswith(f"## {c['id']} · "), c["id"])
            self.assertTrue(c["tags"], c["id"])

    def test_filters(self):
        cards = TS.load_cards()
        both = {c["id"] for c in TS.search(cards, tags=["map", "travel"])}
        self.assertIn("MP5", both)
        self.assertNotIn("MP1", both)
        anyt = {c["id"] for c in TS.search(cards, tags=["map", "travel"], any_tags=True)}
        self.assertTrue(both < anyt)
        self.assertEqual([c["id"] for c in TS.search(cards, ids=["st1", "MP5"])], ["ST1", "MP5"])
        self.assertTrue(TS.search(cards, query="CALLBACK"))
        self.assertEqual(TS.search(cards, query="zzz-no-such-phrase"), [])

    def test_cli_output_and_exit_codes(self):
        code, out = run(TS, "--ids", "ST1")
        self.assertEqual(code, 0)
        self.assertIn("## ST1 · ", out)
        self.assertNotIn("## ST2", out)
        code, out = run(TS, "--tags", "map", "--brief")
        self.assertEqual((code, len(out.strip().splitlines()) > 3), (0, True))
        self.assertEqual(run(TS, "--query", "zzz-no-such-phrase")[0], 1)
        code, out = run(TS, "--list")
        self.assertIn("MP5", out)


class GateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cd-test-"))
        self.project = self.tmp / "Cairo"
        (self.project / "editing").mkdir(parents=True)
        self.direction = self.project / "editing" / "creative-direction.md"
        self.art = self.project / "editing" / "art-direction.json"
        self.history = Path(ENV["FILM_EDITOR_HOME"]) / "style-history.jsonl"
        self.history.unlink(missing_ok=True)
        self.catalogue = Path(ENV["FILM_EDITOR_HOME"]) / "identity-catalogue.jsonl"
        self.catalogue.unlink(missing_ok=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def fill(self, text=FILLED, art=ART):
        self.direction.write_text(text)
        if art is not None:
            self.art.write_text(json.dumps(art))

    def problems(self):
        return CD.check(self.project)[0]

    def test_init_writes_comments_and_refuses_overwrite(self):
        dest = CD.init(self.project, "travel", "no")
        text = dest.read_text()
        self.assertIn("<!-- menu, not a checklist:", text)
        self.assertNotIn("{{", text)
        for s in CD.SECTIONS:
            self.assertIn(f"## {s}", text)
        with self.assertRaises(SystemExit):
            CD.init(self.project, "travel")
        code, out = run(CD, "check", "--project", str(self.project))
        self.assertEqual(code, 2)
        self.assertIn("Intention", out)

    def test_filled_file_is_ready(self):
        self.fill()
        self.assertEqual(self.problems(), [])
        code, out = run(CD, "check", "--project", str(self.project))
        self.assertEqual((code, out.strip()), (0, "creative direction: READY"))
        code, out = run(CD, "check", "--project", str(self.project), "--json")
        self.assertTrue(json.loads(out)["ready"])

    def test_init_then_fill_in_place(self):
        dest = CD.init(self.project, "documentary", "yes")
        text = dest.read_text()
        for s in CD.SECTIONS:
            if s in ("Musical identity", "Techniques chosen", "Techniques left out"):
                continue
            text = text.replace(f"## {s}\n", f"## {s}\nnone: not needed\n", 1)
        text = text.replace("- Never:", "Oud, sparse.\n- Never: risers")
        text = text.replace("## Techniques chosen\n", "## Techniques chosen\n- ST1: cold open\n")
        text = text.rstrip() + "\n- MP7: one city only\n"
        dest.write_text(text)
        self.art.write_text(json.dumps(ART))
        self.assertEqual(self.problems(), [])

    def test_failures(self):
        cases = {
            "section missing: Ending": FILLED.replace("## Ending\nBack to the river.\n", ""),
            "section empty: Opening": FILLED.replace("Cold open on the river.\n", ""),
            'needs a non-empty "Never:"': FILLED.replace("- Never: stock cinematic risers.", "- Never:"),
            "XX9 is not in": FILLED.replace("- ED6: rhythm plan", "- XX9: invented"),
            "ED6 has no reason": FILLED.replace("- ED6: rhythm plan", "- ED6"),
            "Techniques left out: list at least one": FILLED.replace("- MP7: no globe, the film is one city", ""),
            "MP7 has no reason": FILLED.replace("- MP7: no globe, the film is one city", "- MP7"),
        }
        for needle, text in cases.items():
            self.fill(text)
            self.assertTrue(any(needle in p for p in self.problems()), (needle, self.problems()))

    def test_art_direction_checks(self):
        self.fill(art=None)
        self.assertTrue(any("art-direction.json is missing" in p for p in self.problems()))
        self.art.write_text("{nope")
        self.assertTrue(any("does not parse" in p for p in self.problems()))
        self.art.write_text(json.dumps({"family": "paper", "palette": {}}))
        self.assertTrue(any("lacks key(s): type, motion" in p for p in self.problems()))

    def test_style_hash_is_stable_and_ignores_other_keys(self):
        a = CD.style_hash(ART)
        self.assertEqual(a, CD.style_hash({**ART, "motion": {"ease": "in"}, "family": "x"}))
        self.assertNotEqual(a, CD.style_hash({**ART, "palette": {"bg": "#222"}}))
        self.assertNotEqual(a, CD.style_hash({**ART, "map": {"land": "#333"}}))

    def test_history_refusal_approval_and_record(self):
        self.fill()
        other = self.tmp / "Nile"
        (other / "editing").mkdir(parents=True)
        (other / "editing" / "art-direction.json").write_text(json.dumps(ART))
        CD.record(other, "Nile")
        entry = json.loads(self.history.read_text().splitlines()[-1])
        self.assertEqual((entry["film"], entry["family"], entry["style_hash"]), ("Nile", "paper", CD.style_hash(ART)))
        self.assertEqual(set(entry), {"date", "project", "film", "family", "style_hash"})
        self.assertTrue(any('same look as "Nile"' in p for p in self.problems()))
        self.fill(FILLED + "\nSame look as Nile: approved by director\n")
        self.assertEqual(self.problems(), [])
        # a different look, or the same project re-recorded, is no problem
        self.fill(art={**ART, "palette": {"bg": "#abc"}})
        self.assertEqual(self.problems(), [])
        self.fill()
        CD.record(self.project, "Cairo")
        self.history.write_text("\n".join(l for l in self.history.read_text().splitlines() if '"Nile"' not in l) + "\n")
        self.catalogue.write_text("\n".join(l for l in self.catalogue.read_text().splitlines() if '"Nile"' not in l) + "\n")
        self.assertEqual(self.problems(), [])

    def test_suggest_menu(self):
        for t in CD.FILM_TYPES:
            menu = CD.suggest(t)
            self.assertTrue(8 <= len(menu) <= 12, (t, len(menu)))
        ids = [i for i, _ in CD.suggest("travel", ["maps"])]
        self.assertTrue(any(i.startswith("MP") for i in ids))
        self.assertFalse(any(i.startswith("MP") for i in [i for i, _ in CD.suggest("family")]))
        code, out = run(CD, "suggest", "--film-type", "reel", "--has", "music")
        self.assertEqual(code, 0)
        self.assertIn("not a checklist", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
