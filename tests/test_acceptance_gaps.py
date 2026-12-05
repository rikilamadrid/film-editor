#!/usr/bin/env python3
"""Synthetic safety gaps of the Studio Evolution acceptance audit: a sequence switch during assembly, operation bounds in
the removal loop of a surgical update, and picture presence for background items. Fake connector, no Adobe application.

    python3 tests/test_acceptance_gaps.py
"""
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_build_resume as tb  # noqa: E402
from test_build_resume import setUpModule, tearDownModule  # noqa: E402,F401


class SequenceSwitch(tb.Base):
    def test_a_switch_to_another_sequence_halts_the_build_and_the_other_sequence_is_never_touched(self):
        for n, at in enumerate((5, 8, 12)):
            with self.subTest(switch_after=at):
                if n:                                    # a fresh project and fake server for each switch point
                    self.tearDown()
                    self.setUp()
                rc, out, err = self.build("--active-every", "1", FAKE_SWITCH_AT=str(at))
                self.assertNotEqual(rc, 0, out + err)
                self.assertRegex(out + err, "Other \\(switched to\\)|active sequence")
                other = next((q for q in self.fake()["sequences"] if q["name"] == "Other (switched to)"), None)
                self.assertIsNotNone(other)
                self.assertEqual(other["clips"], [], "nothing was written to the sequence the director switched to")

    def test_with_the_default_interval_no_mutation_lands_on_the_switched_sequence(self):
        rc, out, err = self.build(FAKE_SWITCH_AT="8")
        other = next(q for q in self.fake()["sequences"] if q["name"] == "Other (switched to)")
        self.assertEqual(other["clips"], [], out + err)
        self.assertNotEqual(rc, 0)


class RemovalLoopBounds(tb.Base):
    def test_a_surgical_update_with_many_removals_honours_the_operation_bound(self):
        rc, out, err = self.build()
        self.assertEqual(rc, 0, out + err)
        small = self.write_plan("plan2.json", video=[
            {"kind": "clip", "id": "a", "src": "A001.mov", "t0": 0, "t1": 4, "sourceIn": 10, "sourceOut": 14}])
        rc, out, err = self.build("--update", "--max-ops", "2", plan=small)
        self.assertEqual(rc, 8, out + err)
        self.assertIn("operation bound", out + err)
        sent = [m for m in self.mutations() if m["name"] == "remove_clip"]
        self.assertLessEqual(len(sent), 3, "the bound stops the removal loop instead of removing everything first")
        rc, out, err = self.build("--update", "--resume", plan=small)
        self.assertEqual(rc, 0, out + err)


if __name__ == "__main__":
    unittest.main()
