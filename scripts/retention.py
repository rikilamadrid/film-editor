#!/usr/bin/env python3
"""Automatic superseded-version retention: the latest validated version plus a reliable rollback, nothing more.

A production accumulates versions (v01, v02, ...). Once a newer version is VALIDATED, older ones are superseded:
their exports, renders and plan files are dead weight, except the one rollback. This decides which, and moves the
rest into a reversible holding folder. It never deletes. Removing held files for good is `purge`, which refuses
unless every held file has a verified independent copy (archive), and which asks for a plan.

    retention.py status   --project ROOT [--film F]                       classify every version, with reasons
    retention.py validate --project ROOT --version v04 --master FILE [--film F] [--by WHO]
                                                                          record that v04's master is good (sha256)
    retention.py plan     --project ROOT [--film F] [--out FILE]          dry run: what would be held, what is protected
    retention.py hold     --plan FILE --yes                               move the superseded files to the holding folder
    retention.py restore  --project ROOT                                  put held files back
    retention.py purge    --project ROOT --archive-root DIR --yes         delete held files that DIR holds identically
    retention.py gate     --project ROOT [--film F]                       exit 2 while superseded files still occupy the project

Automatic: with `"retention": {"auto": "hold"}` in versions.json, `validate` holds the files it supersedes in the same
step (reversible; a refusal, for example another session's lease or an unmounted volume, leaves the validation in
place and reports why nothing was held). Nothing is ever deleted automatically.

Version records live in <project>/.film-editor/versions.json (the cleanup.py format): films -> versions -> {artifacts,
validated: {at, by, master, sha256}}. Classification, newest first:
  current   the newest validated version
  rollback  the validated version before it (`retention.keep_rollback` in versions.json, default 1)
  approved  named by the lifecycle's deliverables, or `approved: true`
  in-flight newer than the current version and not validated yet (being built or reviewed)
  superseded everything else
Protected, never held: files referenced by any kept version's artifacts or by a Premiere project of the production,
files modified in the last 15 minutes, symlinks, anything outside the production, a production whose lease another
session holds, and a project whose volume is not the one expected (UUID) or is not mounted. Exit 0, 2 refused.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cleanup as C  # noqa: E402
import storage_plan as SP  # noqa: E402

RECENT_SECONDS = 15 * 60
HOLDING = ".film-editor/retention-hold"


class Refused(Exception):
    pass


def vkey(text):
    m = re.search(r"v(\d+)", str(text), re.I)
    return int(m.group(1)) if m else None


def sha256(path, block=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(block), b""):
            h.update(chunk)
    return h.hexdigest()


def load(root):
    doc = C.load_versions(Path(root))
    if doc is None:
        raise Refused(f"{root} has no .film-editor/versions.json: nothing records its versions, so nothing is superseded")
    return doc


def approved_versions(root):
    try:
        import lifecycle
        doc = lifecycle.load(Path(root))
        return {vkey(d) for d in (doc.get("deliverables") or []) if vkey(d) is not None}
    except Exception:
        return set()


def classify(root, doc, film=None):
    """{film: [{version, key, role, reasons}]} newest first."""
    keep_roll = int((doc.get("retention") or {}).get("keep_rollback", 1))
    approved = approved_versions(root)
    out = {}
    for fkey, fdoc in doc["films"].items():
        if film and fkey != film:
            continue
        vs = sorted(((vkey(k), k, v or {}) for k, v in (fdoc.get("versions") or {}).items() if vkey(k) is not None),
                    reverse=True)
        valid = [(n, k) for n, k, v in vs if isinstance(v.get("validated"), dict) and v["validated"].get("sha256")]
        current = valid[0][0] if valid else None
        rollback = {n for n, _ in valid[1:1 + keep_roll]}
        rows = []
        for n, k, v in vs:
            if n == current:
                role, why = "current", "the newest validated version"
            elif n in rollback:
                role, why = "rollback", "the validated version before the current one"
            elif n in approved or v.get("approved"):
                role, why = "approved", "recorded as approved (lifecycle deliverables)"
            elif current is None or n > current:
                role, why = "in-flight", "newer than the current validated version, or nothing is validated yet"
            else:
                role, why = "superseded", f"older than v{current:02d} and not its rollback"
            rows.append(dict(version=n, key=k, role=role, why=why))
        out[fkey] = rows
    return out


def artifact_files(root, doc, fkey, vkey_):
    """Files (relative posix paths) the version record names, via cleanup's own reference resolution."""
    root = Path(root).resolve()
    rels = set()
    for a in ((doc["films"][fkey]["versions"][vkey_]) or {}).get("artifacts") or []:
        for q in C._resolve_ref(a, root, root):
            rel = C._rel_in(root, q)
            if rel is None:
                continue
            if q.is_dir() and not q.is_symlink():
                for dp, _dn, fn in os.walk(q):
                    for n in fn:
                        r = C._rel_in(root, Path(dp) / n)
                        if r:
                            rels.add(r)
            else:
                rels.add(rel)
    return rels


