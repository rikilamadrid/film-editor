#!/usr/bin/env python3
"""scripts/run_tests.py: the exit status is the test command's, and a log that disagrees with it is an error.

    python3 tests/test_run_tests.py
"""
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
import run_tests as RT  # noqa: E402

SCRIPT = HERE.parent / "scripts" / "run_tests.py"


class Summary(unittest.TestCase):
    def test_reads_the_verdict_and_names_failures(self):
        s = RT.summarise("FAIL: test_a (m.C.test_a)\n\nRan 5 tests in 0.1s\n\nFAILED (failures=1)\n")
        self.assertEqual((s["ran"], s["verdict"], s["failed"]), (5, "FAILED", ["test_a (m.C.test_a)"]))

    def test_a_disagreement_between_status_and_log_is_named(self):
        ok, bad = RT.summarise("Ran 1 test in 0.1s\n\nOK\n"), RT.summarise("Ran 1 test in 0.1s\n\nFAILED (failures=1)\n")
        self.assertIsNone(RT.check(0, ok))
        self.assertIsNone(RT.check(1, bad))
        self.assertIn("log says OK", RT.check(1, ok))
        self.assertIn("verdict", RT.check(0, bad))
        self.assertIn("verdict", RT.check(0, RT.summarise("")))


class EndToEnd(unittest.TestCase):
    def run_module(self, body):
        d = Path(tempfile.mkdtemp(prefix="fe-rt-"))
        (d / "t_mod.py").write_text(textwrap.dedent(body))
        r = subprocess.run([sys.executable, str(SCRIPT), "--log", str(d / "x.log"), "t_mod"], cwd=d, capture_output=True, text=True)
        return r

    def test_a_failing_module_exits_non_zero_and_a_passing_one_exits_zero(self):
        bad = self.run_module("import unittest\nclass T(unittest.TestCase):\n    def test_x(self): self.fail('no')\n")
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertIn("failed: test_x", bad.stdout)
        good = self.run_module("import unittest\nclass T(unittest.TestCase):\n    def test_x(self): pass\n")
        self.assertEqual(good.returncode, 0, good.stdout + good.stderr)

    def test_a_missing_module_is_a_failure_not_a_pass(self):
        r = subprocess.run([sys.executable, str(SCRIPT), "no_such_module_xyz"], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)


class NoHiddenStatusInTheRepo(unittest.TestCase):
    def test_the_documented_test_commands_are_not_piped_through_tail_or_grep(self):
        import run_status
        root = HERE.parent
        bad = []
        for f in [root / "SKILL.md", *sorted((root / "references").glob("*.md"))]:
            for n, line in enumerate(f.read_text().splitlines(), 1):
                if "unittest" in line and run_status.lint(line):
                    bad.append(f"{f.name}:{n}")
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
