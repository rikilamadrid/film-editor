#!/usr/bin/env python3
"""Creative brief compliance on synthetic briefs, plans and source inventories. No quotas: every case compares a plan
with its own brief and with what its sources can supply.

    python3 tests/test_brief_check.py
"""
import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
import brief_check as bc  # noqa: E402

INVENTORY = {"sources": [
    {"src": "surf.mp4", "kind": "video", "seconds": 120, "has_audio": True, "chapter": "ch2", "experience": "surf", "people": ["Leo"], "place": "Nazare"},
    {"src": "hike.mp4", "kind": "video", "seconds": 90, "has_audio": True, "chapter": "ch3", "experience": "hike", "people": ["Leo", "Mia"], "place": "Sintra", "highlight": True},
    {"src": "p1.jpg", "kind": "photo", "seconds": 5, "chapter": "ch1", "experience": "arrival", "people": ["Mia"], "place": "Lisbon"},
    {"src": "p2.jpg", "kind": "photo", "seconds": 5, "chapter": "ch2", "experience": "surf"},
]}
BRIEF = {"chapters": [{"id": "ch1", "title": "Arrival"}, {"id": "ch2", "title": "Waves"}, {"id": "ch3", "title": "Hills"}],
         "protagonists": [{"name": "Leo", "confirmed_by": "Director"}, {"name": "Mia", "confirmed_by": "Director"}],
         "experiences": {"include": [{"id": "surf"}, {"id": "hike"}], "exclude": ["casino"]},
         "media_types": {"required": ["video", "photo", "ambient"]}, "moving_footage": True,
         "geography": [{"place": "Nazare", "via": "map"}, {"place": "Lisbon"}],
         "authentic_audio": "required", "variation": {"axes": ["transition"], "max_run": 2},
         "features": [{"id": "animated-map"}, {"id": "sound-design"}, {"id": "motion-graphics"}]}


def good_plan():
    v = [dict(kind="img", id="a", src="p1.jpg", t0=0, t1=3, chapter="ch1", experience="arrival", people=["Mia"], place="Lisbon", transition="cut"),
         dict(kind="clip", id="b", src="surf.mp4", t0=3, t1=9, chapter="ch2", experience="surf", people=["Leo"], place="Nazare", transition="dissolve"),
         dict(kind="clip", id="c", src="hike.mp4", t0=9, t1=15, chapter="ch3", experience="hike", people=["Leo", "Mia"], place="Sintra", transition="cut"),
         dict(kind="mov", id="m", src="map.mov", t0=3, t1=6, role="map", place="Nazare", features=["animated-map"]),
         dict(kind="img", id="t", src="title.png", t0=0, t1=2, role="title")]
    a = [dict(src="surf.mp4", role="ambient", t0=3, t1=9), dict(src="whoosh.wav", role="sfx", t0=2.5, t1=3)]
    return dict(video=v, audio=a)


def codes(brief=BRIEF, plan=None, inv=INVENTORY, severity=None):
    rep = bc.check(copy.deepcopy(brief), plan if plan is not None else good_plan(), inv)
    return sorted(x["code"] for x in rep["findings"] if severity in (None, x["severity"])), rep


