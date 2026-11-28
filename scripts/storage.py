#!/usr/bin/env python3
"""film-editor storage guard: disk tiers, estimates, asset classification and safe housekeeping.

Standard library plus ffprobe/ffmpeg. Harness-neutral (Claude Code, Codex). No daemon:
it runs only when called, as part of normal film-editor steps (session start, before
imports and renders, after export + QA, at handoff). See references/storage.md.

  storage.py status   --project ROOT [--need-gb N]
  storage.py estimate --project ROOT --minutes M --res 1920x1080|1080x1920 [--prores [hq|422|4444]] [--copies N]
  storage.py audit    --project ROOT [--extra PATH ...] [--json]
  storage.py verify-export MASTER EXPORT
  storage.py plan     --project ROOT [--extra PATH ...] [--out FILE] [--json] [--no-decode]
  storage.py apply    --plan FILE --yes

Safety rules (enforced, not advisory):
- Nothing is deleted without a saved plan file; `apply` re-checks every entry
  (still exists, not a symlink, same size, still inside an allowed root, still
  unreferenced by every .prproj, not in a protected class) before removing it.
- Never deletes: source folders (footage/photography/music), anything referenced
  by a .prproj, .prproj files and Premiere auto-saves, anything in exports/,
  anything outside the project and its registered temp roots, anything modified
  in the last 60 minutes (may be in use), harness task transcripts.
- Symlinks are never followed or deleted.

Exit codes: 0 ok, 2 critical tier or plan/apply refused, 1 usage/internal error.
"""
import argparse
import datetime as dt
import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

GB = 1024 ** 3
BASE_TIERS = {"healthy": 100, "warning": 75, "housekeeping": 50, "critical": 25}  # GB of free space
REFERENCE_DISK_GB = 500  # tiers scale down linearly on disks smaller than this
IN_USE_SECONDS = 3600
QA_CACHE_BUDGET_GB = 0.2  # keep at most ~200 MB of frames/sheets per project
SUPERSEDED_KEEP = 2       # keep at most this many superseded exports per film (newest)
CLASSES = ["permanent-source", "project-dependency", "final-deliverable", "creative-version",
           "recoverable-intermediate", "temporary-render", "cache", "failed-artifact"]
PROTECTED = {"permanent-source", "project-dependency", "final-deliverable", "creative-version"}
MEDIA_EXT = {".mp4", ".mov", ".m4v", ".mxf", ".wav", ".aif", ".aiff", ".mp3", ".m4a", ".png", ".jpg",
             ".jpeg", ".tif", ".tiff", ".heic", ".exr", ".dpx", ".gif", ".webm", ".mkv"}
SOURCE_DIR_RE = re.compile(r"^\d+\s*-\s*(footage|photo|photograph|photography|music|audio|source)", re.I)
CACHE_PARTS = {"frames", "sheet", "sheets", "contact", "contacts", "proof", "__pycache__", "tmp", "temp", "thumbs"}


# ---------------------------------------------------------------- disk + tiers
def disk(path):
    u = shutil.disk_usage(path)
    return {"total_gb": u.total / GB, "free_gb": u.free / GB, "used_gb": (u.total - u.free) / GB}


def tiers(total_gb):
    f = min(1.0, total_gb / REFERENCE_DISK_GB)
    return {k: round(v * f, 1) for k, v in BASE_TIERS.items()}


def tier_of(free_gb, t):
    if free_gb < t["critical"]:
        return "critical"
    if free_gb < t["housekeeping"]:
        return "housekeeping"
    if free_gb < t["warning"]:
        return "warning"
    if free_gb < t["healthy"]:
        return "ok"
    return "healthy"


ACTIONS = {
    "healthy": "no action needed",
    "ok": "fine for normal work; run post-export housekeeping as usual",
    "warning": "keep renders lean (proxies, no duplicate full-resolution copies); run `plan` after the next export",
    "housekeeping": "run `storage.py plan` now and apply the safe entries after verifying exports",
    "critical": "do NOT start large renders, exports or imports; run `plan`, apply safe entries, and tell the director if still critical",
}


def cmd_status(a):
    root = project_root(a.project)
    d = disk(root)
    t = tiers(d["total_gb"])
    tr = tier_of(d["free_gb"], t)
    print(f"volume      : {d['free_gb']:.1f} GB free of {d['total_gb']:.0f} GB ({100 * d['used_gb'] / d['total_gb']:.0f}% used)")
    print(f"tiers (GB)  : healthy ≥{t['healthy']} · warning <{t['warning']} · housekeeping <{t['housekeeping']} · critical <{t['critical']}"
          + ("  (scaled to disk size)" if d["total_gb"] < REFERENCE_DISK_GB else ""))
    print(f"storage tier: {tr.upper()} — {ACTIONS[tr]}")
    rc = 2 if tr == "critical" else 0
    if a.need_gb:
        after = d["free_gb"] - a.need_gb
        ok = after >= t["critical"]
        print(f"render gate : need {a.need_gb:.1f} GB → {after:.1f} GB left → {'OK' if ok else 'REFUSE (would end below critical)'}")
        rc = 0 if ok else 2
    return rc


