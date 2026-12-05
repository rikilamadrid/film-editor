#!/usr/bin/env python3
"""Backend discovery and planning (SPLICE 87). Standard library only; launches nothing.

  backend_plan.py discover [--json]                          which backends are installed (paths, cheap --version)
  backend_plan.py plan --production EDIT.json [--prefer ID] [--change-backend REASON] [--project ROOT]
                       [--assume ID,ID] [--min-validation STATUS] [--json]
  backend_plan.py select ID [--project ROOT] [--production EDIT.json] [--change-backend REASON]
  backend_plan.py show [--project ROOT]                      the production's recorded backend

Capability negotiation, not a lowest common denominator: the primary backend (an editor or compositor) takes every
element it can realise itself; the rest go to the best available engine (kit-swift, web-render, ffmpeg-composite)
as an overlay the primary places; whatever nobody can do is refused with a reason. Capabilities come from
references/backends/*.json and an element is only offered at or above --min-validation (default `implemented`;
`researched` means nothing was ever run).

Nothing here ever changes a production's recorded backend. `plan` is read-only; only `select` writes
<project>/editing/backend.json, and a different recorded backend needs --change-backend REASON.

Exit codes: 0 ok; 3 refused (conflicting or unusable backend); 4 plan has elements nobody can realise; 2 usage.
"""
import argparse
import datetime
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
sys.path.insert(0, str(HERE))
import production_model as pm  # noqa: E402

MANIFESTS = SKILL / "references" / "backends"
SCHEMA = "splice87.backend/1"
CHOICE_SCHEMA = "splice87.backend-choice/1"
VALIDATION = ("researched", "implemented", "synthetic-tested", "render-validated", "native-tested", "production-proven")
VRANK = {v: i for i, v in enumerate(VALIDATION)}
KINDS = ("editor", "compositor", "creative-engine", "exporter")
PRIMARY_KINDS = ("editor", "compositor")
ENGINE_KINDS = ("creative-engine", "compositor")
METADATA_OPS = ("marker",)                      # not rendered: an unsupported marker is skipped, not refused
VERSION_TIMEOUT = 3

WHY = {   # plain words for doctor
    "premiere-native": "an editable Premiere timeline",
    "fablecut": "a free, editable timeline in your browser",
    "kdenlive-mlt": "a free editor project and a headless render (editing in its window is not reliable yet)",
    "web-render": "graphics drawn as web pages, such as kinetic type",
    "kit-swift": "the built-in titles, maps and photo collages",
    "ffmpeg-composite": "rendered transitions, previews and sound effects",
    "resolve-import": "a place to open a finished timeline by hand (SPLICE 87 does not drive it)",
}


class PlanError(Exception):
    """A refusal with a reason: a conflicting, unknown or unusable backend."""


# ---------------------------------------------------------------- manifests
def load_manifests(folder=None):
    out = {}
    for p in sorted(Path(folder or MANIFESTS).glob("*.json")):
        m = json.loads(p.read_text(encoding="utf-8"))
        out[m["id"]] = m
    return out