class Compliance(unittest.TestCase):
    def test_a_plan_that_meets_its_brief_passes(self):
        got, rep = codes(severity="fail")
        self.assertEqual(got, [], rep["findings"])
        self.assertTrue(rep["ok"])

    def test_a_missing_chapter_and_a_missing_adventure_are_named_with_what_the_sources_hold(self):
        plan = good_plan()
        plan["video"] = [i for i in plan["video"] if i.get("chapter") != "ch3"]
        got, rep = codes(plan=plan)
        self.assertIn("chapter-missing", got)
        self.assertIn("experience-missing", got)
        msg = next(x["message"] for x in rep["findings"] if x["code"] == "experience-missing")
        self.assertIn("1 file(s)", msg)

    def test_an_adventure_without_source_material_is_a_director_decision_not_an_edit_failure(self):
        brief = dict(BRIEF, experiences={"include": [{"id": "diving"}], "exclude": []})
        got, _ = codes(brief=brief)
        self.assertIn("experience-no-sources", got)
        self.assertNotIn("experience-missing", got)

    def test_excluded_experiences_and_unrequested_highlights(self):
        plan = good_plan()
        plan["video"][0]["experience"] = "casino"
        self.assertIn("experience-excluded-present", codes(plan=plan)[0])
        plan = good_plan()
        plan["video"] = [i for i in plan["video"] if i.get("experience") != "hike"]
        brief = dict(BRIEF, experiences={"include": [], "exclude": []})
        self.assertIn("highlight-unused", codes(brief=brief, plan=plan)[0])

    def test_protagonists_must_appear_and_their_reference_must_be_confirmed(self):
        plan = good_plan()
        for i in plan["video"]:
            i["people"] = [p for p in i.get("people", []) if p != "Mia"]
        self.assertIn("protagonist-missing", codes(plan=plan)[0])
        brief = copy.deepcopy(BRIEF)
        brief["protagonists"][1]["confirmed_by"] = ""
        got, rep = codes(brief=brief)
        self.assertIn("participant-unconfirmed", got)
        self.assertFalse(rep["ok"])

    def test_required_media_types(self):
        plan = good_plan()
        plan["audio"] = [a for a in plan["audio"] if a["role"] != "ambient"]
        self.assertEqual([c for c in codes(plan=plan)[0] if c.startswith("media")], ["media-type-missing"])

    def test_footage_that_exists_but_is_replaced_by_photographs(self):
        plan = good_plan()
        plan["video"][1]["kind"] = "img"                      # the surf footage becomes a photograph
        plan["video"][1]["src"] = "p2.jpg"
        got, _ = codes(plan=plan)
        self.assertIn("moving-footage-unused", got)

    def test_static_dependence_is_relative_to_what_the_sources_hold(self):
        plan = good_plan()
        for i in plan["video"]:
            if i["kind"] == "clip":
                i["kind"], i["src"] = "img", "p2.jpg"
        self.assertIn("static-dependence", codes(plan=plan)[0])
        photo_only = {"sources": [s for s in INVENTORY["sources"] if s["kind"] == "photo"]}
        brief = dict(BRIEF, media_types={}, authentic_audio=None, features=[], geography=[])
        self.assertNotIn("static-dependence", codes(brief=brief, plan=plan, inv=photo_only)[0],
                         "a film made of stills is not criticised when stills are all there is")

    def test_variation_uses_the_briefs_own_tolerance(self):
        plan = good_plan()
        for i in plan["video"]:
            i["transition"] = "cut"
        got, _ = codes(plan=plan)
        self.assertIn("variation-low", got)
        brief = dict(BRIEF, variation={"axes": ["transition"]})
        self.assertNotIn("variation-low", codes(brief=brief, plan=plan)[0], "no tolerance in the brief: no quota invented")

    def test_geography_present_and_mapped(self):
        plan = good_plan()
        plan["video"] = [i for i in plan["video"] if i.get("role") != "map"]
        self.assertIn("geography-not-mapped", codes(plan=plan)[0])
        for i in plan["video"]:
            i.pop("place", None)
        self.assertIn("geography-missing", codes(plan=plan)[0])

    def test_authentic_audio_available_unused_claimed_or_unavailable(self):
        plan = good_plan()
        plan["audio"] = [a for a in plan["audio"] if a["role"] != "ambient"]
        plan["audio"].append(dict(src="song.wav", role="music", t0=0, t1=15))
        self.assertIn("authentic-audio-unused", codes(plan=plan)[0])
        inv = copy.deepcopy(INVENTORY)
        for s in inv["sources"]:
            s["has_audio"] = False
        got, rep = codes(inv=inv)
        self.assertIn("authentic-audio-unavailable", got)
        self.assertIn("authentic-audio-claimed", got)
        self.assertFalse(rep["ok"], "required authentic sound that does not exist must be said, not papered over")

    def test_requested_features_need_evidence_in_the_plan(self):
        plan = good_plan()
        plan["video"] = [i for i in plan["video"] if i.get("role") not in ("map", "title")]
        plan["audio"] = [a for a in plan["audio"] if a["role"] == "ambient"]
        self.assertEqual([c for c in codes(plan=plan)[0] if c == "feature-missing"] * 1, ["feature-missing"] * 3)
        brief = dict(BRIEF, features=[{"id": "kinetic-type", "techniques": ["MP5"]}])
        plan = good_plan()
        plan["video"][0]["techniques"] = ["MP5"]
        self.assertNotIn("feature-missing", codes(brief=brief, plan=plan)[0])

    def test_technique_ids_come_from_the_existing_index_and_unknown_ones_are_flagged(self):
        plan = good_plan()
        plan["video"][0]["techniques"] = ["ZZ99"]
        self.assertIn("technique-unknown", codes(plan=plan)[0])

    def test_without_an_inventory_evidence_checks_are_skipped_and_said(self):
        rep = bc.check(copy.deepcopy(BRIEF), good_plan(), None)
        self.assertEqual(rep["evidence"], "none")
        self.assertTrue(any("moving-footage" in s for s in rep["skipped"]))

    def test_cli_exit_code(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "b.json").write_text(json.dumps(BRIEF))
            (d / "p.json").write_text(json.dumps(good_plan()))
            (d / "i.json").write_text(json.dumps(INVENTORY))
            run = lambda: subprocess.run([sys.executable, str(HERE.parent / "scripts/brief_check.py"), "check", "--brief", str(d / "b.json"),  # noqa: E731
                                          "--plan", str(d / "p.json"), "--inventory", str(d / "i.json")], capture_output=True, text=True)
            self.assertEqual(run().returncode, 0, run().stdout)
            bad = good_plan()
            bad["video"] = bad["video"][:1]
            (d / "p.json").write_text(json.dumps(bad))
            self.assertEqual(run().returncode, 2)


if __name__ == "__main__":
    unittest.main()
