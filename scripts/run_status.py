#!/usr/bin/env python3
"""Command status that cannot be hidden by a pipe.

`native_build.py ... | tail -3` exits with tail's status, so a failed build reads as success. Two tools:

  run     run ONE command (argv, no shell), keep the full output in a log, show a bounded tail, and exit with the
          command's own status (a signal N exits 128+N, a timeout exits 124). A status record is written next to
          the log, so a later reader can tell what happened without rerunning anything.
  lint    read shell text (a command line or script) and name every pipeline whose failure would be hidden:
          a pipe without pipefail, and `cmd; echo ok` style chains that discard the status. Exit 2 on findings.

    python3 scripts/run_status.py run [--log FILE] [--tail 20] [--timeout S] -- CMD ARG...
    python3 scripts/run_status.py lint FILE | -c 'shell text'

Exit codes of `run` are the command's; `run` itself fails with 125 when it cannot start the command.
"""
import argparse
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time
from collections import deque
from pathlib import Path

START_FAILED = 125
TIMED_OUT = 124
# commands that exist to reduce or reshape another command's output, and so commonly hide its status
REDUCERS = {"tail", "head", "cut", "grep", "egrep", "sed", "awk", "tee", "sort", "uniq", "wc", "tr", "less", "more", "cat"}


def run(argv, log=None, tail=20, timeout=None, out=sys.stderr):
    """Run argv; returns (status, record). The log holds everything; `out` receives only the last `tail` lines."""
    log = Path(log) if log else None
    if log:
        log.parent.mkdir(parents=True, exist_ok=True)
    t0, last = time.time(), deque(maxlen=max(1, tail))
    try:
        p = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                             start_new_session=True)
    except OSError as e:
        rec = dict(argv=argv, status=START_FAILED, error=str(e), log=str(log) if log else None)
        _record(log, rec)
        return START_FAILED, rec
    timed_out = False
    sink = log.open("w") if log else None
    import threading

    def pump():
        try:
            for line in p.stdout:
                last.append(line.rstrip("\n"))
                if sink:
                    sink.write(line)
                    sink.flush()
        except (OSError, ValueError):
            pass
    th = threading.Thread(target=pump, daemon=True)
    th.start()

    def kill():
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    try:
        try:
            p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            kill()
            p.wait()
        th.join(5)                    # a grandchild holding the pipe open must not hold the status hostage
    except BaseException:
        kill()                        # an interrupt must not orphan the build
        p.wait()
        _record(log, dict(argv=argv, status=130, interrupted=True, log=str(log) if log else None, tail=list(last)))
        raise
    finally:
        if sink:
            sink.close()
    rc = p.returncode
    status = TIMED_OUT if timed_out else (128 - rc if rc < 0 else rc)
    rec = dict(argv=argv, status=status, signal=-rc if rc < 0 and not timed_out else None, timed_out=timed_out,
               seconds=round(time.time() - t0, 2), log=str(log) if log else None, tail=list(last))
    _record(log, rec)
    for line in last:
        print(line, file=out)
    print(f"[run_status] exit {status}" + (" (timed out)" if timed_out else "") + (f" log {log}" if log else ""), file=out)
    return status, rec


def _record(log, rec):
    if log:
        log.with_suffix(log.suffix + ".status.json").write_text(json.dumps(rec, indent=1))


# ---- lint ----
def _statements(text):
    """Split shell text into logical lines, dropping comments; line numbers kept."""
    out, buf, start = [], "", 0
    for n, raw in enumerate(text.splitlines(), 1):
        line = re.sub(r"(^|\s)#.*$", "", raw).rstrip()
        if not buf:
            start = n
        if line.endswith("\\"):
            buf += line[:-1] + " "
            continue
        buf += line
        if buf.strip():
            out.append((start, buf.strip()))
        buf = ""
    return out


def _pipeline_parts(stmt):
    """The segments of the top-level pipelines in a statement, ignoring pipes inside quotes and `||`."""
    parts, cur, quote, i = [], "", None, 0
    while i < len(stmt):
        ch = stmt[i]
        if quote:
            cur += ch
            if ch == quote and stmt[i - 1] != "\\":
                quote = None
        elif ch in "\"'":
            quote = ch
            cur += ch
        elif ch == "|" and stmt[i:i + 2] == "||":
            cur += "||"
            i += 1
        elif ch == "|" and stmt[i:i + 2] != "|&":
            parts.append(cur)
            cur = ""
        else:
            cur += ch
        i += 1
    parts.append(cur)
    return parts


def lint(text):
    """Findings for shell text: [{line, id, problem, fix}]."""
    findings = []
    pipefail = bool(re.search(r"\bset\s+(?:-\w+\s+)*-\w*o\s+pipefail|\bset\s+-\w*o\s+pipefail", text)
                    or "set -o pipefail" in text)
    for n, stmt in _statements(text):
        if stmt.startswith(("#", "set ", "echo ", "printf ")) and "|" not in stmt:
            continue
        parts = _pipeline_parts(stmt)
        if len(parts) > 1 and not pipefail:
            later = [p.strip().split()[0] for p in parts[1:] if p.strip()]
            hides = [c for c in later if os.path.basename(c) in REDUCERS]
            findings.append(dict(line=n, id="pipe-hides-status",
                                 problem=("the status of the first command is discarded: the pipeline exits with "
                                          f"{'`' + hides[-1] + '`' if hides else 'its last command'}"),
                                 fix="run it with run_status.py (log + tail, true exit status), or `set -o pipefail`"))
        m = re.search(r"(?<![|&;])\s*;\s*(echo|printf)\b.*\b(done|ok|success|finished|complete)", stmt, re.I)
        if m:
            findings.append(dict(line=n, id="status-discarded", problem="a success message follows the command "
                                 "regardless of its status", fix="use `&&`, or check `$?` before reporting"))
    return findings


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--log")
    r.add_argument("--tail", type=int, default=20)
    r.add_argument("--timeout", type=float)
    r.add_argument("command", nargs=argparse.REMAINDER)
    l = sub.add_parser("lint")
    l.add_argument("file", nargs="?")
    l.add_argument("-c", dest="text")
    a = ap.parse_args(argv)
    if a.cmd == "run":
        cmd = a.command[1:] if a.command[:1] == ["--"] else a.command
        if not cmd:
            ap.error("no command given (after --)")
        return run(cmd, a.log, a.tail, a.timeout)[0]
    text = a.text if a.text is not None else Path(a.file).read_text() if a.file else sys.stdin.read()
    found = lint(text)
    for f in found:
        print(f"line {f['line']}: {f['id']}: {f['problem']} -> {f['fix']}")
    print("command status: " + (f"{len(found)} finding(s)" if found else "clean"))
    return 2 if found else 0


if __name__ == "__main__":
    sys.exit(main())