def validate_manifest(m):
    """-> problems (empty when the manifest honours the contract)."""
    probs = []
    if m.get("schema") != SCHEMA:
        probs.append(f"schema must be {SCHEMA}")
    if m.get("kind") not in KINDS:
        probs.append(f"kind must be one of {', '.join(KINDS)}")
    for k in ("id", "name", "summary"):
        if not isinstance(m.get(k), str) or not m[k]:
            probs.append(f"{k} must be a non-empty string")
    for k in ("evidence_basis", "dependencies", "native_editing", "rendering", "manual_interventions", "licence_notes"):
        if not isinstance(m.get(k), list):
            probs.append(f"{k} must be a list")
    for k in ("resources", "portability", "validation"):
        if not isinstance(m.get(k), dict):
            probs.append(f"{k} must be an object")
    ops = m.get("ops") or {}
    seen = set()
    for o in ops.get("supported", []):
        if o.get("op") in seen:
            probs.append(f"op {o.get('op')} listed twice")
        seen.add(o.get("op"))
        if o.get("editability") not in pm.EDITABILITY:
            probs.append(f"{o.get('op')}: editability must be one of {', '.join(pm.EDITABILITY)}")
        if o.get("validation") not in VRANK:
            probs.append(f"{o.get('op')}: validation must be one of {', '.join(VALIDATION)}")
        if not o.get("evidence"):
            probs.append(f"{o.get('op')}: a status needs its evidence")
    for o in ops.get("unsupported", []):
        if not o.get("reason"):
            probs.append(f"unsupported {o.get('op')}: needs a reason")
        if o.get("op") in seen:
            probs.append(f"{o.get('op')} is both supported and unsupported")
    for d in m.get("dependencies", []):
        if not (d.get("name") and isinstance(d.get("detect"), dict) and "required" in d and d.get("licence")):
            probs.append(f"dependency {d.get('name')}: needs name, required, detect and licence")
    for sec in ("native_editing", "rendering"):
        for c in m.get(sec, []):
            if c.get("validation") not in VRANK:
                probs.append(f"{sec} {c.get('capability')}: validation must be one of {', '.join(VALIDATION)}")
    if (m.get("validation") or {}).get("overall") not in VRANK:
        probs.append("validation.overall must be one of the status words")
    return probs


# ---------------------------------------------------------------- discovery
def _app_dirs(env):
    if env.get("SPLICE87_APP_DIRS"):
        return [d for d in env["SPLICE87_APP_DIRS"].split(os.pathsep) if d]
    return ["/Applications", str(Path(env.get("HOME") or "~").expanduser() / "Applications")]


def _version(path, args, env):
    """First line of `path ARGS`, bounded and never through a shell. Only for command line binaries."""
    try:
        r = subprocess.run([str(path), *args], capture_output=True, text=True, timeout=VERSION_TIMEOUT,
                           stdin=subprocess.DEVNULL, env={"PATH": env.get("PATH", ""), "HOME": env.get("HOME", ""),
                                                          "LC_ALL": "C"})
    except (OSError, subprocess.SubprocessError):
        return None
    lines = (r.stdout or r.stderr or "").strip().splitlines()
    return lines[0][:120] if lines else None


def detect(spec, env, versions=True):
    """-> {"found": bool, "path": str|None, "version": str|None}. Launches no application."""
    t, hit = spec.get("type"), None
    if t == "binary":
        for n in spec.get("names", []):
            hit = shutil.which(n, path=env.get("PATH", ""))
            if hit:
                break
        ver = _version(hit, spec["version_args"], env) if hit and versions and spec.get("version_args") else None
        return {"found": bool(hit), "path": hit, "version": ver}
    if t == "app":
        for d in _app_dirs(env):
            for g in spec.get("globs", []):
                for m in sorted(glob.glob(os.path.join(d, g))):
                    hit = m
                    break
                if hit:
                    break
            if hit:
                break
        ver = None
        if hit and spec.get("binary"):
            exe = Path(hit) / spec["binary"]                   # a bundled command line tool, not the GUI executable
            if exe.is_file() and os.access(exe, os.X_OK) and versions and spec.get("version_args"):
                ver = _version(exe, spec["version_args"], env)
        return {"found": bool(hit), "path": hit, "version": ver}
    if t == "env":
        val = env.get(spec["name"])
        if val and spec.get("contains") and not (Path(val) / spec["contains"]).exists():
            val = None
        return {"found": bool(val), "path": val or None, "version": None}
    if t == "path":
        base = SKILL if spec.get("relative_to") == "skill" else Path("/")
        for p in spec.get("paths", []):
            if (base / p).exists():
                return {"found": True, "path": str(base / p), "version": None}
        return {"found": False, "path": None, "version": None}
    if t == "any":
        for sub in spec.get("of", []):
            r = detect(sub, env, versions)
            if r["found"]:
                return r
        return {"found": False, "path": None, "version": None}
    return {"found": False, "path": None, "version": None}


