#!/usr/bin/env python3
"""SPLICE 87 production model: the backend-independent reading of a production PLAN.

Standard library only. It never touches an editing application. It reads the same PLAN that native_build.py builds
(size, fps, video[], audio[], markers[]) and answers four questions any backend needs before it builds:

  production_model.py validate PLAN.json [--fps RATE] [--json]   is the intended state well formed and frame accurate?
  production_model.py ops      PLAN.json [--json]                which capabilities (ops) does each element need?
  production_model.py digest   PLAN.json [--fps RATE] [--json]   one content digest and one frame placement per element
  production_model.py diff     OLD.json NEW.json [--fps RATE] [--json]
                                                                 (readback(plan, actual) in Python: intended vs re-read)
                                                                 the incremental change set, by element id

Time is exact: the rate is a Fraction (29.97 -> 30000/1001), every plan time is mapped to a frame number, and a time
that is not on a frame by more than --tolerance frames (default 0.001) is reported, never silently rounded.
Plans keep using seconds; frames are derived.

Element identity follows native_build: key "video:<id>" / "audio:<id>" (or "video:@<index>" without an id). The content
digest covers everything except placement (t0, t1, track), so diff can tell a MOVE (same content, new place) from a
CHANGE (new content) and an incremental backend touches only what differs. Elements without an id cannot be matched
across versions; diff reports them as removed and added and validate warns.

The ops vocabulary (OPS) is the capability-negotiation input proposed on issue #72: a backend manifest declares, per
op, how it realises it (native-edit, direct-construction, app-scripting, mcp, interchange, external-render, manual or
unavailable). Fields only one application understands (lumetri, look) are reported as backend hints, not errors.

Exit codes: 0 ok (validate: no errors), 1 usage or unreadable plan, 2 validation errors.
"""
import argparse
import hashlib
import json
import math
import sys
from fractions import Fraction
from pathlib import Path

SCHEMA = "splice87.production-model/0"
NTSC = {Fraction(23976, 1000): 24000, Fraction(2398, 100): 24000, Fraction(2997, 100): 30000,
        Fraction(47952, 1000): 48000, Fraction(5994, 100): 60000, Fraction(599401, 10000): 60000,
        Fraction(11988, 100): 120000, Fraction(1198801, 10000): 120000}
RESERVED_ID_TOKENS = (":dispatch", ":arrival", ":xf:", ":fx:", ":ax:", ":lim:")      # native_build journal keys
PLACEMENT = ("t0", "t1", "track")
# Same bound as native_build (2 x PLAN_MARK_ROUNDING): a plan this model accepts must not be refused by a builder.
SOURCE_SPAN_TOLERANCE = Fraction(1000002, 1000000000)
STILL_KINDS = ("img", "photo")
BACKEND_HINTS = {"lumetri": "premiere", "look": "premiere"}

# op -> what it means. Proposed vocabulary (#72); a backend manifest declares a route for each op it can realise.
OPS = {
    "clip.place": "a moving-picture source range placed on the timeline",
    "still.place": "a still image held for a span",
    "audio.place": "an audio source range placed on the timeline",
    "transform.position": "static position",
    "transform.scale": "static scale",
    "transform.rotation": "static rotation",
    "transform.crop": "static crop",
    "transform.opacity": "static opacity",
    "reframe.cover-fit": "fit a source into a box with an anchor (subject-aware framing)",
    "composite.blend": "a blend mode",
    "keyframe.position": "animated position", "keyframe.scale": "animated scale",
    "keyframe.rotation": "animated rotation", "keyframe.opacity": "animated opacity",
    "keyframe.crop": "animated crop", "keyframe.other": "animated property outside the list above",
    "time.freeze": "a held frame of a moving source",
    "color.grade": "parametric colour correction",
    "look.preset": "a named look",
    "audio.gain": "clip gain", "audio.fade": "fade in or out", "audio.envelope": "volume automation",
    "marker": "a timeline marker",
    "track.names": "named tracks",
}


class PlanError(Exception):
    pass


def rate(value):
    """Exact frame rate. Decimal NTSC aliases (29.97, 23.976 ...) become n/1001."""
    try:
        r = Fraction(str(value))
    except (ValueError, ZeroDivisionError):
        raise PlanError(f"invalid frame rate {value!r}") from None
    for alias, numerator in NTSC.items():
        if abs(r - alias) < Fraction(1, 10000):
            return Fraction(numerator, 1001)
    if r <= 0:
        raise PlanError(f"invalid frame rate {value!r}")
    return r


