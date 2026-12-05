#!/usr/bin/env python3
"""Intelligent orchestration as a default capability: decide, from the tasks and the workstation, WHO does what, with
which model and effort, in what order, how many at once, and what must not be repeated.

It plans; it does not spawn anything, so any harness (Claude Code, Codex) can follow the plan with its own agent
mechanism. Standard library only (host memory comes from host_memory.py, read-only).

    orchestrate_plan.py plan TASKS.json [--policy POLICY.json] [--routing R.json] [--json]
    orchestrate_plan.py limits [--json]                      the concurrency the workstation can carry right now
    orchestrate_plan.py dispatch TASKS.json --project ROOT [--phase ID] [--routing R.json] [--state FILE]
    orchestrate_plan.py next|status [--state FILE | --project ROOT --phase ID]
    orchestrate_plan.py start|done|fail ID [--state FILE] [--worker-id W] [--summary TEXT]

session.py is the one authority for routing and for what ran. Model and effort come from `session.py`'s routing
(`phase_route`: the harness-discovered options in --routing, "unknown" when none are given, never invented); the
number of workers is the phase's `max_workers` in the session task ledger; and every worker is recorded ONLY through
`session.py task dispatch` / `complete-worker`, so its per-phase worker cap, output-ownership, run-identity and
evidence checks apply. Progress (pending, running, done, failed) is always read from those records. The `--state`
file holds only the static plan (items, waves, prompts, which phase it belongs to); it never stores progress.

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
  * Every worker is recorded in the session task ledger (`session.py task dispatch`), so an abandoned or orphaned one
    is found and reclaimed rather than left running.
"""
import argparse
import contextlib
import io
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

DEFAULT_POLICY = {
    "max_workers": 3,
    # a tier only names session's routing profile; the model and effort come from session.phase_route
    "tiers": {"routine": {"profile": "standard"}, "complex": {"profile": "complex"}, "mechanical": {"profile": "mechanical"}},
    "inline_tokens": 4000,              # at or below this a task is done in place
    "files_for_complex": 3,
    "worker_files_max": 8,
    "heartbeat_seconds": 1200,
}
KINDS = {"research", "review", "implement", "test", "docs", "mechanical", "premiere"}


class PlanError(Exception):
    pass


def session_module():
    import session
    return session


UNKNOWN_ROUTE = ("unknown", "unknown")


def make_route(routing=None, harness=None, model=None, effort=None):
    """route(profile) -> (model, effort) by session.phase_route, the one routing authority. Without discovered options
    (routing=None) both are "unknown": nothing is invented here."""
    if not routing and not (model or effort):
        return lambda profile: UNKNOWN_ROUTE
    session = session_module()
    name = harness or session.environment()["harness"]

    def route(profile):
        ns = argparse.Namespace(routing=routing, model=model, effort=effort, profile=profile)
        try:
            got = session.phase_route(ns, name)
        except (ValueError, OSError) as e:
            raise PlanError(f"routing: {e}")
        return got["requested_model"], got["requested_effort"]
    return route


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


def plan(tasks, ws=None, pol=None, route=None):
    pol = pol or policy_with()
    route = route or make_route()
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
            strategy, spec = "inline", {"model": "orchestrator", "effort": "as the orchestrator", "profile": "standard"}
        else:
            profile = pol["tiers"]["mechanical" if tier == "mechanical" else tier]["profile"]
            spec = dict(zip(("model", "effort"), route(profile)), profile=profile)
            strategy = "inline" if (small or workers == 0) else "subagent"
            if workers == 0:
                because += "; the workstation cannot carry a worker now, so it runs in place"
            elif small:
                because += "; small enough to do in place"
        assign[t["id"]] = dict(strategy=strategy, tier=tier, model=spec["model"], effort=spec["effort"],
                               profile=spec["profile"], why=because,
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
                ledger="every worker is recorded through `session.py task dispatch` so an orphan is found and reclaimed")


# ---- from plan to execution: dispatch, next, start, done, status (the contract Studio Experience reads) ----
SCHEMA = "orchestration/1"
HOSTS = {"claude-code": dict(mechanism="Agent tool", spawn="Agent(subagent_type='general-purpose', model=<model>, "
                                                        "run_in_background=true, prompt=<prompt>)",
                             wait="completion notification; never poll"),
         "codex": dict(mechanism="Codex sub-agent", spawn="spawn one sub-agent per task with the prompt",
                       wait="completion message; never poll"),
         "none": dict(mechanism="sequential fallback", spawn="do the task yourself, in dependency order, one at a time",
                      wait="n/a")}
DEFAULT_PHASE = "orchestration"


