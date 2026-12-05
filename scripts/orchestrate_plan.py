#!/usr/bin/env python3
"""Intelligent orchestration as a default capability: decide, from the tasks and the workstation, WHO does what, with
which model and effort, in what order, how many at once, and what must not be repeated.

It plans; it does not spawn anything, so any harness (Claude Code, Codex) can follow the plan with its own agent
mechanism. Standard library only (host memory comes from host_memory.py, read-only).

    orchestrate_plan.py plan TASKS.json [--policy POLICY.json] [--json]
    orchestrate_plan.py limits [--json]                      the concurrency the workstation can carry right now

TASKS.json: a list of {id, title, kind, complexity?, files?, novel?, risk?, ambiguity?, deep_reasoning?,
needs_premiere?, depends_on?: [ids], key?, output?, inputs_hash?, output_hash?, tokens?}.
  kind        research | review | implement | test | docs | mechanical | premiere
  complexity  low | medium | high; inferred from the signals when absent
  key         identity of the work: tasks with the same key are one task (the later ones are dropped)
  output      a file the task produces; with `inputs_hash` equal to `output_hash` the task is already done and skipped

Rules (the defaults; POLICY.json may change tiers, models and limits):
  * Routine work runs on the routine tier at medium effort. The complex tier is for genuinely complex problems: high
    complexity from novelty or risk across several files, or `deep_reasoning`. Mechanical work runs at low effort.
  * Premiere work is the lease holder's alone: it is `inline` and serial, never delegated, never concurrent.
  * Concurrency never exceeds `max_workers` (default 3), and shrinks with the workstation: one fewer for a memory
    warning, none beyond the orchestrator when pressure is critical or swap is heavy, and at most cpu_count // 2.
  * Small tasks run inline (delegating costs more than doing). Delegated workers return a conclusion, not a
    transcript, and read a bounded number of files.
  * No polling: wait for completion notifications; a heartbeat is a long fallback only (>= 1200 s).
  * Every delegated worker is recorded in the session task ledger (`session.py task`), so an abandoned or orphaned one
    is found and reclaimed rather than left running.
"""
import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

DEFAULT_POLICY = {
    "max_workers": 3,
    "tiers": {"routine": {"model": "sonnet", "effort": "medium"}, "complex": {"model": "opus", "effort": "medium"},
              "mechanical": {"model": "sonnet", "effort": "low"}},
    "inline_tokens": 4000,              # at or below this a task is done in place
    "files_for_complex": 3,
    "worker_files_max": 8,
    "heartbeat_seconds": 1200,
}
KINDS = {"research", "review", "implement", "test", "docs", "mechanical", "premiere"}


class PlanError(Exception):
    pass


def policy_with(overrides=None):
    p = json.loads(json.dumps(DEFAULT_POLICY))
    for k, v in (overrides or {}).items():
        if isinstance(v, dict) and isinstance(p.get(k), dict):
            for kk, vv in v.items():
                p[k][kk] = {**p[k].get(kk, {}), **vv} if isinstance(vv, dict) else vv
        else:
            p[k] = v
    return p


def workstation(sample=None, cpus=None):
    """{pressure, swap_gb, cpus}; `sample` is a host_memory sample (tests inject one)."""
    if sample is None:
        try:
            import host_memory
            sample = host_memory.sample_host()
        except Exception:
            sample = {}
    return dict(pressure=sample.get("pressure"), swap_gb=(sample.get("swap_used_mb") or 0) / 1024.0,
                cpus=cpus or os.cpu_count() or 2, observed=sample.get("pressure") is not None)