def frame(t, r):
    """(frame number, distance from that frame in frames). Exact for decimal inputs."""
    exact = Fraction(str(t)) * r
    n = round(exact)
    return n, float(abs(exact - n))


def _items(plan):
    out = []
    for kind in ("video", "audio"):
        items = plan.get(kind) or []
        if not isinstance(items, list):
            raise PlanError(f"{kind} must be a list")
        for i, it in enumerate(items):
            if not isinstance(it, dict):
                raise PlanError(f"{kind}[{i}] must be an object")
            ident = it.get("id")
            key = f"{kind}:{ident}" if ident is not None else f"{kind}:@{i}"
            out.append((kind, i, key, it))
    return out


def content_digest(item):
    body = {k: v for k, v in item.items() if k not in PLACEMENT}
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str, separators=(",", ":")).encode()).hexdigest()[:16]


def required_ops(kind, item):
    ops = []
    if kind == "audio":
        ops.append("audio.place")
        if item.get("gain") not in (None, 0):
            ops.append("audio.gain")
        if item.get("fin") or item.get("fout"):
            ops.append("audio.fade")
        if item.get("env"):
            ops.append("audio.envelope")
        return ops
    still = item.get("kind") in STILL_KINDS or item.get("still")
    ops.append("still.place" if still else "clip.place")
    if item.get("freeze_at") is not None:
        ops.append("time.freeze")
    if item.get("x") is not None or item.get("y") is not None:
        ops.append("transform.position")
    if item.get("scale") not in (None, 100):
        ops.append("transform.scale")
    if item.get("rotation") not in (None, 0):
        ops.append("transform.rotation")
    if any(item.get(k) for k in ("cropLR", "cropTB", "crop")):
        ops.append("transform.crop")
    if item.get("box"):
        ops.append("reframe.cover-fit")
    if item.get("opacity") not in (None, 100):
        ops.append("transform.opacity")
    if item.get("blend"):
        ops.append("composite.blend")
    animated = {kf.get("prop") for kf in item.get("keyframes") or [] if isinstance(kf, dict)}
    animated |= {m.get("prop") for m in item.get("motion") or [] if isinstance(m, dict)}
    if item.get("slide"):
        animated.add("position")
    for prop in sorted(p for p in animated if p):
        ops.append(f"keyframe.{prop}" if f"keyframe.{prop}" in OPS else "keyframe.other")
    if item.get("lumetri"):
        ops.append("color.grade")
    if item.get("look"):
        ops.append("look.preset")
    return list(dict.fromkeys(ops))


def elements(plan, r=None):
    """One record per element: identity, frame placement, content digest and required ops."""
    r = r or rate(plan.get("fps") or 30)
    rows = []
    for kind, index, key, it in _items(plan):
        f0 = frame(it.get("t0", 0), r)[0]
        f1 = frame(it.get("t1", 0), r)[0]
        rows.append({"key": key, "kind": kind, "index": index, "id": it.get("id"), "src": it.get("src"),
                     "track": it.get("track"), "f0": f0, "f1": f1, "digest": content_digest(it),
                     "ops": required_ops(kind, it),
                     "hints": sorted({BACKEND_HINTS[k] for k in BACKEND_HINTS if it.get(k)})})
    return rows


