#!/usr/bin/env python3
"""Release gate (tools/release.py): pure gate logic. Standard library only; no git or network."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import release as R  # noqa: E402

SKILL = 'metadata:\n  version: "1.13.0"\n'
LOG = "# Changelog\n\n## Unreleased\n\n## 1.13.0 — 2026-12-02\n"


class Gates(unittest.TestCase):
    def test_contents_pass_only_when_everything_matches(self):
        self.assertEqual(R.check_contents("1.13.0", SKILL, LOG, True), [])
        self.assertTrue(R.check_contents("1.13.0", SKILL.replace("1.13.0", "1.12.1"), LOG, True))
        self.assertTrue(R.check_contents("1.13.0", SKILL, LOG.replace("## 1.13.0", "## 1.12.1"), True))
        self.assertTrue(R.check_contents("1.13.0", SKILL, LOG, False))
        self.assertTrue(R.check_contents("1.13.0", None, None, False))

    def test_ci_must_be_complete_and_green(self):
        ok = {"name": "skill", "status": "completed", "conclusion": "success"}
        self.assertEqual(R.check_runs_ok([ok, dict(ok, name="secrets")]), [])
        self.assertTrue(R.check_runs_ok([]))
        self.assertTrue(R.check_runs_ok([ok, {"name": "skill", "status": "in_progress", "conclusion": None}]))
        self.assertTrue(R.check_runs_ok([ok, dict(ok, conclusion="failure")]))

    def test_tag_format(self):
        self.assertEqual(R.version_of("v1.13.0"), "1.13.0")
        for bad in ("1.13.0", "v1.13", "v1.13.0-rc1"):
            with self.assertRaises(R.Gate):
                R.version_of(bad)


if __name__ == "__main__":
    unittest.main()