def detect_host(env=None):
    env = os.environ if env is None else env
    if env.get("CLAUDECODE") or env.get("CLAUDE_CODE_ENTRYPOINT"):
        return "claude-code"
    if env.get("CODEX_HOME") or env.get("CODEX_SANDBOX") or env.get("CODEX_THREAD_ID"):
        return "codex"
    return "none"


def default_output(phase, tid):
    return f"orchestration/{phase}/{tid}.md"


def run_id(phase, tid):
    return f"{phase}.{tid}"


def worker_prompt(t, a, pol, output):
    model = "" if a["model"] in ("unknown", "orchestrator") else f"Model {a['model']}, effort {a['effort']}."
    return (f"Task {t['id']}: {t.get('title') or t['id']}. Read at most {pol['worker_files_max']} files. Return a "
            "conclusion (what you found or changed, files touched, anything blocked), not a transcript. Do not touch "
            "Premiere, a .prproj, a lease or a live Adobe application. Do not merge, release or install. "
            f"Write your conclusion to {output}: it is the one output you own. {model}").strip()


def dispatch(tasks, host="auto", ws=None, pol=None, env=None, route=None, phase=DEFAULT_PHASE):
    """Pure planning: the run's items. Nothing is recorded here; the CLI records workers through session.py."""
    pol = pol or policy_with()
    host = detect_host(env) if host == "auto" else host
    if host not in HOSTS:
        raise PlanError(f"unknown host {host!r}")
    res = plan([dict(t) for t in tasks], ws=ws, pol=pol, route=route)
    sequential = host == "none"
    by_id = {t["id"]: t for t in tasks}
    items = {}
    for wi, w in enumerate(res["waves"], 1):
        for tid in w["inline_first"] + [i for b in w["delegated_batches"] for i in b]:
            a = res["assignments"][tid]
            mode = "inline" if sequential or a["strategy"] == "inline" else "delegate"
            output = by_id[tid].get("output") or default_output(phase, tid)
            if mode == "inline":
                model, effort = "orchestrator", "as the orchestrator"      # the orchestrator's own; recorded unknown
            else:
                model, effort = a["model"], a["effort"]
            items[tid] = dict(id=tid, wave=wi, mode=mode, model=model, effort=effort, profile=a["profile"],
                              why=a["why"], depends_on=by_id[tid].get("depends_on") or [], status="pending",
                              output=output, tokens=int(by_id[tid].get("tokens") or 0) or None,
                              prompt=worker_prompt(by_id[tid], a, pol, output) if mode == "delegate" else None)
    return dict(schema=SCHEMA, host=host, host_call=HOSTS[host],
                fallback=("delegation is unavailable here: every task runs inline in dependency order, one at a time"
                          if sequential else None),
                max_concurrent=1 if sequential else max(1, res["max_concurrent_workers"]),
                skipped=res["skipped"], waiting=res["waiting"], items=items)


def runnable(state):
    items = state["items"]
    running = [i for i in items.values() if i["status"] == "running"]
    room = state["max_concurrent"] - len(running)
    out, inline_busy = [], any(i["mode"] == "inline" for i in running)
    for i in sorted(items.values(), key=lambda x: (x["wave"], x["id"])):
        if i["status"] != "pending" or any(items[d]["status"] != "done" for d in i["depends_on"] if d in items):
            continue
        if any(items[d]["status"] == "failed" for d in i["depends_on"] if d in items):
            continue
        if i["mode"] == "inline":
            if not inline_busy and not out and not running:
                out.append(i["id"])
                inline_busy = True
        elif room > 0 and not inline_busy:
            out.append(i["id"])
            room -= 1
    return out


def status(state):
    c = {}
    for i in state["items"].values():
        c[i["status"]] = c.get(i["status"], 0) + 1
    out = dict(schema=SCHEMA, host=state["host"], total=len(state["items"]), counts=c, next=runnable(state),
               blocked=[i["id"] for i in state["items"].values() if i["status"] == "pending"
                        and any(state["items"][d]["status"] == "failed" for d in i["depends_on"] if d in state["items"])],
               complete=all(i["status"] == "done" for i in state["items"].values()))
    if state.get("phase"):
        out.update(phase=state["phase"], project=state.get("project"), max_concurrent=state["max_concurrent"])
    return out


# ---- the session task ledger is the only record of what ran ----
def session_task(project, action, *argv, harness=None):
    """Run `session.py task ACTION` in this process; (exit code, its output). Every check session makes applies."""
    session = session_module()
    args = ["session.py"] + (["--harness", harness] if harness else []) + ["task", action, "--project", str(project), *argv]
    buf, old = io.StringIO(), sys.argv
    sys.argv = args
    try:
        with contextlib.redirect_stdout(buf):
            code = session.main()
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else 2
    finally:
        sys.argv = old
    return code or 0, buf.getvalue().strip()