def validate(plan, r=None, tolerance=0.001):
    """Backend-independent findings: [{level: error|warning|info, key, code, message}]."""
    findings = []

    def add(level, key, code, message):
        findings.append({"level": level, "key": key, "code": code, "message": message})

    try:
        r = r or rate(plan.get("fps") or 30)
    except PlanError as exc:
        add("error", "plan", "rate", str(exc))
        return findings
    size = plan.get("size")
    if not (isinstance(size, list) and len(size) == 2 and all(isinstance(v, int) and v > 0 for v in size)):
        add("error", "plan", "size", f"size must be [width, height] in pixels, got {size!r}")
    try:
        items = _items(plan)
    except PlanError as exc:
        add("error", "plan", "shape", str(exc))
        return findings
    seen = {}
    for kind, index, key, it in items:
        ident = it.get("id")
        if ident is None:
            add("warning", key, "no-id", "no id: this element cannot be updated incrementally or matched on resume")
        else:
            label = str(ident)
            if (type(ident) not in (str, int) or not label.strip() or label.startswith("@")
                    or any(tok in label for tok in RESERVED_ID_TOKENS)):
                add("error", key, "bad-id", f"invalid id {ident!r}")
            elif (kind, label) in seen:
                add("error", key, "duplicate-id", f"duplicate {kind} id {ident!r} (also {kind}[{seen[(kind, label)]}])")
            seen.setdefault((kind, label), index)
        if not it.get("src"):
            add("error", key, "no-src", "no src")
        try:
            t0, t1 = float(it["t0"]), float(it["t1"])
        except (KeyError, TypeError, ValueError):
            add("error", key, "time", "t0 and t1 are required numbers")
            continue
        if not (math.isfinite(t0) and math.isfinite(t1)) or t0 < 0 or t1 <= t0:
            add("error", key, "time", f"needs 0 <= t0 < t1, got t0={t0} t1={t1}")
            continue
        for name in ("t0", "t1", "sourceIn", "sourceOut"):
            if it.get(name) is None:
                continue
            n, off = frame(it[name], r)
            if off > tolerance:
                add("warning", key, "off-frame", f"{name}={it[name]} is {off:.4f} frames from frame {n} at {r} fps")
        f0, f1 = frame(t0, r)[0], frame(t1, r)[0]
        if f1 <= f0:
            add("error", key, "time", f"shorter than one frame at {r} fps")
            continue
        still = kind == "video" and (it.get("kind") in STILL_KINDS or it.get("still"))
        if not still and it.get("sourceOut") is not None:
            sin, sout = float(it.get("sourceIn") or 0), float(it["sourceOut"])
            span = (f1 - f0) / r
            if sout <= sin or sin < 0:
                add("error", key, "source-range", f"invalid source range {sin}-{sout}")
            elif abs(Fraction(str(sout)) - Fraction(str(sin)) - span) > SOURCE_SPAN_TOLERANCE:
                add("error", key, "source-range",
                    f"source range {sout - sin:.6f}s differs from the {float(span):.6f}s timeline span at normal "
                    f"speed")
        for kf in it.get("keyframes") or []:
            ts = kf.get("t_seq") if isinstance(kf, dict) else None
            if ts is not None and not (t0 - 1 / float(r) <= float(ts) <= t1 + 1 / float(r)):
                add("warning", key, "keyframe-outside", f"keyframe {kf.get('prop')} at {ts}s lies outside {t0}-{t1}s")
        for dt_db in it.get("env") or []:
            if not (isinstance(dt_db, (list, tuple)) and len(dt_db) == 2 and float(dt_db[0]) >= 0):
                add("error", key, "envelope", f"envelope points are [dt >= 0, dB], got {dt_db!r}")
        for field, backend in BACKEND_HINTS.items():
            if it.get(field):
                add("info", key, "backend-hint", f"{field} is {backend}-specific; other backends need an equivalent "
                                                 f"or report it unsupported")
    for i, m in enumerate(plan.get("markers") or []):
        t = m.get("time", m.get("t")) if isinstance(m, dict) else None
        if t is None or float(t) < 0:
            add("error", f"marker:@{i}", "marker", "a marker needs time >= 0")
    return findings


def diff(old, new, r_old=None, r_new=None):
    """Incremental change set by element key: added, removed, moved (placement only), changed (content), unchanged."""
    a = {e["key"]: e for e in elements(old, r_old)}
    b = {e["key"]: e for e in elements(new, r_new)}
    out = {"added": [], "removed": [], "moved": [], "changed": [], "unchanged": []}
    for key in sorted(set(a) | set(b)):
        if key not in a:
            out["added"].append(key)
        elif key not in b:
            out["removed"].append(key)
        elif "@" in key.split(":", 1)[1][:1]:
            # positional keys cannot be matched across versions: treat a difference as replace
            same = a[key]["digest"] == b[key]["digest"] and (a[key]["f0"], a[key]["f1"]) == (b[key]["f0"], b[key]["f1"])
            (out["unchanged"] if same else out["changed"]).append(key)
        elif a[key]["digest"] != b[key]["digest"]:
            out["changed"].append(key)
        elif (a[key]["f0"], a[key]["f1"], a[key]["track"]) != (b[key]["f0"], b[key]["f1"], b[key]["track"]):
            out["moved"].append(key)
        else:
            out["unchanged"].append(key)
    return out