# ---------------------------------------------------------------- estimates
RATES_MBPS = {"h264": 20, "prores-422": 147, "prores-hq": 220, "prores-4444": 330}


def estimate_gb(minutes, res, codec="h264", copies=2):
    w, h = (int(x) for x in res.lower().split("x"))
    scale = (w * h) / (1920 * 1080)
    mbps = RATES_MBPS[codec] * scale + 0.32  # + 320 kb/s audio
    return minutes * 60 * mbps / 8 / 1024 * copies


def cmd_estimate(a):
    codec = "h264" if not a.prores else {"hq": "prores-hq", "422": "prores-422", "4444": "prores-4444"}[a.prores]
    need = estimate_gb(a.minutes, a.res, codec, a.copies)
    print(f"estimate    : {need:.2f} GB for {a.minutes:g} min {a.res} {codec} × {a.copies} cop{'y' if a.copies == 1 else 'ies'}")
    a.need_gb = need
    return cmd_status(a)


# ---------------------------------------------------------------- project model
def project_root(p):
    r = Path(p).expanduser().resolve()
    if not r.is_dir():
        sys.exit(f"error: project folder not found: {r}")
    return r


def config(root):
    c = {"temp_globs": [], "permanent_dirs": [], "extra_roots": []}
    f = root / ".film-editor" / "storage.json"
    if f.exists():
        try:
            c.update(json.loads(f.read_text()))
        except Exception:
            pass
    slug = re.split(r"[\s_-]+", root.name.strip())[0].lower()
    if slug:
        c["temp_globs"] = list(c["temp_globs"]) + [f"/private/tmp/{slug}-*", f"/tmp/{slug}-*"]
    return c


def temp_roots(root, extra):
    c = config(root)
    roots = set()
    for g in c["temp_globs"]:
        base, pat = os.path.split(g)
        if os.path.isdir(base):
            for n in os.listdir(base):
                if Path(n).match(pat):
                    p = Path(base, n)
                    if p.is_dir() and not p.is_symlink():
                        roots.add(p.resolve())
    for e in list(c["extra_roots"]) + list(extra or []):
        p = Path(e).expanduser()
        if p.is_dir() and not p.is_symlink():
            roots.add(p.resolve())
    return sorted(roots)


def prproj_files(root):
    out = []
    for dp, dn, fn in os.walk(root, followlinks=False):
        dn[:] = [d for d in dn if not os.path.islink(os.path.join(dp, d))]
        for f in fn:
            if f.endswith(".prproj"):
                out.append(Path(dp, f))
    return out


PATH_RE = re.compile(r"(/(?:Users|Volumes|private|tmp)/[^<>\"\r\n]+?\.[A-Za-z0-9]{2,5})(?=[<\"])")


def norm(p):
    return unicodedata.normalize("NFC", os.path.normpath(str(p)))


def referenced_paths(root):
    refs = set()
    for pj in prproj_files(root):
        try:
            raw = pj.read_bytes()
            try:
                raw = gzip.decompress(raw)
            except OSError:
                pass
            text = raw.decode("utf-8", "replace")
        except Exception:
            continue
        for m in PATH_RE.finditer(text):
            p = (m.group(1).replace("&apos;", "'").replace("&quot;", '"').replace("&lt;", "<")
                 .replace("&gt;", ">").replace("&amp;", "&"))
            refs.add(norm(p))
            try:
                refs.add(norm(os.path.realpath(p)))
            except Exception:
                pass
    return refs


