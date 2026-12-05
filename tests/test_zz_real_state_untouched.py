#!/usr/bin/env python3
"""Last test of a discovery run: the real home's lease and index files were not changed by the suite. The snapshot is
taken at import (discovery imports every module before any test runs); this module sorts last. A change made by a
different live session (a holder process outside this process tree) is reported, not blamed on the suite.

    python3 -m unittest discover -s tests
"""
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import splice_home as H  # noqa: E402

REAL = H.default_home()
WATCHED = ("premiere-lease.json", "premiere-lease.json.generation", "outstanding.json", "environments.json", "productions.json")


def snapshot():
    out = {}
    for n in WATCHED:
        p = REAL / n
        try:
            st = p.stat()
            out[n] = (st.st_size, st.st_mtime_ns)
        except OSError:
            out[n] = None
    leases = REAL / "leases"
    if leases.is_dir():
        for p in sorted(leases.glob("*.json")):
            st = p.stat()
            out[f"leases/{p.name}"] = (st.st_size, st.st_mtime_ns)
    return out


def tree_pids():
    """This process, its ancestors and its descendants (what could be the suite's doing)."""
    pids, pid = {os.getpid()}, os.getpid()
    for _ in range(30):
        r = subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True, text=True)
        if not r.stdout.strip().isdigit() or int(r.stdout) <= 1:
            break
        pid = int(r.stdout)
        pids.add(pid)
    kids = subprocess.run(["ps", "-axo", "pid=,ppid="], capture_output=True, text=True).stdout.split()
    pairs = list(zip(kids[::2], kids[1::2]))
    grew = True
    while grew:
        grew = False
        for c, par in pairs:
            if int(par) in pids and int(c) not in pids:
                pids.add(int(c))
                grew = True
    return pids


BEFORE = snapshot()


class RealStateUntouched(unittest.TestCase):
    def test_the_suite_did_not_change_the_real_leases_or_indexes(self):
        now = snapshot()
        changed = [n for n in now if now[n] != BEFORE.get(n)] + [n for n in BEFORE if n not in now]
        if not changed:
            return
        mine = tree_pids()
        blamed = []
        for n in changed:
            holder = None
            try:
                holder = (json.loads((REAL / n).read_text()).get("holder") or {}).get("pid")
            except (OSError, ValueError, AttributeError):
                pass
            if holder is None or holder in mine:
                blamed.append(n)
            else:
                print(f"note: {n} changed during the run, written by a different live session (pid {holder}), not by this suite")
        self.assertEqual(blamed, [], "the suite changed real state; a test must use FILM_EDITOR_HOME or the isolated home")


if __name__ == "__main__":
    unittest.main()
