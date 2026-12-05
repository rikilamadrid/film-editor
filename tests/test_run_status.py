#!/usr/bin/env python3
"""A failing command must stay failing: the status helper and the pipeline linter. Synthetic commands only.

    python3 tests/test_run_status.py
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
import run_status as rs  # noqa: E402

SCRIPT = HERE.parent / "scripts" / "run_status.py"


def py(code):
    return [sys.executable, "-c", code]


class Run(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fe-rs-"))

    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, timeout=60)

    def test_the_commands_own_status_is_the_exit_status(self):
        for code in (0, 1, 2, 7):
            self.assertEqual(self.run_cli("run", "--", *py(f"raise SystemExit({code})")).returncode, code)

    def test_a_pipe_to_tail_would_have_hidden_it_and_the_helper_does_not(self):
        hidden = subprocess.run("python3 -c 'raise SystemExit(3)' | tail -1", shell=True)
        self.assertEqual(hidden.returncode, 0, "the failure this helper exists for")
        self.assertEqual(self.run_cli("run", "--tail", "1", "--", *py("print('x'); raise SystemExit(3)")).returncode, 3)

    def test_full_output_goes_to_the_log_a_bounded_tail_to_the_screen_and_a_record_is_written(self):
        log = self.tmp / "b.log"
        r = self.run_cli("run", "--log", str(log), "--tail", "2", "--", *py("[print(i) for i in range(100)]"))
        self.assertEqual(r.returncode, 0)
        self.assertEqual(len(log.read_text().splitlines()), 100)
        self.assertIn("99", r.stderr)
        self.assertNotIn("\n50\n", r.stderr)
        rec = json.loads(Path(str(log) + ".status.json").read_text())
        self.assertEqual((rec["status"], len(rec["tail"])), (0, 2))

    def test_a_signal_exits_128_plus_n_and_a_timeout_exits_124(self):
        r = self.run_cli("run", "--", *py("import os,signal; os.kill(os.getpid(), signal.SIGTERM)"))
        self.assertEqual(r.returncode, 128 + 15)
        r = self.run_cli("run", "--timeout", "1", "--", *py("import time; time.sleep(30)"))
        self.assertEqual(r.returncode, 124)

    def test_a_grandchild_holding_the_pipe_does_not_hold_the_status_hostage(self):
        code = ("import subprocess,sys; subprocess.Popen([sys.executable,'-c','import time; time.sleep(8)']); "
                "raise SystemExit(4)")
        import time
        t = time.time()
        self.assertEqual(self.run_cli("run", "--timeout", "20", "--", *py(code)).returncode, 4)
        self.assertLess(time.time() - t, 7)

    def test_a_command_that_cannot_start_is_125(self):
        self.assertEqual(self.run_cli("run", "--", str(self.tmp / "nope")).returncode, 125)


class Lint(unittest.TestCase):
    def ids(self, text):
        return [f["id"] for f in rs.lint(text)]

    def test_a_pipe_into_a_reducer_is_flagged(self):
        for text in ("python3 scripts/native_build.py --plan p | tail -3", "build.sh 2>&1 | cut -c1-200",
                     "python3 build.py | grep ok | head -1"):
            self.assertEqual(self.ids(text), ["pipe-hides-status"], text)

    def test_pipefail_makes_it_acceptable(self):
        self.assertEqual(self.ids("set -o pipefail\npython3 build.py | tail -3"), [])
        self.assertEqual(self.ids("set -euo pipefail\npython3 build.py | tail -3"), [])

    def test_quotes_logical_or_and_comments_are_not_pipelines(self):
        for text in ("echo 'a | tail'", "build.py || echo failed", "# build.py | tail -1", 'grep "a|b" file'):
            self.assertEqual(self.ids(text), [], text)

    def test_a_success_message_after_a_semicolon_is_flagged(self):
        self.assertEqual(self.ids("python3 build.py; echo build done"), ["status-discarded"])
        self.assertEqual(self.ids("python3 build.py && echo build done"), [])

    def test_the_cli_exits_2_on_findings(self):
        r = subprocess.run([sys.executable, str(SCRIPT), "lint", "-c", "x | tail -1"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertIn("run_status.py", r.stdout)


if __name__ == "__main__":
    unittest.main()
