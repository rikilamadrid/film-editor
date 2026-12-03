#!/usr/bin/env python3
"""Release gate (tools/release.py): pure gate logic. Standard library only; no git or network."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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




class PublishInAWorktree(unittest.TestCase):
    def test_release_notes_file_is_written_outside_the_checkout(self):
        """In a git worktree `.git` is a file; the notes must never be written inside it."""
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d) / "wt"
            repo.mkdir()
            (repo / ".git").write_text("gitdir: /elsewhere\n")
            seen = {}

            def fake_run(cmd, repo_, check=True):
                if cmd[:3] == ["gh", "release", "create"]:
                    notes = Path(cmd[cmd.index("--notes-file") + 1])
                    seen["path"], seen["text"] = notes, notes.read_text()
                return mock.Mock(returncode=0, stdout="", stderr="")

            def fake_git(repo_, *args, check=True):
                if args[:1] == ("rev-parse",):
                    return "a" * 40
                if args[:1] == ("ls-remote",):
                    return "a" * 40 + "\trefs/tags/v9.9.9^{}"
                return ""

            with mock.patch.object(R, "check", return_value=("a" * 40, "9.9.9", [])), \
                    mock.patch.object(R, "run", fake_run), mock.patch.object(R, "git", fake_git), \
                    mock.patch.object(R, "file_at", return_value="# notes\n"):
                R.publish("v9.9.9", 1, str(repo))
            self.assertEqual(seen["text"], "# notes\n")
            self.assertNotIn(str(repo), str(seen["path"]))
            self.assertFalse(seen["path"].exists())          # the temporary folder is gone afterwards


if __name__ == "__main__":
    unittest.main()