def classify(path, root, refs, in_temp_root):
    p = str(path)
    rel = os.path.relpath(p, root) if p.startswith(str(root) + os.sep) else None
    parts = [x.lower() for x in Path(rel).parts] if rel else [x.lower() for x in Path(p).parts]
    name = path.name.lower()
    if rel:
        top = Path(rel).parts[0]
        if SOURCE_DIR_RE.match(top) or top in config(root)["permanent_dirs"]:
            return "permanent-source"
    if norm(p) in refs:
        return "project-dependency"
    if name.endswith(".prproj") or "adobe premiere pro auto-save" in parts or "adobe premiere pro audio previews" in parts:
        return "project-dependency"
    if rel and parts[0] == "exports":
        return "final-deliverable"
    if "superseded" in parts:
        return "failed-artifact"
    if "_premiere_master" in name:
        return "recoverable-intermediate"
    if in_temp_root or any(x in CACHE_PARTS or x.endswith("-cache") or x.endswith("_cache") for x in parts[:-1]):
        return "cache"
    if rel and parts[0] == ".film-editor":
        if parts[1:2] == ["qa"] and path.suffix.lower() in {".jpg", ".jpeg", ".png"}:
            return "cache"
        return "creative-version" if path.suffix.lower() in {".json", ".md", ".txt", ".jsonl"} else "recoverable-intermediate"
    if path.suffix.lower() in {".mp4", ".mov"} and (name.startswith("reference") or "reference-" in name):
        return "temporary-render"
    if rel and parts[0] == "editing" and "production" in parts and path.suffix.lower() in MEDIA_EXT:
        return "recoverable-intermediate"  # unreferenced package media; rebuildable by its build script
    return "creative-version"


def walk_files(roots):
    seen = set()
    for r in roots:
        for dp, dn, fn in os.walk(r, followlinks=False):
            dn[:] = [d for d in dn if not os.path.islink(os.path.join(dp, d))]
            for f in fn:
                fp = Path(dp, f)
                try:
                    st = fp.lstat()
                except OSError:
                    continue
                if fp.is_symlink():
                    continue
                key = (st.st_dev, st.st_ino)
                yield fp, st, key in seen
                seen.add(key)


def build_inventory(root, extra):
    refs = referenced_paths(root)
    troots = temp_roots(root, extra)
    items = []
    for fp, st, dup in walk_files([root] + troots):
        in_tr = any(str(fp).startswith(str(t) + os.sep) for t in troots)
        items.append({"path": str(fp), "bytes": 0 if dup else st.st_blocks * 512, "mtime": st.st_mtime,
                      "size": st.st_size, "class": classify(fp, root, refs, in_tr), "temp_root": in_tr,
                      "hardlink_dup": dup})
    return items, refs, troots


def cmd_audit(a):
    root = project_root(a.project)
    items, refs, troots = build_inventory(root, a.extra)
    tot = {c: 0 for c in CLASSES}
    for i in items:
        tot[i["class"]] += i["bytes"]
    big = sorted(items, key=lambda i: -i["bytes"])[:15]
    if a.json:
        print(json.dumps({"project": str(root), "temp_roots": [str(t) for t in troots], "totals_gb": {k: v / GB for k, v in tot.items()},
                          "largest": big, "referenced_count": len(refs)}, indent=1))
        return 0
    print(f"project     : {root}")
    for t in troots:
        print(f"temp root   : {t}")
    print(f"prproj refs : {len(refs)} media paths referenced by .prproj files")
    for c in CLASSES:
        print(f"  {c:<26}{tot[c] / GB:8.2f} GB")
    print(f"  {'TOTAL':<26}{sum(tot.values()) / GB:8.2f} GB")
    print("largest items:")
    for i in big:
        print(f"  {i['bytes'] / GB:6.2f} GB  {i['class']:<24} {i['path']}")
    return 0


# ---------------------------------------------------------------- verification
def video_md5(path):
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:v:0", "-c", "copy", "-f", "md5", "-"],
                       capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None


def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,duration:format=duration",
                        "-of", "json", str(path)], capture_output=True, text=True)
    if r.returncode:
        return None
    return json.loads(r.stdout)


def decodes(path):
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "null", "-"], capture_output=True, text=True)
    return r.returncode == 0 and not r.stderr.strip()


def verify_export(master, export, decode=True, md5_cache=None):
    md5_cache = md5_cache if md5_cache is not None else {}
    res = {"master": str(master), "export": str(export), "ok": False, "checks": {}}
    if not Path(export).is_file():
        res["checks"]["exists"] = False
        return res
    pe, pm = probe(export), probe(master)
    if not pe or not pm:
        res["checks"]["probe"] = False
        return res
    types = [s.get("codec_type") for s in pe.get("streams", [])]
    res["checks"]["has_video"] = "video" in types
    res["checks"]["has_audio"] = "audio" in types
    de, dm = float(pe["format"].get("duration", 0)), float(pm["format"].get("duration", 0))
    res["checks"]["duration_match"] = abs(de - dm) <= 0.1
    for p in (master, export):
        if str(p) not in md5_cache:
            md5_cache[str(p)] = video_md5(p)
    res["checks"]["video_identical"] = md5_cache[str(master)] is not None and md5_cache[str(master)] == md5_cache[str(export)]
    if decode and all(res["checks"].values()):
        res["checks"]["decodes"] = decodes(export)
    res["ok"] = all(res["checks"].values())
    return res