def readback(plan, actual, r=None, compare_content=True):
    """Intended vs actual, for any backend. `actual` is the backend's re-read project in plan shape: a dict with
    video[] / audio[] items carrying the same ids (fields a backend cannot read back may be omitted only if
    compare_content is False). Returns {ok, missing, unexpected, misplaced, content}: lists of keys (misplaced and
    content with details). Matching is by element key, so items without ids match by position only."""
    r = r or rate(plan.get("fps") or 30)
    want = {e["key"]: e for e in elements(plan, r)}
    got = {e["key"]: e for e in elements(actual, r)}
    out = {"missing": sorted(set(want) - set(got)), "unexpected": sorted(set(got) - set(want)),
           "misplaced": [], "content": []}
    for key in sorted(set(want) & set(got)):
        w, g = want[key], got[key]
        if (w["f0"], w["f1"]) != (g["f0"], g["f1"]):
            out["misplaced"].append({"key": key, "want": [w["f0"], w["f1"]], "got": [g["f0"], g["f1"]]})
        if compare_content and w["digest"] != g["digest"]:
            out["content"].append({"key": key, "want": w["digest"], "got": g["digest"]})
    out["ok"] = not any(out[k] for k in ("missing", "unexpected", "misplaced", "content"))
    return out


def load(path):
    try:
        with open(path, encoding="utf-8") as fh:
            plan = json.load(fh)
    except (OSError, ValueError) as exc:
        raise PlanError(f"cannot read plan {path}: {exc}") from None
    if not isinstance(plan, dict):
        raise PlanError(f"{path}: a plan is a JSON object")
    return plan


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("validate", "ops", "digest"):
        p = sub.add_parser(name)
        p.add_argument("plan")
        p.add_argument("--fps")
        p.add_argument("--json", action="store_true")
        if name == "validate":
            p.add_argument("--tolerance", type=float, default=0.001)
    d = sub.add_parser("diff")
    d.add_argument("old")
    d.add_argument("new")
    d.add_argument("--fps")
    d.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "diff":
            r = rate(a.fps) if a.fps else None
            result = diff(load(a.old), load(a.new), r, r)
            if a.json:
                print(json.dumps({"schema": SCHEMA, **result}, indent=2))
            else:
                for k, keys in result.items():
                    if k != "unchanged" or not keys:
                        print(f"{k:9} {len(keys):4}  {', '.join(keys[:12])}{' …' if len(keys) > 12 else ''}")
                    else:
                        print(f"{k:9} {len(keys):4}")
            return 0
        plan = load(a.plan)
        r = rate(a.fps) if a.fps else None
        if a.cmd == "validate":
            findings = validate(plan, r, a.tolerance)
            errors = [f for f in findings if f["level"] == "error"]
            if a.json:
                print(json.dumps({"schema": SCHEMA, "ok": not errors, "findings": findings}, indent=2))
            else:
                for f in findings:
                    print(f"{f['level'].upper():7} {f['key']}: {f['message']}")
                print("ok" if not errors else f"{len(errors)} error(s)")
            return 2 if errors else 0
        rows = elements(plan, r)
        if a.cmd == "ops":
            totals = {}
            for row in rows:
                for op in row["ops"]:
                    totals[op] = totals.get(op, 0) + 1
            if plan.get("markers"):
                totals["marker"] = len(plan["markers"])
            if plan.get("track_names"):
                totals["track.names"] = 1
            if a.json:
                print(json.dumps({"schema": SCHEMA, "totals": totals,
                                  "elements": [{k: row[k] for k in ("key", "ops", "hints")} for row in rows]}, indent=2))
            else:
                for op, n in sorted(totals.items()):
                    print(f"{op:22} {n}")
            return 0
        if a.json:
            print(json.dumps({"schema": SCHEMA, "elements": rows}, indent=2))
        else:
            for row in rows:
                print(f"{row['key']:28} f{row['f0']}-f{row['f1']}  {row['digest']}")
        return 0
    except PlanError as exc:
        print(f"production_model: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
