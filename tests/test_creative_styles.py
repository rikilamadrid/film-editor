#!/usr/bin/env python3
"""Style library tests: every style is complete and licence-clean, suggestions follow the film, composition produces a
valid art direction the kit and the creative-direction gate accept, borrowing changes only the borrowed facet, and
style frames render on macOS (skipped elsewhere)."""
import copy
import json
import os
import platform
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import creative_styles as cs  # noqa: E402
import motion_kit as mk  # noqa: E402

_HOME = None


def setUpModule():
    global _HOME
    _HOME = os.environ.get("FILM_EDITOR_HOME")
    os.environ["FILM_EDITOR_HOME"] = tempfile.mkdtemp()      # the style history must never touch the real one


def tearDownModule():
    if _HOME is None:
        os.environ.pop("FILM_EDITOR_HOME", None)
    else:
        os.environ["FILM_EDITOR_HOME"] = _HOME

CAN_RENDER = platform.system() == "Darwin" and bool(shutil.which("swiftc")) and bool(shutil.which("ffmpeg"))


class Library(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.styles = cs.load_all()

    def test_every_style_is_valid(self):
        self.assertEqual(cs.check(self.styles), [])
        self.assertGreaterEqual(len(self.styles), 3)

    def test_no_restricted_provenance(self):
        for s in self.styles.values():
            self.assertIn(s["provenance"]["kind"], ("original", "adapted-mit"), s["id"])
            if s["provenance"]["kind"] == "adapted-mit":
                self.assertEqual(s["provenance"]["commit"], "8814b84")        # the last all-MIT upstream version
                self.assertIn(s["id"], (ROOT / "LICENSES" / "THIRD-PARTY.md").read_text())

    def test_check_catches_problems(self):
        styles = copy.deepcopy(self.styles)
        sid = next(iter(styles))
        styles[sid]["provenance"] = {"kind": "cc-by-nc"}
        styles[sid]["palette"]["sets"][0]["ink"] = styles[sid]["palette"]["sets"][0]["ground"]
        probs = cs.check(styles)
        self.assertTrue(any("no CC BY-NC" in p for p in probs))
        self.assertTrue(any("4.5:1" in p for p in probs))


class Suggest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.styles = cs.load_all()

    def test_film_and_tone_drive_the_menu(self):
        fam = cs.suggest(self.styles, "family", "nostalgic", "memory", ["archive", "photos"], limit=3)
        self.assertEqual(fam[0]["id"], "archive-light-table")
        energetic = cs.suggest(self.styles, "music", "energetic", "rhythm", ["footage"], limit=3)
        self.assertEqual(energetic[0]["id"], "swiss-motion")

    def test_needs_and_reuse_lower_rank(self):
        no_archive = {x["id"]: x["score"] for x in cs.suggest(self.styles, "family", "nostalgic", "memory", [], limit=9)}
        with_archive = {x["id"]: x["score"] for x in cs.suggest(self.styles, "family", "nostalgic", "memory", ["archive"], limit=9)}
        self.assertLess(no_archive["archive-light-table"], with_archive["archive-light-table"])
        used = {x["id"]: x["score"] for x in cs.suggest(self.styles, "family", "nostalgic", "memory", ["archive"], limit=9,
                                                       used=["archive-light-table"])}
        self.assertLess(used["archive-light-table"], with_archive["archive-light-table"])


class Compose(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.styles = cs.load_all()

    def test_compose_is_a_kit_style(self):
        for sid in self.styles:
            st = cs.compose(self.styles, sid)
            for key in ("family", "palette", "type", "motion"):
                self.assertIn(key, st)
            self.assertEqual(st["style"]["id"], sid)
            self.assertGreaterEqual(mk.contrast(st["palette"]["ink"], st["palette"]["ground"]), 4.5)
            k = mk.build("title", st, {"text": "A title", "sub": "a subtitle", "bg": "ground"}, (1920, 1080), 30,
                         tempfile.mkdtemp())
            self.assertTrue(k.spec()["layers"])

    def test_borrowing_changes_only_that_facet(self):
        base = cs.compose(self.styles, "swiss-motion")
        mixed = cs.compose(self.styles, "swiss-motion", {"texture": "risograph"})
        self.assertNotEqual(base["texture"], mixed["texture"])
        self.assertEqual(base["type"], mixed["type"])
        self.assertEqual(base["palette"], mixed["palette"])
        self.assertEqual(mixed["style"]["borrowed"], {"texture": "risograph"})
        self.assertEqual(len(mixed["style"]["provenance"]), 2)

    def test_borrowing_motion_carries_its_tone(self):
        mixed = cs.compose(self.styles, "swiss-motion", {"motion": "archive-light-table"})
        self.assertEqual(mixed["motion"]["tone"], "calm")

    def test_unknown_facet_or_style_refused(self):
        with self.assertRaises(cs.StyleError):
            cs.compose(self.styles, "swiss-motion", {"smell": "risograph"})
        with self.assertRaises(cs.StyleError):
            cs.compose(self.styles, "nope")

    def test_creative_direction_accepts_the_art_direction(self):
        import creative_direction as cd
        st = cs.compose(self.styles, "archive-light-table")
        self.assertTrue(all(k in st for k in cd.ART_KEYS))

    def test_cli_compose_writes_file(self):
        out = Path(tempfile.mkdtemp()) / "editing" / "art-direction.json"
        rc = cs.main(["compose", "--style", "risograph", "--borrow", "typography=swiss-motion", "--out", str(out),
                      "--allow-same"])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out.read_text())["style"]["borrowed"], {"typography": "swiss-motion"})


@unittest.skipUnless(CAN_RENDER, "style frames need macOS with swiftc and ffmpeg")
class Frames(unittest.TestCase):
    def test_style_frames_render(self):
        out = Path(tempfile.mkdtemp())
        res = cs.frames(cs.load_all(), "swiss-motion", out)
        self.assertEqual(len(res["stills"]), len(cs.FRAME_SET))
        self.assertTrue(Path(res["sheet"]).stat().st_size > 10000)

    def test_vertical_frames_render(self):
        out = Path(tempfile.mkdtemp())
        res = cs.frames(cs.load_all(), "archive-light-table", out, vertical=True)
        self.assertTrue(Path(res["sheet"]).is_file())


if __name__ == "__main__":
    unittest.main()