def discover(env=None, manifests=None, versions=True):
    """Installed state of every backend. Reads PATH, the application folders and the environment; launches nothing."""
    env = dict(os.environ if env is None else env)
    out = {}
    for bid, m in (manifests or load_manifests()).items():
        deps, missing = [], []
        for d in m["dependencies"]:
            r = detect(d["detect"], env, versions)
            deps.append({"name": d["name"], "required": d["required"], **r, "note": d.get("note", "")})
            if d["required"] and not r["found"]:
                missing.append(d["name"])
        required = [d for d in deps if d["required"]]
        if required:
            status = "available" if not missing else ("missing" if len(missing) == len(required) else "partial")
        else:
            status = "available" if any(d["found"] for d in deps) else "missing"
        out[bid] = {"id": bid, "name": m["name"], "kind": m["kind"], "status": status, "missing": missing,
                    "dependencies": deps, "overall_validation": m["validation"]["overall"]}
    return out


def available(disc, assume=()):
    return {b for b, r in disc.items() if r["status"] == "available"} | set(assume)


def strategy(disc):
    """-> {"ready": [...], "missing": [...], "recommended": str}: plain words for doctor."""
    ready = [b for b, r in disc.items() if r["status"] == "available"]
    miss = [{"id": b, "name": r["name"], "why": WHY.get(b, ""), "needs": r["missing"] or ["the application"]}
            for b, r in disc.items() if r["status"] != "available"]
    engines = [b for b in ("kit-swift", "web-render", "ffmpeg-composite") if b in ready]
    eng = (" Graphics, joins and sound effects come from " + ", ".join(engines) + ".") if engines else ""
    if "premiere-native" in ready:
        rec = "Build the editable timeline in Premiere (the proven path)." + eng
    elif "fablecut" in ready:
        rec = ("Build the timeline in FableCut: free, editable titles, shapes, mattes and audio, render-validated on the "
               "benchmark." + eng)
    elif "kdenlive-mlt" in ready:
        rec = ("Use Kdenlive as a render recipe: it renders a film headlessly, but opening it for hand editing "
               "crashed in testing." + eng)
    elif engines:
        rec = ("No editor is installed. SPLICE 87 can still make finished graphics, joins and sound clips"
               f" ({', '.join(engines)}), but not an editable timeline.")
    else:
        rec = "Nothing to build with yet: install ffmpeg first (it also verifies exports)."
    return {"ready": ready, "missing": miss, "recommended": rec}


# ---------------------------------------------------------------- the production's own choice
def choice_path(root):
    return Path(root) / "editing" / "backend.json"


def read_choice(root):
    """The recorded choice, None when there is none; PlanError when the file is unreadable."""
    p = choice_path(root)
    if not p.is_file():
        return None
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise PlanError(f"{p} is not readable JSON ({e}); fix it or move it aside, it is never overwritten silently")
    if not (isinstance(doc, dict) and isinstance(doc.get("backend"), str)):
        raise PlanError(f"{p} has no backend field; fix it or move it aside")
    return doc


