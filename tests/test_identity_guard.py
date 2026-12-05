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

    def head(self, repo):
        return subprocess.run(["git", "-C", repo, "rev-parse", "HEAD"], capture_output=True, text=True,
                              check=True).stdout.strip()

    def test_known_published_exempts_exact_sha_only(self):
        d = self.repo("person@example.com")
        sha = self.head(d)
        saved = set(ig.KNOWN_PUBLISHED)
        self.addCleanup(lambda: (ig.KNOWN_PUBLISHED.clear(), ig.KNOWN_PUBLISHED.update(saved)))
        ig.KNOWN_PUBLISHED.clear()
        ig.KNOWN_PUBLISHED.add(sha[:10])                     # a prefix must NOT exempt
        self.assertEqual(len(ig.violations("HEAD", repo=d)), 1)
        ig.KNOWN_PUBLISHED.clear()
        ig.KNOWN_PUBLISHED.add(sha)                          # the exact full SHA does
        self.assertEqual(ig.violations("HEAD", repo=d), [])
        env = dict(os.environ, GIT_AUTHOR_EMAIL="person@example.com", GIT_COMMITTER_EMAIL="person@example.com",
                   GIT_AUTHOR_NAME="x", GIT_COMMITTER_NAME="x")
        subprocess.run(["git", "-C", d, "commit", "-q", "--allow-empty", "-m", "next"], check=True, env=env)
        bad = ig.violations("HEAD", repo=d)                  # a later commit with the same email is still refused
        self.assertEqual(len(bad), 1)
        self.assertFalse(bad[0].startswith(sha[:10]))

    def test_exemptions_are_full_shas(self):
        for sha in ig.KNOWN_PUBLISHED:
            self.assertRegex(sha, r"^[0-9a-f]{40}$")


if __name__ == "__main__":
    unittest.main(verbosity=1)