def in_working_tree(root, p):
    """A file under a folder that holds its own .git is engineering work, not a production artifact."""
    q = p.parent
    while q != root and root in q.parents:
        if (q / ".git").exists():
            return True
        q = q.parent
    return (root / ".git").exists()


def build_plan(root, film=None, now=None):
    root = Path(root).resolve()
    now = now or time.time()
    doc = load(root)
    classes = classify(root, doc, film)
    protected, hold, notes = {}, [], []
    kept = set()
    for fkey, rows in classes.items():
        for r in rows:
            if r["role"] != "superseded":
                kept |= artifact_files(root, doc, fkey, r["key"])
    try:
        import storage
        referenced = {C._rel_in(root, Path(p)) for p in storage.referenced_paths(root)}
    except Exception as e:                                    # unreadable project files: refuse rather than guess
        raise Refused(f"cannot read the Premiere projects' references ({e}); nothing is held without them")
    for fkey, rows in classes.items():
        for r in rows:
            if r["role"] != "superseded":
                continue
            for rel in sorted(artifact_files(root, doc, fkey, r["key"])):
                p = root / rel
                why = None
                if rel in kept:
                    why = "also an artifact of a kept version"
                elif rel in referenced:
                    why = "referenced by a Premiere project of this production"
                elif in_working_tree(root, p):
                    why = "inside a git working tree (engineering work), never held"
                elif p.is_symlink():
                    why = "a symlink"
                elif not p.is_file():
                    why = "not a regular file (already gone?)"
                elif now - p.stat().st_mtime < RECENT_SECONDS:
                    why = "modified in the last 15 minutes"
                if why:
                    protected[rel] = why
                else:
                    hold.append(dict(path=rel, bytes=p.stat().st_size, version=r["key"], film=fkey))
    return dict(project=str(root), at=time.strftime("%Y-%m-%dT%H:%M:%S"), classes=classes, hold=hold,
                protected=protected, bytes=sum(h["bytes"] for h in hold), notes=notes)


def guard(root):
    """Refusals that apply to anything that moves files: unusable volume, another session's lease."""
    problems = []
    try:
        import production_roots
        problems += production_roots.guard(str(root))
    except Exception as e:
        problems.append(f"production root check failed: {e}")
    try:
        r = subprocess.run([sys.executable, str(Path(__file__).resolve().parent / "session.py"), "check", "--project", str(root)],
                           capture_output=True, text=True, timeout=30)
        if r.returncode != 0 and "held by" in (r.stdout + r.stderr):
            problems.append("another session holds this project's lease: " + (r.stdout + r.stderr).strip()[-200:])
    except (OSError, subprocess.SubprocessError):
        pass
    return problems


def apply_hold(plan, yes=False):
    if not yes:
        raise Refused("pass --yes to move the files; nothing moved")
    root = Path(plan["project"])
    if problems := guard(root):
        raise Refused("; ".join(problems))
    holding = root / HOLDING
    paths, now = [], time.time()
    for h in plan["hold"]:                                    # re-check everything at apply time, as cleanup does
        p = root / h["path"]
        if p.is_symlink() or not p.is_file() or p.stat().st_size != h["bytes"]:
            raise Refused(f"{h['path']} changed since the plan: make a new plan")
        if now - p.stat().st_mtime < RECENT_SECONDS:
            raise Refused(f"{h['path']} was modified in the last 15 minutes")
        try:
            Path(os.path.realpath(p)).relative_to(root.resolve())
        except ValueError:
            raise Refused(f"{h['path']} is outside the production")
        paths.append(p)
    SP.hold(paths, holding)
    return dict(held=len(paths), bytes=sum(h["bytes"] for h in plan["hold"]), holding=str(holding))


def same_volume(a, b):
    return os.stat(a).st_dev == os.stat(b).st_dev