def _now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def select(root, backend, disc, manifests, reason=None, change_reason=None, production=None):
    """Record `backend` as the production's. The only writer. Refuses a different recorded backend without a reason."""
    root = Path(root)
    if not root.is_dir():
        raise PlanError(f"{root} is not a folder")
    m = manifests.get(backend)
    if m is None:
        raise PlanError(f"unknown backend {backend!r} (known: {', '.join(manifests)})")
    if m["kind"] not in PRIMARY_KINDS:
        raise PlanError(f"{backend} is a {m['kind']}, not a backend a production is built in: "
                        + ("it is a manual import target only" if m["kind"] == "exporter"
                           else "it is used automatically as an engine for the elements a builder cannot do"))
    row = disc.get(backend)
    if not row or row["status"] != "available":
        raise PlanError(f"{backend} is not usable here: missing " + ", ".join((row or {}).get("missing") or ["it"]))
    cur = read_choice(root)
    hist = list(cur.get("history", [])) if cur else []
    if cur and cur["backend"] != backend:
        if not change_reason:
            raise PlanError(f"this production already records {cur['backend']} (since {cur.get('selected_at', '?')}): "
                            f"refusing to switch to {backend} without --change-backend \"reason\"")
        hist.append({"backend": cur["backend"], "selected_at": cur.get("selected_at"), "reason": cur.get("reason"),
                     "replaced_at": _now(), "change_reason": change_reason})
    if cur and cur["backend"] == backend:
        return cur, False
    doc = {"schema": CHOICE_SCHEMA, "backend": backend, "selected_at": _now(),
           "reason": change_reason or reason or "selected", "production": production, "history": hist}
    p = choice_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=".backend-", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=1)
        f.write("\n")
    os.replace(tmp, p)
    return doc, True


# ---------------------------------------------------------------- planning
def _entry(m, op):
    for o in m["ops"]["supported"]:
        if o["op"] == op:
            return o
    return None


def _why_not(m, op):
    for o in m["ops"]["unsupported"]:
        if o["op"] == op:
            return o["reason"]
    return "does not declare it (untested)"


def _eligible(manifest, op, min_rank, floor_rank):
    """-> (entry or None, reason). An entry is eligible when validated enough and not less editable than recorded."""
    e = _entry(manifest, op)
    if not e:
        return None, _why_not(manifest, op)
    if VRANK[e["validation"]] < min_rank:
        return None, f"only {e['validation']} (needs {VALIDATION[min_rank]}): {e['note'] or e['evidence'][0]}"
    if floor_rank is not None and pm.EDITABILITY_RANK[e["editability"]] > floor_rank:
        return None, f"would reduce the recorded editability to {e['editability']}"
    return e, ""


def _best(cands):
    """Most editable, then best validated, then id."""
    return min(cands, key=lambda c: (pm.EDITABILITY_RANK[c[1]["editability"]], -VRANK[c[1]["validation"]], c[0]))


def resolve(rows, manifests, avail, primary, min_validation="implemented"):
    min_rank = VRANK[min_validation]
    engines = [b for b in sorted(avail) if manifests[b]["kind"] in ENGINE_KINDS and b != primary]
    pm_m = manifests[primary]
    places = _entry(pm_m, "clip") is not None
    res, refused, skipped = [], [], []
    for r in rows:
        floor = pm.EDITABILITY_RANK.get(r["editability"]) if r["editability"] else None
        e, why = _eligible(pm_m, r["op"], min_rank, floor)
        base = {"id": r["id"], "scope": r["scope"], "op": r["op"]}
        if e:
            res.append({**base, "backend": primary, "placed_by": None, "editability": e["editability"],
                        "validation": e["validation"], "note": e["note"]})
            continue
        reasons = {primary: why}
        cands = []
        for b in engines:
            ee, w = _eligible(manifests[b], r["op"], min_rank, floor)
            if ee:
                cands.append((b, ee))
            else:
                reasons[b] = w
        if cands and places:
            b, ee = _best(cands)
            note = ee["note"] + ("; " if ee["note"] else "") + (
                "keep the editable_source with the overlay" if ee["editability"] == "rendered-overlay" else "")
            res.append({**base, "backend": b, "placed_by": primary, "editability": ee["editability"],
                        "validation": ee["validation"], "note": note})
        elif cands:
            reasons[primary] += f"; {primary} cannot place the overlay an engine would render"
            refused.append({**base, "reason": reasons[primary], "tried": reasons})
        elif r["op"] in METADATA_OPS:
            skipped.append({**base, "reason": f"{primary} has no native {r['op']}: dropped, not a picture or sound element"})
        else:
            refused.append({**base, "reason": f"{primary}: {why}", "tried": reasons})
    return res, refused, skipped