def phase_record(project, phase):
    session = session_module()
    data = session.load(session.tasks_path(project), {"tasks": {}}) or {}
    return (data.get("tasks") or {}).get(phase)


def run_status(run):
    return {"running": "running", "done": "done"}.get(run["status"], "failed") if run else "pending"


def live(pl):
    """The plan joined with the session records: statuses and the worker cap are read, never stored."""
    state = json.loads(json.dumps(pl))
    if not state["items"]:
        state["max_concurrent"] = 1
        return state
    task = phase_record(pl["project"], pl["phase"])
    if not task or not task.get("phase"):
        raise PlanError(f"phase {pl['phase']!r} is not recorded in the session task ledger of {pl['project']}")
    runs = task["phase"]["runs"]
    for tid, i in state["items"].items():
        i["status"] = run_status(runs.get(run_id(pl["phase"], tid)))
    state["max_concurrent"] = min(task["phase"]["max_workers"], 1 if pl["host"] == "none" else 10 ** 6)
    return state


def plan_file_default(project, phase):
    return Path(project) / ".film-editor" / "orchestration" / f"{phase}.plan.json"


def load_plan(path):
    return json.loads(Path(path).read_text())


def save_plan(path, pl):
    """The static plan only. Progress is never written here."""
    pl = json.loads(json.dumps(pl))
    for i in pl["items"].values():
        i.pop("status", None)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(str(path) + ".tmp")
    tmp.write_text(json.dumps(pl, indent=1))
    os.replace(tmp, path)


def start_item(pl, tid, worker_id=None, harness=None):
    state = live(pl)
    if tid not in state["items"]:
        raise PlanError(f"no task {tid!r}")
    i = state["items"][tid]
    if i["status"] != "pending":
        raise PlanError(f"{tid} is {i['status']}, cannot start")
    waiting = [d for d in i["depends_on"] if d in state["items"] and state["items"][d]["status"] != "done"]
    if waiting:
        raise PlanError(f"{tid} waits for {', '.join(waiting)}")
    delegated = i["mode"] == "delegate"
    argv = ["--id", pl["phase"], "--run-id", run_id(pl["phase"], tid),
            "--worker-id", worker_id or f"{pl['host']}-{tid}",
            "--mechanism", HOSTS[pl["host"]]["mechanism"] if delegated else "inline",
            "--files", i["output"], "--profile", i["profile"]]
    if delegated and pl.get("routing"):
        argv += ["--routing", pl["routing"]]
        argv += ["--model", pl["model"]] if pl.get("model") else []
        argv += ["--effort", pl["effort"]] if pl.get("effort") else []
    if i.get("tokens"):
        argv += ["--budget-tokens", str(i["tokens"])]
    code, out = session_task(pl["project"], "dispatch", *argv, harness=harness)
    if code != 0:
        raise PlanError(f"session refused the worker: {out}")


def finish_item(pl, tid, outcome, summary=None, reuse=False, harness=None):
    state = live(pl)
    if tid not in state["items"]:
        raise PlanError(f"no task {tid!r}")
    i = state["items"][tid]
    if i["status"] != "running":
        raise PlanError(f"{tid} is {i['status']}, cannot become {'done' if outcome == 'done' else 'failed'}")
    rid = run_id(pl["phase"], tid)
    worker = phase_record(pl["project"], pl["phase"])["phase"]["runs"][rid]["worker_id"]
    argv = ["--id", pl["phase"], "--run-id", rid, "--worker-id", worker, "--outcome", outcome]
    if outcome == "done":
        out = Path(pl["project"]) / i["output"]
        if out.is_symlink() or not (out.is_file() and out.stat().st_size):
            # session records evidence and checks it changed after dispatch; this tool never writes it for the worker
            raise PlanError(f"{tid}: the worker's output {i['output']} is missing or empty; the worker must write it "
                            "(a summary is not evidence). Nothing was recorded")
        argv += ["--evidence", i["output"]] + (["--reuse-evidence"] if reuse else [])
        argv += ["--note", summary[:500]] if summary else []
    else:
        argv += ["--note", (summary or "failed")[:500]]
    code, text = session_task(pl["project"], "complete-worker", *argv, harness=harness)
    if code != 0:
        raise PlanError(f"session refused the completion: {text}")


