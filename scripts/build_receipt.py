#!/usr/bin/env python3
"""Build receipts: measured cost of one backend build, so backends are compared on evidence, never estimates.

Standard library only. It runs a build command unchanged, watches it from outside and writes a receipt. It never
signals, starts or stops any process other than the command it was given.

  build_receipt.py run --backend ID --out RECEIPT.json [--label TEXT] [--watch DIR ...] [--app NAME ...]
                       [--journal FILE.jsonl ...] [--interval S] -- COMMAND [ARGS ...]
  build_receipt.py compare RECEIPT.json [RECEIPT.json ...] [--json]

run measures:
  wall_s            monotonic wall clock of the command
  exit_code         the command's own exit status (also build_receipt's exit status, so a pipeline cannot hide it)
  peak_rss_mb       peak resident size of the command's whole process tree (sampled; a lower bound between samples)
  apps_peak_rss_mb  peak resident size per --app (e.g. an editing application driven over a connector)
  pressure_max      worst macOS memory pressure level seen (1 normal, 2 warning, 4 critical); null where unreadable
  swap_mb           {start, peak, end, growth}; null where unreadable
  disk              per --watch folder: bytes before, after and growth; free bytes of its volume before and after
  journal           per --journal file: records appended during the run and their counts by "ev" (native_build
                    journals one record before and one after each mutation, so these count application operations)
  not_measured      what this receipt does not know, with the reason (tool calls of an agent, tokens, manual steps)

Samples come from host_memory.sample_host (read-only sysctl and ps). Every unreadable figure is null, never guessed.
Exit: the command's exit status; 1 on a usage error before the command started.
"""
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import host_memory  # noqa: E402

SCHEMA = "splice87.build-receipt/1"


def tree_rss_mb(root_pid, run=host_memory._run):
    """Resident MB of root_pid and all its descendants, from one `ps` snapshot; None if ps is unreadable."""
    text = run(["ps", "-axo", "pid=,ppid=,rss="])
    if not text.strip():
        return None
    children, rss = {}, {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) != 3 or not all(p.isdigit() for p in parts):
            continue
        pid, ppid, kb = map(int, parts)
        children.setdefault(ppid, []).append(pid)
        rss[pid] = kb
    if root_pid not in rss:
        return None
    total, stack, seen = 0, [root_pid], set()
    while stack:
        pid = stack.pop()
        if pid in seen:
            continue
        seen.add(pid)
        total += rss.get(pid, 0)
        stack.extend(children.get(pid, []))
    return total / 1024.0


def folder_bytes(path):
    total = 0
    for root, _dirs, files in os.walk(path, followlinks=False):
        for name in files:
            try:
                st = os.lstat(os.path.join(root, name))
            except OSError:
                continue
            total += st.st_size
    return total


def free_bytes(path):
    try:
        st = os.statvfs(path)
    except OSError:
        return None
    return st.f_bavail * st.f_frsize