def cmd_verify(a):
    r = verify_export(a.master, a.export)
    print(json.dumps(r, indent=1))
    return 0 if r["ok"] else 2


# ---------------------------------------------------------------- plan + apply
def film_key(name):
    n = re.sub(r"\.(mp4|mov)$", "", name, flags=re.I)
    n = re.sub(r"\s+v\d+.*$|[ _-]+v\d+[a-z]?.*$", "", n, flags=re.I)
    return n.strip().lower()


def make_plan(root, extra, decode=True):
    items, refs, troots = build_inventory(root, extra)
    now = time.time()
    exports = [i for i in items if i["class"] == "final-deliverable" and i["path"].lower().endswith((".mp4", ".mov"))]
    newest_export = max((i["mtime"] for i in exports), default=0)
    superseded = [i for i in items if i["class"] == "failed-artifact" and i["path"].lower().endswith((".mp4", ".mov"))]
    entries, kept, unsafe = [], [], []
    md5c = {}

    def add(i, reason, extra_info=None):
        e = {"path": i["path"], "bytes": i["bytes"], "size": i["size"], "class": i["class"], "reason": reason,
             "referenced_by_prproj": False}
        if extra_info:
            e.update(extra_info)
        entries.append(e)

    for i in items:
        p = i["path"]
        if i["class"] in PROTECTED:
            continue
        if norm(p) in refs:
            unsafe.append({"path": p, "why": "referenced by a .prproj"})
            continue
        if now - i["mtime"] < IN_USE_SECONDS:
            kept.append({"path": p, "why": "modified in the last hour (may be in use)"})
            continue
        if "/tasks/" in p or p.endswith(".output") or p.endswith(".jsonl") and i["temp_root"]:
            kept.append({"path": p, "why": "harness task/transcript file"})
            continue
        if i["class"] == "recoverable-intermediate" and "_premiere_master" in Path(p).name.lower():
            cands = [e for e in exports + superseded]
            match = None
            for c in cands:
                pm, pc = probe(p), probe(c["path"])
                if not pm or not pc:
                    continue
                if abs(float(pm["format"].get("duration", 0)) - float(pc["format"].get("duration", 0))) > 0.1:
                    continue
                v = verify_export(p, c["path"], decode=decode, md5_cache=md5c)
                if v["ok"]:
                    match = v
                    break
            if match:
                add(i, f"pre-normalisation master; video stream identical to verified export {match['export']}",
                    {"verified_export": match["export"], "checks": match["checks"]})
            else:
                kept.append({"path": p, "why": "master with no verified matching export — keep"})
            continue
        if i["class"] == "failed-artifact":
            continue  # handled below with bounded retention
        if i["class"] == "temporary-render":
            if i["mtime"] < newest_export:
                add(i, "temporary references/preview render older than the newest final export")
            else:
                kept.append({"path": p, "why": "temporary render newer than the last export"})
            continue
        if i["class"] == "cache":
            if i["temp_root"]:
                add(i, "film-editor temp cache outside the project (reproducible)")
            continue  # in-project caches handled by budget below
    # failed artifacts: deletable when a newer final export of the same film exists; never more than SUPERSEDED_KEEP kept
    by_film = {}
    for s in superseded:
        by_film.setdefault(film_key(Path(s["path"]).name), []).append(s)
    for film, lst in by_film.items():
        succ = [e for e in exports if film_key(Path(e["path"]).name).startswith(film[:20])]
        lst.sort(key=lambda s: -s["mtime"])
        for n, s in enumerate(lst):
            if norm(s["path"]) in refs or now - s["mtime"] < IN_USE_SECONDS:
                continue
            if succ:
                add(s, f"failed/superseded export; newer final export exists ({Path(succ[0]['path']).name})")
            elif n >= SUPERSEDED_KEEP:
                add(s, f"superseded beyond the newest {SUPERSEDED_KEEP} for this film")
    # in-project caches above the QA budget: oldest first
    caches = sorted([i for i in items if i["class"] == "cache" and not i["temp_root"]
                     and now - i["mtime"] >= IN_USE_SECONDS and norm(i["path"]) not in refs],
                    key=lambda i: i["mtime"])
    total = sum(i["bytes"] for i in caches)
    budget = QA_CACHE_BUDGET_GB * GB
    for i in caches:
        if total <= budget:
            break
        add(i, f"in-project QA cache above the {int(QA_CACHE_BUDGET_GB * 1000)} MB budget (oldest first)")
        total -= i["bytes"]
    totals = {}
    for e in entries:
        totals[e["class"]] = totals.get(e["class"], 0) + e["bytes"]
    return {"format": 1, "created": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "project": str(root), "allowed_roots": [str(root)] + [str(t) for t in troots],
            "entries": entries, "totals_gb": {k: round(v / GB, 3) for k, v in totals.items()},
            "total_gb": round(sum(e["bytes"] for e in entries) / GB, 3),
            "kept": kept[:200], "kept_count": len(kept), "unsafe": unsafe, "disk": disk(root)}


