#!/usr/bin/env python3
"""Run the regression suite, or one module in isolation, with a status nobody can hide.

    python3 scripts/run_tests.py [--log FILE] [--timeout S] [MODULE ...]      # no module: the whole suite

The exit status IS the test command's own status. The summary line is read from the log only to describe the run; a
disagreement between the two (exit 0 but no `OK` line or a `FAILED` line, or the reverse) exits 3 and says so, so a
filtered or truncated log can never turn into a pass. Never put this behind `| tail` or `| grep`; `run_status.py lint`
names those. Standard library only; reads no Adobe application.
"""
import argparse
import re
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_status  # noqa: E402

INCONSISTENT = 3


def summarise(text):
    ran = re.findall(r"^Ran (\d+) tests? in ([\d.]+)s", text, re.M)
    verdict = re.findall(r"^(OK|FAILED)(?: \(([^)]*)\))?", text, re.M)
    fails = re.findall(r"^(?:FAIL|ERROR): (\S+ \([^)]*\))", text, re.M)
    return dict(ran=int(ran[-1][0]) if ran else None, seconds=float(ran[-1][1]) if ran else None,
                verdict=verdict[-1][0] if verdict else None, detail=verdict[-1][1] if verdict else None, failed=fails)


def check(status, summary):
    """None when the exit status and the log agree, else why not."""
    v = summary["verdict"]
    if status == 0 and v != "OK":
        return f"exit status 0 but the log's verdict is {v!r}"
    if status != 0 and v == "OK":
        return f"exit status {status} but the log says OK"
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--log")
    ap.add_argument("--timeout", type=float)
    ap.add_argument("modules", nargs="*", help="e.g. tests.test_motion_vocabulary; none runs `discover -s tests`")
    a = ap.parse_args(argv)
    log = Path(a.log) if a.log else Path(tempfile.mkdtemp(prefix="fe-tests-")) / "tests.log"
    cmd = [sys.executable, "-m", "unittest"] + (a.modules or ["discover", "-s", "tests"])
    status, rec = run_status.run(cmd, log=log, tail=3, timeout=a.timeout)
    summary = summarise(log.read_text(errors="replace")) if log.is_file() else dict(verdict=None, failed=[], ran=None)
    print(f"tests: exit {status}; ran {summary['ran']}; {summary['verdict']}"
          + (f" ({summary['detail']})" if summary.get("detail") else "") + f"; log {log}")
    for f in summary["failed"]:
        print(f"  failed: {f}")
    why = check(status, summary)
    if why:
        print(f"tests: INCONSISTENT: {why}", file=sys.stderr)
        return INCONSISTENT
    return status


if __name__ == "__main__":
    sys.exit(main())
