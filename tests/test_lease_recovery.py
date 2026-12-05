#!/usr/bin/env python3
"""Zombie-aware lease ownership and safe stale-lease recovery: process state, identity, start time, heartbeat and
unconfirmed native operations, never a pid's existence alone. Real processes (a real zombie), no Adobe application.

    python3 tests/test_lease_recovery.py
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
import session as S  # noqa: E402

PARENT = ("import os, sys, time\n"
          "pid = os.fork()\n"
          "if pid == 0:\n    os._exit(0)\n"
          "print(pid, flush=True)\n"
          "time.sleep(900)\n")


class Zombie:
    """A child that has exited and whose parent (a long-lived unrelated process) never reaps it."""

    def __enter__(self):
        self.parent = subprocess.Popen([sys.executable, "-c", PARENT], stdout=subprocess.PIPE, text=True)
        self.pid = int(self.parent.stdout.readline())
        for _ in range(100):
            if (S.sh("ps", "-o", "stat=", "-p", str(self.pid)) or "").strip().startswith("Z"):
                break
            time.sleep(0.05)
        else:
            self.parent.kill()
            raise unittest.SkipTest("could not create a zombie process here")
        return self

    def __exit__(self, *a):
        self.parent.kill()
        self.parent.wait()


def started(pid):
    return " ".join((S.sh("ps", "-o", "lstart=", "-p", str(pid)) or "").split())


class ProcessState(unittest.TestCase):
    def test_a_zombie_is_gone_though_its_pid_exists(self):
        with Zombie() as z:
            self.assertTrue(S.exists(z.pid), "kill(pid, 0) alone says it is there")
            st = S.proc_status(z.pid)
            self.assertEqual(st["state"], "zombie")
            self.assertEqual(st["ppid"], z.parent.pid)
            holder = {"pid": z.pid, "pid_started": started(z.pid)}
            self.assertFalse(S.alive(holder))
            self.assertIn("zombie", S.gone(holder))
            self.assertIn("parent", S.gone(holder))

    def test_a_zombie_is_gone_even_without_a_recorded_start_time(self):
        with Zombie() as z:
            self.assertFalse(S.alive({"pid": z.pid}))
            self.assertIn("zombie", S.gone({"pid": z.pid}))

    def test_a_running_process_is_alive_a_reused_pid_is_not_and_the_recorded_start_decides(self):
        p = subprocess.Popen(["sleep", "60"])
        try:
            time.sleep(0.2)
            real = started(p.pid)
            self.assertTrue(S.alive({"pid": p.pid, "pid_started": real}))
            self.assertIsNone(S.gone({"pid": p.pid, "pid_started": real}))
            other = {"pid": p.pid, "pid_started": "Mon Jan  1 00:00:00 2001"}
            self.assertFalse(S.alive(other))
            self.assertEqual(S.proc_status(p.pid, other["pid_started"])["state"], "reused")
            self.assertIsNone(S.gone({"pid": p.pid}), "no recorded start time and not a zombie: cannot tell, fail closed")
        finally:
            p.kill()
            p.wait()

    def test_an_absent_pid_is_gone_and_unreadable_means_alive(self):
        pid = 99990
        while S.exists(pid):
            pid -= 1
        self.assertEqual(S.proc_status(pid)["state"], "absent")
        self.assertIn("no longer exists", S.gone({"pid": pid, "pid_started": "x"}))

    def test_a_zombie_session_is_not_another_open_session(self):
        with Zombie() as z:
            listing = (S.sh("ps", "-axo", "pid=,stat=,command=") or "")
            self.assertIn(str(z.pid), listing)
            # the listing parser skips Z states: nothing reports this pid as a session
            env = {"pid": os.getpid(), "server_pid": None}
            self.assertNotIn(z.pid, [o["pid"] for o in (S.other_sessions(tempfile.gettempdir(), env) or [])])


class Recovery(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fe-rec-"))
        self.proj = self.tmp / "proj"
        (self.proj / ".film-editor" / "builds").mkdir(parents=True)
        (self.proj / "CLAUDE.md").write_text("x")
        self.lease = self.proj / ".film-editor" / "lease.json"
        self.me = {"pid": 1, "pid_started": "x", "harness": "claude-code", "config_dir": "c", "account": "a"}

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, holder, **extra):
        self.lease.write_text(json.dumps(dict(holder=holder, project=str(self.proj), claimed_at="2026-12-01T10:00:00+01:00",
                                              generation=3, **extra)))

    def test_a_zombie_holder_is_recoverable_and_nothing_is_signalled(self):
        with Zombie() as z:
            self.write({"pid": z.pid, "pid_started": started(z.pid), "harness": "codex", "config_dir": "~/.codex"})
            row = S.diagnose("project lease", self.lease, self.me, self.proj)
            self.assertEqual((row["verdict"], row["process"]), ("recoverable", "zombie"))
            self.assertIn("without stopping anything", row["detail"])
            self.assertTrue(S.sh("ps", "-o", "pid=", "-p", str(z.parent.pid)), "the zombie's parent was left running")

    def test_a_live_holder_is_blocked_and_never_overridden_for_a_stale_heartbeat(self):
        p = subprocess.Popen(["sleep", "60"])
        try:
            time.sleep(0.2)
            self.write({"pid": p.pid, "pid_started": started(p.pid)}, heartbeat_at="2020-01-01T00:00:00+00:00")
            row = S.diagnose("project lease", self.lease, self.me, self.proj)
            self.assertEqual(row["verdict"], "blocked")
            self.assertGreater(row["heartbeat_age_s"], 3600)
        finally:
            p.kill()
            p.wait()

    def test_unconfirmed_native_operations_are_listed_for_a_gone_holder_only(self):
        (self.proj / ".film-editor" / "builds" / "Film v01.jsonl").write_text(
            json.dumps({"ev": "intent", "key": "p:a", "t": "2026-12-01T10:01:00"}) + "\n"
            + json.dumps({"ev": "done", "key": "p:a"}) + "\n"
            + json.dumps({"ev": "intent", "key": "p:b", "t": "2026-12-01T10:02:00"}) + "\n")
        self.assertEqual([o["key"] for o in S.inflight_operations(self.proj)], ["p:b"])
        pid = 99990
        while S.exists(pid):
            pid -= 1
        self.write({"pid": pid, "pid_started": "x"})
        row = S.diagnose("project lease", self.lease, self.me, self.proj)
        self.assertEqual((row["verdict"], [o["key"] for o in row["inflight"]]), ("recoverable", ["p:b"]))

    def test_a_free_lease_and_my_own_lease(self):
        self.assertEqual(S.diagnose("project lease", self.lease, self.me, self.proj)["verdict"], "free")
        p = subprocess.Popen(["sleep", "60"])
        try:
            time.sleep(0.2)
            me = dict(self.me, pid=p.pid, pid_started=started(p.pid), thread_id=None)
            self.write(me)
            self.assertEqual(S.diagnose("project lease", self.lease, me, self.proj)["verdict"], "mine")
            S.beat(self.lease, me)
            self.assertIn("heartbeat_at", json.loads(self.lease.read_text()))
        finally:
            p.kill()
            p.wait()

    def test_the_heartbeat_is_only_ever_written_by_the_holder(self):
        p = subprocess.Popen(["sleep", "60"])
        try:
            time.sleep(0.2)
            self.write({"pid": p.pid, "pid_started": started(p.pid)})
            S.beat(self.lease, self.me)
            self.assertNotIn("heartbeat_at", json.loads(self.lease.read_text()))
        finally:
            p.kill()
            p.wait()


def gone_pid():
    pid = 99990
    while S.exists(pid):
        pid -= 1
    return pid


class Gate(unittest.TestCase):
    """The in-flight gate in claim_one, recover --claim, the logged records and the Premiere journal source.
    Identity is a real `sleep` process (never pid 1); the holder that vanished is a pid that does not exist."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fe-gate-"))
        self.proj = self.tmp / "A"
        self.other = self.tmp / "B"
        for d in (self.proj, self.other):
            (d / ".film-editor" / "builds").mkdir(parents=True)
            (d / "CLAUDE.md").write_text("x")
        self.lease = self.proj / ".film-editor" / "lease.json"
        self.me_proc = subprocess.Popen(["sleep", "120"])
        time.sleep(0.2)
        self.me = {"pid": self.me_proc.pid, "pid_started": started(self.me_proc.pid), "harness": "claude-code",
                   "config_dir": "c", "account": "a", "thread_id": None, "server_pid": None}
        self.premiere = self.tmp / "premiere-lease.json"
        # Every machine-wide file session.py writes (register, index, Premiere lease) is pointed into this temp dir,
        # whatever data home the process was started with; restored in tearDown.
        self._saved = (S.PREMIERE_LEASE, S.environment, S.require_authorised, S.other_sessions,
                       S.DATA, S.REGISTER, S.OUTSTANDING)
        S.DATA, S.REGISTER, S.OUTSTANDING = self.tmp, self.tmp / "environments.json", self.tmp / "outstanding.json"
        S.PREMIERE_LEASE = self.premiere
        S.environment = lambda override=None: self.me
        S.require_authorised = lambda env: True
        S.other_sessions = lambda project, env: []

    def tearDown(self):
        (S.PREMIERE_LEASE, S.environment, S.require_authorised, S.other_sessions,
         S.DATA, S.REGISTER, S.OUTSTANDING) = self._saved
        self.me_proc.kill()
        self.me_proc.wait()
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def stale(self, path, project, gen=3):
        path.write_text(json.dumps(dict(holder={"pid": gone_pid(), "pid_started": "x", "harness": "codex"},
                                        project=str(project), claimed_at="2026-12-01T10:00:00+01:00", generation=gen)))

    def journal(self, project, key="p:b"):
        (Path(project) / ".film-editor" / "builds" / "Film v01.jsonl").write_text(
            json.dumps({"ev": "intent", "key": key, "t": "2026-12-01T10:02:00"}) + "\n")

    def log(self, project):
        f = Path(project) / ".film-editor" / "handoffs.jsonl"
        return [json.loads(l) for l in f.read_text().splitlines()] if f.exists() else []

    def run_recover(self, project, **kw):
        import argparse, contextlib, io
        ns = argparse.Namespace(harness=None, project=str(project), premiere=False, claim=True, acknowledge_inflight=False,
                                note="", json=False, **kw)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = S.cmd_recover(ns)
        return rc, buf.getvalue()

    def premiere_ready(self):
        """Only the environment probes before the gate are stubbed (connector deny rules, port 8095, other projects'
        continuations), so a refusal can only come from the in-flight gate."""
        saved = (S.deny_rules, S.port_owner, S.outstanding_elsewhere)
        S.deny_rules = lambda env, project: True
        S.port_owner = lambda env: {"state": "free"}
        S.outstanding_elsewhere = lambda project, prune=True: []
        self.addCleanup(lambda: setattr(S, "deny_rules", saved[0]) or setattr(S, "port_owner", saved[1])
                        or setattr(S, "outstanding_elsewhere", saved[2]))

    def premiere_claim(self, ack):
        import argparse, contextlib, io
        ns = argparse.Namespace(harness=None, project=str(self.proj), premiere=True, note="", outstanding_cleared=False,
                                acknowledge_inflight=ack)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = S.cmd_claim(ns)
        return rc, buf.getvalue()

    def test_cmd_claim_premiere_precheck_refuses_before_writing_anything(self):
        self.premiere_ready()
        self.stale(self.premiere, self.other)          # Premiere was held for project B, which has an unconfirmed op
        self.journal(self.other)
        rc, out = self.premiere_claim(False)
        self.assertEqual(rc, 2)
        self.assertIn("HELD BACK", out)
        self.assertFalse(self.lease.exists(), "no half claim: the project lease must not be taken")
        self.assertEqual(self.log(self.proj), [])
        rc, out = self.premiere_claim(True)
        self.assertEqual(rc, 0, out)
        self.assertTrue(self.lease.exists())

    def test_startup_lifecycle_path_passes_the_acknowledgement(self):
        """startup --expect-project takes Premiere through app_lifecycle.claim_premiere: the flag must reach it."""
        import app_lifecycle as al
        self.premiere_ready()
        self.stale(self.premiere, self.other)
        self.journal(self.other)
        with self.assertRaisesRegex(al.Refused, "acknowledge-inflight"):
            al.claim_premiere(self.proj)
        al.claim_premiere(self.proj, acknowledge_inflight=True)
        self.assertEqual(json.loads(self.premiere.read_text())["holder"]["pid"], self.me["pid"])

    def test_recover_logs_recovery_only_when_the_claim_happened(self):
        import argparse, contextlib, io
        self.stale(self.lease, self.proj)
        self.journal(self.proj)
        saved = S.cmd_claim
        S.cmd_claim = lambda ns: 1                     # the claim is refused for another reason (e.g. a live session)
        try:
            ns = argparse.Namespace(harness=None, project=str(self.proj), premiere=False, claim=True,
                                    acknowledge_inflight=True, note="", json=False)
            with contextlib.redirect_stdout(io.StringIO()):
                rc = S.cmd_recover(ns)
        finally:
            S.cmd_claim = saved
        self.assertEqual(rc, 1)
        self.assertNotIn("recovery", [e.get("event") for e in self.log(self.proj)])

    def test_plain_claim_one_over_a_stale_lease_with_inflight_is_refused(self):
        self.stale(self.lease, self.proj)
        self.journal(self.proj)
        import contextlib, io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertIsNone(S.claim_one(self.lease, self.me, self.proj, "t"))
        self.assertIn("HELD BACK", buf.getvalue())
        self.assertEqual(json.loads(self.lease.read_text())["generation"], 3, "the lease was not touched")
        self.assertFalse([e for e in self.log(self.proj) if e["event"] == "takeover-stale"])

    def test_claim_one_with_acknowledgement_takes_over_and_logs_takeover_stale(self):
        self.stale(self.lease, self.proj)
        self.journal(self.proj)
        import contextlib, io
        with contextlib.redirect_stdout(io.StringIO()):
            gen = S.claim_one(self.lease, self.me, self.proj, "t", acknowledge_inflight=True)
        self.assertEqual(gen, 4)
        ev = [e for e in self.log(self.proj) if e["event"] == "takeover-stale"]
        self.assertEqual(len(ev), 1)
        self.assertEqual([o["key"] for o in ev[0]["inflight"]], ["p:b"])
        self.assertEqual(ev[0]["from_generation"], 3)

    def test_a_stale_lease_without_inflight_is_taken_over_directly(self):
        self.stale(self.lease, self.proj)
        import contextlib, io
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(S.claim_one(self.lease, self.me, self.proj, "t"), 4)

    def test_cmd_claim_is_gated_and_the_flag_lifts_it(self):
        import argparse, contextlib, io
        self.stale(self.lease, self.proj)
        self.journal(self.proj)
        ns = lambda **k: argparse.Namespace(harness=None, project=str(self.proj), premiere=False, note="", outstanding_cleared=False, **k)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(S.cmd_claim(ns()), 2)
            self.assertEqual(S.cmd_claim(ns(acknowledge_inflight=True)), 0)

    def test_recover_claim_is_held_back_then_proceeds_with_acknowledgement_and_logs_recovery(self):
        self.stale(self.lease, self.proj)
        self.journal(self.proj)
        rc, out = self.run_recover(self.proj)
        self.assertEqual(rc, 2)
        self.assertIn("HELD BACK", out)
        self.assertFalse(S.same_process(json.loads(self.lease.read_text())["holder"], self.me))
        import argparse, contextlib, io
        ns = argparse.Namespace(harness=None, project=str(self.proj), premiere=False, claim=True, acknowledge_inflight=True,
                                note="", json=False)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(S.cmd_recover(ns), 0)
        kinds = [e["event"] for e in self.log(self.proj)]
        self.assertIn("recovery", kinds)
        self.assertIn("takeover-stale", kinds)
        self.assertIn("claim", kinds)
        self.assertTrue(S.same_process(json.loads(self.lease.read_text())["holder"], self.me))

    def test_recover_claim_without_inflight_needs_no_acknowledgement(self):
        self.stale(self.lease, self.proj)
        rc, out = self.run_recover(self.proj)
        self.assertEqual(rc, 0, out)
        self.assertNotIn("recovery", [e["event"] for e in self.log(self.proj)])

    def test_premiere_lease_reads_the_journals_of_the_project_recorded_in_it(self):
        self.stale(self.premiere, self.other)              # Codex died mid-build in project B
        self.journal(self.other)                           # nothing in flight in A, the cwd project
        row = S.diagnose("premiere lease", self.premiere, self.me, self.proj)
        self.assertEqual([o["key"] for o in row["inflight"]], ["p:b"])
        self.assertEqual(row["inflight"][0]["project"], str(self.other.resolve()))
        import contextlib, io
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            self.assertIsNone(S.claim_one(self.premiere, self.me, self.proj, "t"))
        import argparse
        ns = argparse.Namespace(harness=None, project=str(self.proj), premiere=True, claim=True, acknowledge_inflight=False,
                                note="", json=False)
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            self.assertEqual(S.cmd_recover(ns), 2)
        self.assertIn("HELD BACK", buf.getvalue())
        self.assertFalse(self.lease.exists(), "nothing was half-claimed")

    def test_with_premiere_the_same_project_is_not_counted_twice(self):
        self.stale(self.lease, self.proj)
        self.stale(self.premiere, self.proj)
        self.journal(self.proj)
        import argparse, contextlib, io
        ns = argparse.Namespace(harness=None, project=str(self.proj), premiere=True, claim=True, acknowledge_inflight=False,
                                note="", json=False)
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            S.cmd_recover(ns)
        self.assertIn("HELD BACK: 1 native", buf.getvalue())

    def test_mine_is_a_real_process_identity_not_pid_1(self):
        self.lease.write_text(json.dumps(dict(holder=self.me, project=str(self.proj), claimed_at="2026-12-01T10:00:00+01:00",
                                              generation=5)))
        self.assertNotEqual(self.me["pid"], 1)
        self.assertEqual(S.lease_state(self.lease, self.me)[0], "mine")
        self.assertEqual(S.diagnose("project lease", self.lease, self.me, self.proj)["verdict"], "mine")
        other = dict(self.me, pid=os.getpid(), pid_started=started(os.getpid()))
        self.assertEqual(S.lease_state(self.lease, other)[0], "held", "another live process is never mine")
        import contextlib, io
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(S.claim_one(self.lease, self.me, self.proj, "t"), 5, "renewal keeps the generation")

    def test_a_beat_skips_when_the_lock_is_busy_and_never_raises(self):
        self.lease.write_text(json.dumps(dict(holder=self.me, project=str(self.proj), claimed_at="x", generation=5)))
        with S.locked(self.lease):
            t = time.monotonic()
            S.beat(self.lease, self.me)                    # would sit 10 s then SystemExit before
            self.assertLess(time.monotonic() - t, 2)
        self.assertNotIn("heartbeat_at", json.loads(self.lease.read_text()))
        S.beat(self.lease, self.me)
        self.assertIn("heartbeat_at", json.loads(self.lease.read_text()))

    def test_zl_is_alive_and_plain_z_is_gone(self):
        self.assertTrue(S.is_zombie("Z"))
        self.assertTrue(S.is_zombie("Z+"))
        self.assertFalse(S.is_zombie("Zl"))
        self.assertFalse(S.is_zombie("S"))


if __name__ == "__main__":
    unittest.main()