def cmd_plan(a):
    root = project_root(a.project)
    plan = make_plan(root, a.extra, decode=not a.no_decode)
    out = Path(a.out) if a.out else root / ".film-editor" / f"housekeeping-plan-{dt.date.today():%Y%m%d}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(plan, indent=1))
    if a.json:
        print(json.dumps(plan, indent=1))
        return 0
    print(f"plan        : {out}")
    for k, v in sorted(plan["totals_gb"].items()):
        print(f"  {k:<26}{v:8.2f} GB")
    print(f"  {'TOTAL':<26}{plan['total_gb']:8.2f} GB in {len(plan['entries'])} files")
    print(f"kept        : {plan['kept_count']} candidates kept (in use, unverified, harness files)")
    print(f"unsafe      : {len(plan['unsafe'])} skipped because referenced by a .prproj")
    print("apply with  : storage.py apply --plan " + str(out) + " --yes   (after the director approves the plan)")
    return 0


def cmd_apply(a):
    if not a.yes:
        sys.exit("refused: pass --yes after the plan has been reviewed")
    plan = json.loads(Path(a.plan).read_text())
    root = Path(plan["project"])
    allowed = [Path(r) for r in plan["allowed_roots"]]
    refs = referenced_paths(root)
    log = root / ".film-editor" / "housekeeping.jsonl"
    done, skipped, freed = 0, 0, 0
    for e in plan["entries"]:
        p = Path(e["path"])
        why = None
        if e["class"] in PROTECTED:
            why = "protected class"
        elif p.is_symlink() or not p.is_file():
            why = "missing or symlink"
        elif p.stat().st_size != e["size"]:
            why = "size changed since plan"
        elif not any(str(p.resolve()).startswith(str(r) + os.sep) for r in allowed):
            why = "outside allowed roots"
        elif norm(p) in refs:
            why = "now referenced by a .prproj"
        elif time.time() - p.stat().st_mtime < IN_USE_SECONDS:
            why = "modified in the last hour"
        elif SOURCE_DIR_RE.match(os.path.relpath(str(p), root).split(os.sep)[0]) or os.path.relpath(str(p), root).startswith("exports" + os.sep):
            why = "source or exports folder"
        rec = {"at": dt.datetime.now().astimezone().isoformat(timespec="seconds"), "path": str(p), "bytes": e["bytes"],
               "class": e["class"], "reason": e["reason"]}
        if why:
            rec.update(action="skipped", why=why)
            skipped += 1
        else:
            p.unlink()
            rec["action"] = "deleted"
            done += 1
            freed += e["bytes"]
        with log.open("a") as fh:
            fh.write(json.dumps(rec) + "\n")
    print(f"deleted {done} files ({freed / GB:.2f} GB), skipped {skipped}; log: {log}")
    d = disk(root)
    print(f"now {d['free_gb']:.1f} GB free")
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("status"); s.add_argument("--project", required=True); s.add_argument("--need-gb", type=float)
    s = sub.add_parser("estimate"); s.add_argument("--project", required=True); s.add_argument("--minutes", type=float, required=True)
    s.add_argument("--res", default="1920x1080"); s.add_argument("--prores", nargs="?", const="hq", choices=["hq", "422", "4444"])
    s.add_argument("--copies", type=int, default=2)
    for name in ("audit", "plan"):
        s = sub.add_parser(name); s.add_argument("--project", required=True); s.add_argument("--extra", nargs="*", default=[])
        s.add_argument("--json", action="store_true")
        if name == "plan":
            s.add_argument("--out"); s.add_argument("--no-decode", action="store_true")
    s = sub.add_parser("verify-export"); s.add_argument("master"); s.add_argument("export")
    s = sub.add_parser("apply"); s.add_argument("--plan", required=True); s.add_argument("--yes", action="store_true")
    a = p.parse_args()
    fn = {"status": cmd_status, "estimate": cmd_estimate, "audit": cmd_audit, "plan": cmd_plan,
          "verify-export": cmd_verify, "apply": cmd_apply}[a.cmd]
    sys.exit(fn(a))


if __name__ == "__main__":
    main()
