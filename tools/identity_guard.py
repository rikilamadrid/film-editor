#!/usr/bin/env python3
"""Publication guard: refuse commits whose author or committer email is not an approved public identity.

SPLICE 87 is a personal, public project: commits carry only the owner's GitHub noreply address (plus GitHub's own
bot and web-merge addresses). Corporate and personal mailbox addresses are never published.

  identity_guard.py [RANGE]          check commits in RANGE (default: origin/main..HEAD); exit 1 on any violation
  identity_guard.py --pre-push       git pre-push hook mode (reads "<local ref> <sha> <remote ref> <sha>" lines)
  identity_guard.py --audit [REF]    report every identity in REF's history (default: --remotes); never fails

Install the hook once per clone (worktrees share it):  ln -sf ../../tools/identity_guard.py .git/hooks/pre-push
Allowed identities: tools/identity_guard.py ALLOWED / ALLOWED_SUFFIX (edit only on the owner's word).
Already-published exceptions: KNOWN_PUBLISHED, exact full SHAs only (see the comment there).
Integration merges are made locally (`git merge --no-ff` under the noreply identity, then push through this hook),
never with GitHub's web merge, which authors the merge with the account's primary email.
"""
import subprocess, sys
from pathlib import Path

ALLOWED = {"6415272+rikilamadrid@users.noreply.github.com",   # the owner's GitHub noreply (personal account)
           "noreply@github.com"}                              # GitHub web merges and squash commits
ALLOWED_SUFFIX = ("[bot]@users.noreply.github.com",)          # dependabot and other GitHub apps
ZERO = "0" * 40
# Commits ALREADY PUBLISHED on origin/main that carry an unapproved email. Each entry is one full 40-character SHA,
# never a prefix, range or email pattern: the exemption covers exactly that commit and nothing else, so strict
# checking stays on for every other commit. Exempting a commit does not remove the address from public history.
KNOWN_PUBLISHED = {
    "cab5eb196112c9be4086a5dbdd7ec5fe90702eaf",   # PR #71 GitHub web merge (2026-12-05); integration now merges locally
}


def git(*args, repo=None):
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=True).stdout


def allowed(email):
    e = email.strip().lower()
    return e in ALLOWED or e.endswith(ALLOWED_SUFFIX)


def violations(*revs, repo=None):
    out = []
    for line in git("log", "--format=%H%x09%ae%x09%ce", *revs, repo=repo).splitlines():
        sha, author, committer = line.split("\t")
        if sha in KNOWN_PUBLISHED:
            continue                                   # already public; exempt by exact full SHA only
        bad = [f"{role} {e}" for role, e in (("author", author), ("committer", committer)) if not allowed(e)]
        if bad:
            out.append(f"{sha[:10]}: " + ", ".join(bad))
    return out


def report(bad, what):
    if not bad:
        return 0
    print(f"identity_guard: {len(bad)} commit(s) in {what} carry an unapproved email (only the owner's GitHub "
          "noreply may be published). Fix before pushing, e.g. set `git config user.email <noreply>` and "
          "`git rebase <base> --exec 'git commit --amend --no-edit --reset-author'`:", file=sys.stderr)
    for b in bad:
        print("  " + b, file=sys.stderr)
    return 1


def main(argv):
    if argv and argv[0] == "--audit":
        ref = argv[1:] or ["--remotes"]
        counts = {}
        for e in git("log", "--format=%ae%n%ce", *ref).split():
            counts[e] = counts.get(e, 0) + 1
        for e, n in sorted(counts.items(), key=lambda x: -x[1]):
            print(f"{n:6d}  {'ok  ' if allowed(e) else 'EXPOSED'}  {e}")
        return 0
    if argv and argv[0] == "--pre-push":
        bad = []
        for line in sys.stdin.read().splitlines():
            parts = line.split()
            if len(parts) != 4 or parts[1] == ZERO:
                continue                                   # deleting a remote ref publishes nothing
            local, remote = parts[1], parts[3]
            revs = [f"{remote}..{local}"] if remote != ZERO else [local, "--not", "--remotes"]
            bad += violations(*revs)
        return report(bad, "the push")
    rng = argv[0] if argv else "origin/main..HEAD"
    return report(violations(rng), rng)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