def begin_phase(pl, workers, harness=None):
    """Create the session phase (its worker cap and criteria) unless it is already running."""
    if not pl["items"]:
        return
    task = phase_record(pl["project"], pl["phase"])
    if task:
        if not task.get("phase") or task.get("status") == "done":
            raise PlanError(f"{pl['phase']!r} exists in the session task ledger and is not a running phase; use another --phase")
        return
    outputs = list(dict.fromkeys(i["output"] for i in pl["items"].values()))
    code, out = session_task(pl["project"], "start", "--id", pl["phase"], "--max-workers", str(workers),
                             "--criteria", *outputs, "--note", "orchestrated by orchestrate_plan.py", harness=harness)
    if code != 0:
        raise PlanError(f"session refused the phase: {out}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def routing_args(x):
        x.add_argument("--routing", help="JSON from harness discovery (harness, models, default_model), as session.py reads it")
        x.add_argument("--model")
        x.add_argument("--effort")
        x.add_argument("--harness", choices=["claude-code", "codex"])

    p = sub.add_parser("plan")
    p.add_argument("tasks")
    p.add_argument("--policy")
    p.add_argument("--json", action="store_true")
    routing_args(p)
    l = sub.add_parser("limits")
    l.add_argument("--json", action="store_true")
    d = sub.add_parser("dispatch", help="plan, create the session phase, then write the static plan with host-native "
                                        "delegation or the sequential fallback")
    d.add_argument("tasks")
    d.add_argument("--project", required=True)
    d.add_argument("--phase", default=DEFAULT_PHASE, help="session task id of the phase that records this run")
    d.add_argument("--state", help="the static plan file (default: PROJECT/.film-editor/orchestration/PHASE.plan.json)")
    d.add_argument("--host", default="auto", choices=["auto", *HOSTS])
    d.add_argument("--policy")
    d.add_argument("--max-workers", type=int, help="phase worker cap (never above what the workstation carries)")
    routing_args(d)
    for n in ("next", "status", "start", "done", "fail"):
        x = sub.add_parser(n)
        x.add_argument("--state", help="the plan file written by dispatch")
        x.add_argument("--project")
        x.add_argument("--phase", default=DEFAULT_PHASE)
        x.add_argument("--harness", choices=["claude-code", "codex"])
        if n in ("start", "done", "fail"):
            x.add_argument("id")
            x.add_argument("--summary")
        if n == "start":
            x.add_argument("--worker-id")
        if n == "done":
            x.add_argument("--reuse-evidence", action="store_true")
    a = ap.parse_args(argv)
    pol = policy_with(json.loads(Path(a.policy).read_text()) if getattr(a, "policy", None) else None)
    try:
        if a.cmd == "limits":
            ws = workstation()
            n, why = concurrency(ws, pol)
            out = dict(max_concurrent_workers=n, reasons=why, workstation=ws)
            print(json.dumps(out, indent=1) if a.json else f"workers: {n}" + "".join(f"\n  {w}" for w in why))
            return 0
        if a.cmd == "dispatch":
            routing = str(Path(a.routing).resolve()) if a.routing else None
            route = make_route(routing, a.harness, a.model, a.effort)
            st = dispatch(json.loads(Path(a.tasks).read_text()), a.host, pol=pol, route=route, phase=a.phase)
            project = str(Path(a.project).resolve())
            st.update(project=project, phase=a.phase, routing=routing, model=a.model, effort=a.effort)
            workers = max(1, min(st["max_concurrent"], a.max_workers) if a.max_workers else st["max_concurrent"])
            begin_phase(st, workers, a.harness)
            path = a.state or plan_file_default(project, a.phase)
            save_plan(path, st)
            print(json.dumps(dict(status(live(st)), host_call=st["host_call"], fallback=st["fallback"], plan_file=str(path)),
                             indent=1))
            return 0
        if a.cmd in ("next", "status", "start", "done", "fail"):
            path = a.state or (plan_file_default(Path(a.project).resolve(), a.phase) if a.project else None)
            if not path:
                raise PlanError("give --state, or --project and --phase")
            pl = load_plan(path)
            if a.project and str(Path(a.project).resolve()) != pl["project"]:
                raise PlanError(f"this plan belongs to {pl['project']}, not {a.project}")
            if a.cmd == "start":
                start_item(pl, a.id, a.worker_id, a.harness)
            elif a.cmd in ("done", "fail"):
                finish_item(pl, a.id, "done" if a.cmd == "done" else "failed", a.summary,
                            getattr(a, "reuse_evidence", False), a.harness)
            st = live(pl)
            if a.cmd == "next":
                print(json.dumps([dict(st["items"][i]) for i in runnable(st)], indent=1))
            else:
                print(json.dumps(status(st), indent=1))
            return 0
        route = make_route(str(Path(a.routing).resolve()) if a.routing else None, a.harness, a.model, a.effort)
        res = plan(json.loads(Path(a.tasks).read_text()), pol=pol, route=route)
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