def _score(rows, manifests, avail, primary, min_validation):
    res, refused, _ = resolve(rows, manifests, avail, primary, min_validation)
    native = sum(1 for x in res if x["placed_by"] is None)
    return (-len(refused), native, -sum(pm.EDITABILITY_RANK[x["editability"]] for x in res),
            sum(VRANK[x["validation"]] for x in res))


def plan(doc, disc, manifests, prefer=None, recorded=None, change_reason=None, assume=(), min_validation="implemented"):
    """Resolve every element of a production to a backend or a reason. Never changes the recorded backend."""
    if min_validation not in VRANK:
        raise PlanError(f"--min-validation must be one of {', '.join(VALIDATION)}")
    probs = pm.validate(doc)
    if probs:
        raise PlanError("the production is not valid: " + "; ".join(probs[:3]) + " (run production_model.py validate)")
    avail = available(disc, assume)
    rec = recorded["backend"] if recorded else None
    if prefer and rec and prefer != rec and not change_reason:
        raise PlanError(f"this production records {rec}: refusing to plan with {prefer} without "
                        f"--change-backend \"reason\" (plan never writes; select does)")
    rows = pm.all_ops(doc)
    if prefer or rec:
        primary, source = prefer or rec, ("--prefer" if prefer else "recorded in editing/backend.json")
        if prefer and rec and prefer != rec:
            source += f" (change from {rec}: {change_reason})"
        m = manifests.get(primary)
        if m is None:
            raise PlanError(f"unknown backend {primary!r} (known: {', '.join(manifests)})")
        if m["kind"] not in PRIMARY_KINDS:
            raise PlanError(f"{primary} is a {m['kind']} and cannot be the primary backend"
                            + (": a manual import target only" if m["kind"] == "exporter" else ""))
        if primary not in avail:
            row = disc.get(primary) or {}
            raise PlanError(f"{primary} is not available here (missing: {', '.join(row.get('missing') or ['it'])}); "
                            "plan will not fall back to another backend on its own")
    else:
        cands = [b for b in sorted(avail) if manifests[b]["kind"] in PRIMARY_KINDS]
        if not cands:
            raise PlanError("no editor or compositor is available (run discover)")
        primary = max(cands, key=lambda b: _score(rows, manifests, avail, b, min_validation))
        source = "auto (best coverage; nothing recorded)"
    res, refused, skipped = resolve(rows, manifests, avail, primary, min_validation)
    used = sorted({x["backend"] for x in res} | {primary})
    manual = [dict(backend=b, **mi) for b in used for mi in manifests[b]["manual_interventions"]]
    by_ed = {}
    for x in res:
        by_ed[x["editability"]] = by_ed.get(x["editability"], 0) + 1
    by_b = {}
    for x in res:
        by_b[x["backend"]] = by_b.get(x["backend"], 0) + 1
    return {"production": doc.get("name"), "primary": {"backend": primary, "source": source,
                                                       "validation": manifests[primary]["validation"]["overall"]},
            "assumed": sorted(set(assume)), "min_validation": min_validation, "elements": res, "refused": refused,
            "skipped": skipped, "manual_interventions": manual,
            "summary": {"resolved": len(res), "refused": len(refused), "skipped": len(skipped),
                        "by_backend": by_b, "by_editability": by_ed},
            "ok": not refused}


# ---------------------------------------------------------------- command line
def default_project(production):
    p = Path(production).resolve().parent
    return p.parent if p.name == "editing" else p