def concurrency(ws, pol):
    """(workers, reasons): how many delegated workers may run at once."""
    n, why = int(pol["max_workers"]), []
    n = min(n, max(1, ws["cpus"] // 2))
    if n < pol["max_workers"]:
        why.append(f"{ws['cpus']} CPUs allow {n}")
    p = ws.get("pressure")
    if p is not None and p >= 4:
        return 0, why + ["memory pressure is critical: no workers beyond the orchestrator"]
    if ws["swap_gb"] >= 4:
        return 0, why + [f"swap use {ws['swap_gb']:.1f} GB: no workers beyond the orchestrator"]
    if p is not None and p >= 2:
        n = max(0, n - 1)
        why.append("memory pressure is at warning: one fewer worker")
    if not ws.get("observed"):
        n = min(n, 1)
        why.append("the host could not be observed: one worker at most")
    return n, why


def classify(t, pol):
    kind = t.get("kind", "implement")
    if kind not in KINDS:
        raise PlanError(f"task {t.get('id')}: unknown kind {kind!r}")
    if kind == "premiere" or t.get("needs_premiere"):
        return "inline-premiere", "the lease holder alone drives Premiere"
    if kind == "mechanical" or t.get("complexity") == "low":
        return "mechanical", "mechanical or low-complexity work"
    files = int(t.get("files") or 0)
    inferred = ("high" if (t.get("novel") or t.get("risk")) and files >= pol["files_for_complex"] else "medium")
    level = t.get("complexity") or inferred
    if t.get("deep_reasoning") or level == "high":
        return "complex", "high complexity" + (" (deep reasoning requested)" if t.get("deep_reasoning") else
                                               " from novelty or risk across several files")
    return "routine", "routine work"


def waves(tasks):
    ids = {t["id"] for t in tasks}
    deps = {t["id"]: [d for d in t.get("depends_on") or []] for t in tasks}
    for tid, ds in deps.items():
        for d in ds:
            if d not in ids:
                raise PlanError(f"task {tid} depends on {d!r}, which is not in the plan (or was skipped as done)")
    done, out = set(), []
    left = dict(deps)
    while left:
        ready = sorted(t for t, ds in left.items() if all(d in done for d in ds))
        if not ready:
            raise PlanError("the task dependencies contain a cycle: " + ", ".join(sorted(left)))
        out.append(ready)
        done |= set(ready)
        for t in ready:
            del left[t]
    return out


def plan(tasks, ws=None, pol=None):
    pol = pol or policy_with()
    ws = ws or workstation()
    skipped, kept, seen = [], [], {}
    for t in tasks:
        if "id" not in t:
            raise PlanError("every task needs an id")
        if t.get("key") is not None and t["key"] in seen:
            skipped.append(dict(id=t["id"], reason=f"the same work as {seen[t['key']]} (key {t['key']!r})"))
            continue
        if t.get("key") is not None:
            seen[t["key"]] = t["id"]
        if t.get("output") and t.get("inputs_hash") is not None and t.get("inputs_hash") == t.get("output_hash"):
            skipped.append(dict(id=t["id"], reason=f"{t['output']} is already current for these inputs"))
            continue
        kept.append(t)
    skipped_ids = {s["id"] for s in skipped}
    for t in kept:                                          # a skipped dependency is satisfied, not missing
        t["depends_on"] = [d for d in t.get("depends_on") or [] if d not in skipped_ids]
    workers, why = concurrency(ws, pol)
    ordered = waves(kept)
    by_id = {t["id"]: t for t in kept}
    assign = {}
    for t in kept:
        tier, because = classify(t, pol)
        small = int(t.get("tokens") or 0) and int(t["tokens"]) <= pol["inline_tokens"]
        if tier == "inline-premiere":
            strategy, spec = "inline", {"model": "orchestrator", "effort": "as the orchestrator"}
        else:
            spec = pol["tiers"]["mechanical" if tier == "mechanical" else tier]
            strategy = "inline" if (small or workers == 0) else "subagent"
            if workers == 0:
                because += "; the workstation cannot carry a worker now, so it runs in place"
            elif small:
                because += "; small enough to do in place"
        assign[t["id"]] = dict(strategy=strategy, tier=tier, model=spec["model"], effort=spec["effort"], why=because,
                               context=dict(files_max=pol["worker_files_max"], returns="a conclusion, not a transcript",
                                            paste_logs=False) if strategy == "subagent" else None)
    schedule = []
    for w in ordered:
        inline = [i for i in w if assign[i]["strategy"] == "inline"]
        deleg = [i for i in w if assign[i]["strategy"] == "subagent"]
        batches = [deleg[i:i + max(1, workers)] for i in range(0, len(deleg), max(1, workers))]
        schedule.append(dict(inline_first=inline, delegated_batches=batches))
    return dict(workstation=ws, max_concurrent_workers=workers, concurrency_reasons=why, waves=schedule,
                assignments=assign, skipped=skipped,
                waiting=dict(poll=False, heartbeat_seconds=pol["heartbeat_seconds"],
                             rule="wait for completion notifications; a heartbeat is a long fallback only"),
                ledger="record every delegated worker with `session.py task` so an orphan is found and reclaimed")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("tasks")
    p.add_argument("--policy")
    p.add_argument("--json", action="store_true")
    l = sub.add_parser("limits")
    l.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    pol = policy_with(json.loads(Path(a.policy).read_text()) if getattr(a, "policy", None) else None)
    try:
        if a.cmd == "limits":
            ws = workstation()
            n, why = concurrency(ws, pol)
            out = dict(max_concurrent_workers=n, reasons=why, workstation=ws)
            print(json.dumps(out, indent=1) if a.json else f"workers: {n}" + "".join(f"\n  {w}" for w in why))
            return 0
        res = plan(json.loads(Path(a.tasks).read_text()), pol=pol)
    except PlanError as e:
        print(f"plan error: {e}", file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps(res, indent=1))
    else:
        print(f"workers at once: {res['max_concurrent_workers']}" + "".join(f" ({w})" for w in res["concurrency_reasons"]))
        for i, w in enumerate(res["waves"], 1):
            print(f"wave {i}: inline {w['inline_first']} | delegated {w['delegated_batches']}")
        for tid, x in res["assignments"].items():
            print(f"  {tid}: {x['strategy']} {x['model']}/{x['effort']} ({x['why']})")
        for s in res["skipped"]:
            print(f"  skipped {s['id']}: {s['reason']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
