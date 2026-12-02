#!/usr/bin/env python3
"""tools/identity_guard.py: only the owner's GitHub noreply (and GitHub bot/merge addresses) may be published."""
import os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import identity_guard as ig  # noqa: E402


class Guard(unittest.TestCase):
    def repo(self, email):
        d = tempfile.mkdtemp(prefix="s87-guard-test-")
        self.addCleanup(shutil.rmtree, d, True)
        env = dict(os.environ, GIT_AUTHOR_EMAIL=email, GIT_COMMITTER_EMAIL=email, GIT_AUTHOR_NAME="x", GIT_COMMITTER_NAME="x")
        subprocess.run(["git", "init", "-q", d], check=True)
        subprocess.run(["git", "-C", d, "commit", "-q", "--allow-empty", "-m", "c"], check=True, env=env)
        return d

    def test_allowed(self):
        self.assertTrue(ig.allowed("6415272+rikilamadrid@users.noreply.github.com"))
        self.assertTrue(ig.allowed("noreply@github.com"))
        self.assertTrue(ig.allowed("49699333+dependabot[bot]@users.noreply.github.com"))
        for bad in ("someone@example.com", "person@example.org", "999+other@users.noreply.github.com"):
            self.assertFalse(ig.allowed(bad), bad)

    def test_violation_found_and_clean_passes(self):
        self.assertEqual(len(ig.violations("HEAD", repo=self.repo("person@example.com"))), 1)
        self.assertEqual(ig.violations("HEAD", repo=self.repo("6415272+rikilamadrid@users.noreply.github.com")), [])


if __name__ == "__main__":
    unittest.main(verbosity=1)