def _print_plan(p):
    pr = p["primary"]
    print(f"primary backend: {pr['backend']} ({pr['source']}; overall validation {pr['validation']})")
    if p["assumed"]:
        print("ASSUMED available (not installed): " + ", ".join(p["assumed"]))
    s = p["summary"]
    print(f"{s['resolved']} operation(s) resolved, {s['refused']} refused, {s['skipped']} skipped")
    print("by backend: " + ", ".join(f"{k} {v}" for k, v in sorted(s["by_backend"].items())))
    print("by editability: " + ", ".join(f"{k} {v}" for k, v in sorted(s["by_editability"].items())))
    groups = {}
    for r in p["refused"]:
        groups.setdefault((r["op"], r["reason"]), []).append(f"{r['id']}" + (f"@{r['scope']}" if r["scope"] != "default" else ""))
    for (op, why), ids in sorted(groups.items()):
        print(f"REFUSED {op} x{len(ids)} ({', '.join(ids[:4])}{'...' if len(ids) > 4 else ''}): {why}")
    for r in p["skipped"][:1]:
        print(f"skipped {r['op']} x{len(p['skipped'])}: {r['reason']}")
    for m in p["manual_interventions"]:
        print(f"manual ({m['backend']}): {m['op']} by {m['who']}")


def main(argv=None):
    ap = argparse.ArgumentParser(description="SPLICE 87 backend discovery and planning (references/backends.md)")
    sub = ap.add_subparsers(dest="verb", required=True)
    d = sub.add_parser("discover")
    d.add_argument("--json", action="store_true")
    d.add_argument("--no-version", action="store_true", help="do not run any --version")
    p = sub.add_parser("plan")
    p.add_argument("--production", required=True)
    p.add_argument("--prefer")
    p.add_argument("--change-backend", metavar="REASON")
    p.add_argument("--project")
    p.add_argument("--assume", default="", help="comma list of backend ids to treat as installed (what-if)")
    p.add_argument("--min-validation", default="implemented")
    p.add_argument("--json", action="store_true")
    s = sub.add_parser("select")
    s.add_argument("backend")
    s.add_argument("--project")
    s.add_argument("--production")
    s.add_argument("--reason")
    s.add_argument("--change-backend", metavar="REASON")
    sh = sub.add_parser("show")
    sh.add_argument("--project")
    a = ap.parse_args(argv)
    try:
        manifests = load_manifests()
        if a.verb == "discover":
            disc = discover(versions=not a.no_version)
            if a.json:
                print(json.dumps({"backends": disc, "strategy": strategy(disc)}, indent=1))
                return 0
            for b, r in disc.items():
                found = [x for x in r["dependencies"] if x["found"]]
                print(f"{b}: {r['status']}" + (f" (missing: {', '.join(r['missing'])})" if r["missing"] else ""))
                for x in found:
                    print(f"    {x['name']}: {x['path']}" + (f"  [{x['version']}]" if x["version"] else ""))
            print("recommended: " + strategy(disc)["recommended"])
            return 0
        if a.verb == "show":
            root = Path(a.project or os.getcwd()).resolve()
            c = read_choice(root)
            print(json.dumps(c, indent=1) if c else f"no backend recorded in {choice_path(root)}")
            return 0
        if a.verb == "plan":
            doc = pm.read_json(a.production)
            root = Path(a.project).resolve() if a.project else default_project(a.production)
            result = plan(doc, discover(), manifests, a.prefer, read_choice(root), a.change_backend,
                          [x for x in a.assume.split(",") if x], a.min_validation)
            if a.json:
                print(json.dumps(result, indent=1))
            else:
                _print_plan(result)
            return 0 if result["ok"] else 4
        root = Path(a.project or os.getcwd()).resolve()
        doc, wrote = select(root, a.backend, discover(), manifests, a.reason, a.change_backend,
                            Path(a.production).name if a.production else None)
        print((f"recorded {doc['backend']} in {choice_path(root)}" if wrote
              else f"{doc['backend']} is already recorded; nothing changed"))
        return 0
    except (PlanError, pm.ProductionError) as e:
        print(f"refused: {e}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