def journal_size(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def journal_delta(path, offset):
    counts, n = {}, 0
    try:
        with open(path, "rb") as fh:
            fh.seek(offset)
            for raw in fh:
                try:
                    rec = json.loads(raw)
                except ValueError:
                    continue
                n += 1
                ev = rec.get("ev", "?") if isinstance(rec, dict) else "?"
                counts[ev] = counts.get(ev, 0) + 1
    except OSError:
        return {"records": None, "by_ev": {}, "note": "journal unreadable"}
    return {"records": n, "by_ev": dict(sorted(counts.items()))}


def run(cmd, backend, label=None, watch=(), apps=(), journals=(), interval=0.5, sample=None, tree=tree_rss_mb):
    sample = sample or (lambda: host_memory.sample_host(tuple(apps) or host_memory.DEFAULT_APPS))
    before_disk = {w: (folder_bytes(w), free_bytes(w)) for w in watch}
    offsets = {j: journal_size(j) for j in journals}
    first = sample()
    pressures = [first.get("pressure")]
    swaps = [first.get("swap_used_mb")]
    app_peak = {a: (first.get("apps") or {}).get(a, 0.0) for a in apps}
    peak_tree = None
    t0 = time.monotonic()
    proc = subprocess.Popen(cmd)
    while True:
        try:
            code = proc.wait(timeout=interval)
            break
        except subprocess.TimeoutExpired:
            pass
        mb = tree(proc.pid)
        if mb is not None:
            peak_tree = mb if peak_tree is None else max(peak_tree, mb)
        s = sample()
        pressures.append(s.get("pressure"))
        swaps.append(s.get("swap_used_mb"))
        for a in apps:
            app_peak[a] = max(app_peak[a], (s.get("apps") or {}).get(a, 0.0))
    wall = time.monotonic() - t0
    last = sample()
    pressures.append(last.get("pressure"))
    swaps.append(last.get("swap_used_mb"))
    known_p = [p for p in pressures if p is not None]
    known_s = [s for s in swaps if s is not None]
    swap = None
    if known_s and swaps[0] is not None and swaps[-1] is not None:
        swap = {"start": swaps[0], "peak": max(known_s), "end": swaps[-1], "growth": round(swaps[-1] - swaps[0], 2)}
    disk = {}
    for w, (b0, f0) in before_disk.items():
        b1, f1 = folder_bytes(w), free_bytes(w)
        disk[w] = {"bytes_before": b0, "bytes_after": b1, "growth": b1 - b0, "free_before": f0, "free_after": f1}
    not_measured = {"agent_tool_calls": "counted by the host, not visible to a subprocess",
                    "tokens": "not visible to a subprocess",
                    "manual_interventions": "record them in the benchmark result, not here"}
    if peak_tree is None:
        not_measured["peak_rss_mb"] = f"the command ended before the first sample ({interval}s) or ps was unreadable"
    return {
        "schema": SCHEMA, "backend": backend, "label": label, "command": cmd,
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(time.time() - wall)),
        "wall_s": round(wall, 3), "exit_code": code,
        "peak_rss_mb": round(peak_tree, 1) if peak_tree is not None else None,
        "apps_peak_rss_mb": {a: round(v, 1) for a, v in app_peak.items()},
        "pressure_max": max(known_p) if known_p else None,
        "swap_mb": swap, "disk": disk,
        "journal": {j: journal_delta(j, off) for j, off in offsets.items()},
        "samples": len(pressures), "interval_s": interval, "not_measured": not_measured,
    }


def compare(receipts):
    rows = []
    for r in receipts:
        ops = sum((j.get("records") or 0) for j in r.get("journal", {}).values()) if r.get("journal") else None
        growth = sum(d["growth"] for d in r.get("disk", {}).values()) if r.get("disk") else None
        rows.append({"backend": r["backend"], "label": r.get("label"), "exit": r["exit_code"], "wall_s": r["wall_s"],
                     "journal_records": ops, "peak_rss_mb": r.get("peak_rss_mb"),
                     "swap_growth_mb": (r.get("swap_mb") or {}).get("growth"), "pressure_max": r.get("pressure_max"),
                     "disk_growth_bytes": growth})
    return rows


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd = []
    if "--" in argv:
        i = argv.index("--")
        argv, cmd = argv[:i], argv[i + 1:]
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="sub", required=True)
    r = sub.add_parser("run")
    r.add_argument("--backend", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--label")
    r.add_argument("--watch", action="append", default=[])
    r.add_argument("--app", action="append", default=[])
    r.add_argument("--journal", action="append", default=[])
    r.add_argument("--interval", type=float, default=0.5)
    c = sub.add_parser("compare")
    c.add_argument("receipts", nargs="+")
    c.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if a.sub == "compare":
        try:
            rows = compare([json.loads(Path(p).read_text()) for p in a.receipts])
        except (OSError, ValueError, KeyError) as exc:
            print(f"build_receipt: cannot read receipts: {exc}", file=sys.stderr)
            return 1
        if a.json:
            print(json.dumps(rows, indent=2))
        else:
            keys = list(rows[0]) if rows else []
            print("  ".join(keys))
            for row in rows:
                print("  ".join("-" if row[k] is None else str(row[k]) for k in keys))
        return 0
    if not cmd:
        ap.error("run needs a command after --")
    for w in a.watch:
        if not Path(w).is_dir():
            ap.error(f"--watch {w}: not a folder")
    if a.interval <= 0:
        ap.error("--interval must be positive")
    receipt = run(cmd, a.backend, a.label, a.watch, a.app, a.journal, a.interval)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".tmp")
    tmp.write_text(json.dumps(receipt, indent=2))
    os.replace(tmp, out)
    print(f"{a.backend}: exit {receipt['exit_code']}, {receipt['wall_s']} s, peak {receipt['peak_rss_mb']} MB -> {out}")
    code = receipt["exit_code"]
    return 128 - code if code < 0 else code         # killed by signal N -> 128+N, as a shell reports it


if __name__ == "__main__":
    sys.exit(main())