def purge(root, archive_root, yes=False, same_volume=same_volume):
    """Delete held files, but only those the archive holds identically (size and SHA-256). Others stay held."""
    root, archive_root = Path(root).resolve(), Path(archive_root).resolve()
    if not yes:
        raise Refused("pass --yes to delete; nothing deleted")
    if not archive_root.is_dir():
        raise Refused(f"archive root {archive_root} is not available")
    if root in archive_root.parents or archive_root == root or archive_root in root.parents:
        raise Refused("the archive must be outside the production")
    if same_volume(archive_root, root):
        raise Refused("the archive is on the same volume as the production: that is not an independent copy")
    holding = root / HOLDING
    manifest = holding / "manifest.json"
    if not manifest.is_file():
        return dict(deleted=0, kept=0, reason="nothing is held")
    entries = json.loads(manifest.read_text())
    deleted, kept = 0, []
    for e in entries:
        held = holding / Path(e["held"]).name
        rel = os.path.relpath(e["original"], root)
        copy = archive_root / rel
        if held.is_file() and copy.is_file() and copy.stat().st_size == held.stat().st_size and sha256(copy) == sha256(held):
            held.unlink()
            deleted += 1
        else:
            kept.append(e)
    SP._write_manifest(manifest, kept)
    return dict(deleted=deleted, kept=len(kept), reason="kept files have no verified independent copy" if kept else "")


def validate(root, film, version, master, by):
    root = Path(root).resolve()
    master = Path(master)
    if not master.is_file() or master.stat().st_size == 0:
        raise Refused(f"{master} is not a readable master")
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(master)],
                           capture_output=True, text=True)
    if probe.returncode != 0:
        raise Refused(f"{master} cannot be probed: not a valid media file")
    p = root / C.VERSIONS_FILE
    doc = C.load_versions(root) or {"schema": C.SCHEMA, "kind": C.VERSIONS_KIND, "films": {}}
    fdoc = doc["films"].setdefault(film or "*", {"versions": {}})
    key = f"v{vkey(version):02d}"
    rec = fdoc.setdefault("versions", {}).setdefault(key, {})
    rec["validated"] = dict(at=time.strftime("%Y-%m-%dT%H:%M:%S"), by=by or "", master=str(master), sha256=sha256(master))
    arts = rec.setdefault("artifacts", [])
    if str(master) not in arts:
        arts.append(str(master))
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, indent=1))
    os.replace(tmp, p)
    rec["auto"] = None
    if (doc.get("retention") or {}).get("auto") == "hold":       # automatic: validation supersedes older versions
        try:
            plan = build_plan(root, film)
            rec["auto"] = apply_hold(plan, yes=True) if plan["hold"] else dict(held=0)
        except Refused as e:
            rec["auto"] = dict(held=0, refused=str(e))              # validation stands; the hold waits for a clear path
    return rec


def gate(root, film=None):
    plan = build_plan(root, film)
    return dict(ok=not plan["hold"], outstanding_files=len(plan["hold"]), outstanding_bytes=plan["bytes"], plan=plan)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("status", "plan", "gate", "restore"):
        s = sub.add_parser(name)
        s.add_argument("--project", required=True)
        s.add_argument("--film")
        s.add_argument("--json", action="store_true")
        if name == "plan":
            s.add_argument("--out")
    v = sub.add_parser("validate")
    v.add_argument("--project", required=True)
    v.add_argument("--version", required=True)
    v.add_argument("--master", required=True)
    v.add_argument("--film")
    v.add_argument("--by")
    h = sub.add_parser("hold")
    h.add_argument("--plan", required=True)
    h.add_argument("--yes", action="store_true")
    pg = sub.add_parser("purge")
    pg.add_argument("--project", required=True)
    pg.add_argument("--archive-root", required=True)
    pg.add_argument("--yes", action="store_true")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "status":
            classes = classify(Path(a.project).resolve(), load(a.project), a.film)
            for f, rows in classes.items():
                for r in rows:
                    print(f"{f} v{r['version']:02d}: {r['role']:10} {r['why']}")
            return 0
        if a.cmd == "plan":
            plan = build_plan(a.project, a.film)
            text = json.dumps(plan, indent=1)
            if a.out:
                Path(a.out).write_text(text)
            print(f"would hold {len(plan['hold'])} file(s), {plan['bytes'] / 1e6:.1f} MB; {len(plan['protected'])} protected")
            for rel, why in plan["protected"].items():
                print(f"  kept {rel}: {why}")
            return 0
        if a.cmd == "hold":
            print(json.dumps(apply_hold(json.loads(Path(a.plan).read_text()), a.yes)))
            return 0
        if a.cmd == "restore":
            print(json.dumps(SP.restore(Path(a.project) / HOLDING)))
            return 0
        if a.cmd == "purge":
            print(json.dumps(purge(a.project, a.archive_root, a.yes)))
            return 0
        if a.cmd == "validate":
            print(json.dumps(validate(a.project, a.film, a.version, a.master, a.by)["validated"]))
            return 0
        g = gate(a.project, a.film)
        print(f"retention: {'clean' if g['ok'] else str(g['outstanding_files']) + ' superseded file(s) outstanding'}")
        return 0 if g["ok"] else 2
    except Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    except C.Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
