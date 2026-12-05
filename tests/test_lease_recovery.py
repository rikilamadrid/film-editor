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


if __name__ == "__main__":
    unittest.main()
