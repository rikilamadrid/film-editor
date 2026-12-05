#!/usr/bin/env python3
"""Build receipts: measured from a real child process (memory, disk, journal, exit status), never canned numbers,
except where the host figure itself must be controlled (pressure, swap). No application is touched.

    python3 tests/test_build_receipt.py
"""
import json
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
import build_receipt as br  # noqa: E402

CHILD = textwrap.dedent("""
    import json, sys, time
    out, journal, code = sys.argv[1], sys.argv[2], int(sys.argv[3])
    block = bytearray(80 * 1024 * 1024)            # 80 MB resident
    for i in range(0, len(block), 4096):
        block[i] = 1
    with open(out, "wb") as fh:
        fh.write(b"x" * 300000)
    with open(journal, "a") as fh:
        for ev in ("intent", "done", "intent", "done", "save"):
            fh.write(json.dumps({"ev": ev}) + "\\n")
    time.sleep(1.2)
    sys.exit(code)
""")


class Run(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        (self.d / "watch").mkdir()
        self.child = self.d / "child.py"
        self.child.write_text(CHILD)
        self.journal = self.d / "build.jsonl"
        self.journal.write_text(json.dumps({"ev": "earlier"}) + "\n")     # before the run: not counted

    def tearDown(self):
        self.tmp.cleanup()

    def cmd(self, code=0):
        return [sys.executable, str(self.child), str(self.d / "watch" / "out.bin"), str(self.journal), str(code)]

    def test_measures_a_real_child(self):
        r = br.run(self.cmd(3), "synthetic", watch=[str(self.d / "watch")], journals=[str(self.journal)],
                   interval=0.2)
        self.assertEqual(r["exit_code"], 3)
        self.assertGreaterEqual(r["wall_s"], 1.2)
        self.assertIsNotNone(r["peak_rss_mb"])
        self.assertGreater(r["peak_rss_mb"], 60)                  # the 80 MB block, sampled
        self.assertEqual(r["disk"][str(self.d / "watch")]["growth"], 300000)
        j = r["journal"][str(self.journal)]
        self.assertEqual(j["records"], 5)
        self.assertEqual(j["by_ev"], {"done": 2, "intent": 2, "save": 1})
        self.assertIn("tokens", r["not_measured"])

    def test_unreadable_host_figures_are_null_not_guessed(self):
        r = br.run([sys.executable, "-c", "pass"], "synthetic", interval=0.2,
                   sample=lambda: {"pressure": None, "swap_used_mb": None, "apps": {}}, tree=lambda pid: None)
        self.assertIsNone(r["pressure_max"])
        self.assertIsNone(r["swap_mb"])
        self.assertIsNone(r["peak_rss_mb"])
        self.assertIn("peak_rss_mb", r["not_measured"])

    def test_swap_and_pressure_from_samples(self):
        samples = iter([{"pressure": 1, "swap_used_mb": 100.0, "apps": {"Editor": 10.0}},
                        {"pressure": 2, "swap_used_mb": 400.0, "apps": {"Editor": 900.0}}]
                       + [{"pressure": 1, "swap_used_mb": 250.0, "apps": {"Editor": 20.0}}] * 100)
        r = br.run([sys.executable, "-c", "import time; time.sleep(0.5)"], "synthetic", apps=["Editor"],
                   interval=0.1, sample=lambda: next(samples))
        self.assertEqual(r["pressure_max"], 2)
        self.assertEqual(r["swap_mb"], {"start": 100.0, "peak": 400.0, "end": 250.0, "growth": 150.0})
        self.assertEqual(r["apps_peak_rss_mb"], {"Editor": 900.0})


class Cli(unittest.TestCase):
    def test_exit_status_passes_through_and_compare(self):
        with tempfile.TemporaryDirectory() as d:
            script = str(SKILL / "scripts" / "build_receipt.py")
            out_a, out_b = Path(d, "a.json"), Path(d, "b.json")
            p = subprocess.run([sys.executable, script, "run", "--backend", "a", "--out", str(out_a), "--",
                                sys.executable, "-c", "import sys; sys.exit(5)"], capture_output=True, text=True)
            self.assertEqual(p.returncode, 5)
            p = subprocess.run([sys.executable, script, "run", "--backend", "b", "--out", str(out_b), "--",
                                sys.executable, "-c", "import os, signal; os.kill(os.getpid(), signal.SIGTERM)"],
                               capture_output=True, text=True)
            self.assertEqual(p.returncode, 128 + 15)
            rows = json.loads(subprocess.run([sys.executable, script, "compare", str(out_a), str(out_b), "--json"],
                                             capture_output=True, text=True, check=True).stdout)
            self.assertEqual([(r["backend"], r["exit"]) for r in rows], [("a", 5), ("b", -15)])

    def test_usage_errors(self):
        script = str(SKILL / "scripts" / "build_receipt.py")
        p = subprocess.run([sys.executable, script, "run", "--backend", "a", "--out", "x.json"],
                           capture_output=True, text=True)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("command after --", p.stderr)


if __name__ == "__main__":
    unittest.main()
