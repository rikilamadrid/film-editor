#!/usr/bin/env python3
"""Vault-first placement: move bulky, Premiere-unreferenced production files to the Film Vault, verified, and
leave a symlink in their place. Standard library only. Called through storage.py:

  storage.py relocate-plan  --project ROOT [--project ROOT ...] [--out FILE]   read-only: what moves, and where
  storage.py relocate-apply --plan FILE --yes [--limit N]                      sequential, resumable, logged

What may move is set by the storage policy (storage.py, `relocate.select` folder prefixes inside a production,
`relocate.never` path fragments, `protected_productions`, `vault_destinations`). Plan and apply are separate:
apply re-checks every file and moves one at a time:

  1. skip if it is a symlink, missing, changed size since the plan, referenced by any .prproj in its production
     (gzip XML, re-read at apply time), open in any process (lsof; if open files cannot be checked, apply refuses),
     modified in the last `relocate.recent_minutes` (default 15), or in a protected production;
  2. copy to <dest>.partial, fsync, rename to <dest> (an existing vault file is reused only if it has the same size;
     a different file at the destination is never overwritten);
  3. SHA-256 of the local file and the vault copy must match; a mismatch removes the fresh copy and stops;
  4. rename the original to <src>.relocating, create the symlink <src> -> <dest>, verify that it resolves to the
     vault copy with the same size; only then unlink the .relocating file. Any failure in 4 rolls back (the link is
     removed and the original renamed back) and stops.

Every action is logged to FILM_EDITOR_HOME/storage-relocations.jsonl. The vault must be connected with its
registered UUID and marker at plan and at apply. Exit codes: 0 ok, 2 refused or SHA mismatch, 3 rolled back.
"""
import datetime as dt
import hashlib
import json
import os
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import storage as S  # noqa: E402

COPY_CHUNK = 16 << 20


def now():
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def log_path():
    return S.home_dir() / "storage-relocations.jsonl"


def log(**rec):
    rec["at"] = now()
    path = log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as fh:
        fh.write(json.dumps(rec) + "\n")


class Refused(Exception):
    def __init__(self, message, code=2):
        super().__init__(message)
        self.code = code


def destination(vault_root, production, rel, pol):
    sub = pol["vault_destinations"].get(production) or pol["vault_default_destination"].format(production=production)
    dest = (Path(vault_root) / sub / rel).resolve()
    if not dest.is_relative_to(Path(vault_root).resolve()):
        raise Refused(f"destination for {production}/{rel} escapes the vault")
    return dest


ORIGINAL_RE = S.SOURCE_DIR_RE


def is_original(rel):
    top = rel.replace(os.sep, "/").split("/")[0]
    return bool(ORIGINAL_RE.match(top)) or top.lower() == "takeout"


def selected(rel, pol):
    """In a `relocate.select` folder. Originals (source folders, Takeout) only when the director has also listed
    the folder in `relocate.originals_allowed`."""
    r = rel.replace(os.sep, "/")
    if not any(r.startswith(pre) for pre in pol["relocate"]["select"]):
        return False
    if is_original(r):
        return any(r.startswith(pre) for pre in pol["relocate"].get("originals_allowed") or [])
    return True


def all_references(projects, pol):
    """Every path any .prproj references, across the given productions and every production under the policy's
    production_roots: a file used by another production's project never moves."""
    refs = set()
    for r in S.productions(projects, pol.get("production_roots") or []):
        refs |= S.referenced_paths(r)
    return refs


def orphans(root):
    """`<src>.relocating` files a crash left between the rename aside and the final unlink."""
    return [fp for fp, st, dup in S.walk_files([Path(root)]) if fp.name.endswith(".relocating")]


def recover(aside, hasher=None):
    """Finish or undo an interrupted relocation: if the link is in place and the vault copy matches the aside file,
    remove the aside; if the original path is empty, rename the aside back. Anything else is left for the director."""
    hasher = hasher or S.sha256_file
    src = aside.with_name(aside.name[:-len(".relocating")])
    if not os.path.lexists(src):
        os.rename(aside, src)
        log(op="recovered-rename-back", src=str(src))
        return "renamed back"
    if src.is_symlink() and Path(os.path.realpath(src)).is_file() and hasher(aside) == hasher(os.path.realpath(src)):
        os.unlink(aside)
        log(op="recovered-finished", src=str(src), dest=os.path.realpath(src))
        return "finished"
    return "left for the director: the path and the aside file differ"


def never(path, pol):
    p = str(path).replace(os.sep, "/")
    return any(n in p for n in pol["relocate"]["never"]) or p.endswith((".partial", ".relocating"))


def lifecycle_refusal(project, pol):
    """Why relocation must not touch this production (protected, or not Approved: lifecycle.gate), else None."""
    import lifecycle as L
    try:
        L.gate(project, L.ARCHIVAL_STATES, "relocation", pol)
    except L.Refused as e:
        return str(e)
    return None


def plan(projects, pol, vault_root, now_ts=None):
    """Read-only. Returns the plan dict: items to move and skipped files with the reason."""
    now_ts = now_ts or time.time()
    rcfg = pol["relocate"]
    min_bytes = float(rcfg["min_mb"]) * 1024 * 1024
    recent = float(rcfg["recent_minutes"]) * 60
    items, skipped = [], []
    refs = all_references(projects, pol)
    for root in projects:
        root = Path(root).resolve()
        prod = root.name
        if prod in pol["protected_productions"]:
            skipped.append({"production": prod, "why": "protected production"})
            continue
        why = lifecycle_refusal(root, pol)
        if why:
            skipped.append({"production": prod, "why": why})
            continue
        for o in orphans(root):
            skipped.append({"production": prod, "src": str(o), "why": "interrupted relocation (.relocating): "
                            "relocate-apply recovers it first"})
        for fp, st, dup in S.walk_files([root]):
            rel = os.path.relpath(fp, root)
            if not selected(rel, pol) or never(fp, pol) or st.st_size < min_bytes or dup:
                continue
            why = lifecycle_refusal(fp, pol)        # per file: a project folder may hold another production
            if why:
                skipped.append({"production": prod, "src": str(fp), "why": why})
                continue
            if S.norm(fp) in refs:
                why = "referenced by a .prproj"
            elif now_ts - st.st_mtime < recent:
                why = f"modified in the last {rcfg['recent_minutes']:g} min"
            dest = destination(vault_root, prod, rel, pol)
            reuse = False
            if not why and (dest.exists() or dest.is_symlink()):
                if dest.is_file() and not dest.is_symlink() and dest.stat().st_size == st.st_size:
                    reuse = True
                else:
                    why = "a different file already exists at the vault destination"
            if why:
                skipped.append({"production": prod, "src": str(fp), "why": why})
                continue
            items.append({"production": prod, "project": str(root), "src": str(fp), "dest": str(dest),
                          "bytes": st.st_size, "reuse": reuse})
    return {"format": 1, "created": now(), "vault_root": str(vault_root), "items": items, "skipped": skipped,
            "copy_gb": round(sum(i["bytes"] for i in items if not i["reuse"]) / S.GB, 3),
            "total_gb": round(sum(i["bytes"] for i in items) / S.GB, 3)}


def full_fsync(fd):
    """fsync, and on macOS F_FULLFSYNC, which also flushes the drive's own cache (plain fsync does not there)."""
    os.fsync(fd)
    if sys.platform == "darwin":
        import fcntl
        try:
            fcntl.fcntl(fd, fcntl.F_FULLFSYNC)
        except OSError:
            pass


def sha_uncached(path, bs=8 << 20):
    """SHA-256 read with the page cache bypassed where the OS allows it (macOS F_NOCACHE), so the vault copy is
    hashed from the drive rather than from what was just written to memory."""
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        if sys.platform == "darwin":
            import fcntl
            try:
                fcntl.fcntl(fh.fileno(), fcntl.F_NOCACHE, 1)
            except OSError:
                pass
        for b in iter(lambda: fh.read(bs), b""):
            h.update(b)
    return h.hexdigest()


def copy_verified(src, dest):
    """src -> dest.partial with a full fsync, then rename. Never overwrites an existing dest; a failed copy (full
    vault, unplugged drive) removes the partial and refuses."""
    part = dest.with_name(dest.name + ".partial")
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        with open(src, "rb") as a, open(part, "wb") as b:
            shutil.copyfileobj(a, b, COPY_CHUNK)
            b.flush()
            full_fsync(b.fileno())
        shutil.copystat(src, part)
    except OSError as e:
        try:
            part.unlink()
        except OSError:
            pass
        log(op="COPY-FAILED", src=str(src), dest=str(dest), error=str(e))
        raise Refused(f"copying {src} to the vault failed ({e}): stopped, the original is untouched")
    if dest.exists():
        part.unlink()
        raise Refused(f"{dest} appeared during the copy; nothing overwritten")
    os.rename(part, dest)
    fd = os.open(dest.parent, os.O_RDONLY)
    try:
        full_fsync(fd)
    finally:
        os.close(fd)


def link_ok(src, dest, size):
    """The symlink at src resolves to dest and reads the same size."""
    return (src.is_symlink() and Path(os.path.realpath(src)) == Path(os.path.realpath(dest))
            and os.stat(src).st_size == size)


def relocate_one(it, pol, refs, busy, hasher=None, verify=None, now_ts=None, vault_root=None):
    """Move one plan item. Returns ('relocated'|'skipped', detail). Raises Refused on a stop (mismatch, rollback).
    The plan is not trusted: the destination must lie in the vault, the source in its production, and the policy's
    selection still apply."""
    hasher = hasher or S.sha256_file
    dest_hasher = hasher if hasher is not S.sha256_file else sha_uncached
    verify = verify or link_ok
    src, dest, size = Path(it["src"]), Path(it["dest"]), it["bytes"]
    recent = float(pol["relocate"]["recent_minutes"]) * 60
    project = Path(it["project"]).resolve()
    if vault_root is not None and not Path(os.path.abspath(dest)).is_relative_to(Path(vault_root).resolve()):
        return "skipped", "destination outside the vault"
    if not Path(os.path.abspath(src)).is_relative_to(project) or project.name != it["production"]:
        return "skipped", "source outside its production"
    rel = os.path.relpath(src, project)
    if not selected(rel, pol) or never(src, pol):
        return "skipped", "no longer selected by the policy"
    if vault_root is not None and Path(os.path.abspath(dest)) != destination(vault_root, it["production"], rel, pol):
        return "skipped", "destination differs from the policy's"
    aside = src.with_name(src.name + ".relocating")
    if os.path.lexists(aside):
        return "skipped", "an earlier .relocating file is in the way (recover it first)"
    if src.is_symlink() or not src.is_file():
        return "skipped", "missing or already a symlink"
    st = src.stat()
    if st.st_size != size:
        return "skipped", "size changed since the plan"
    if it["production"] in pol["protected_productions"]:
        return "skipped", "protected production"
    why = lifecycle_refusal(it["src"], pol)          # the production the file itself belongs to
    if why:
        return "skipped", why
    if S.norm(src) in refs:
        return "skipped", "referenced by a .prproj"
    if str(src) in busy or os.path.realpath(src) in busy:
        return "skipped", "open in a process"
    if (now_ts or time.time()) - st.st_mtime < recent:
        return "skipped", f"modified in the last {pol['relocate']['recent_minutes']:g} min"
    fresh = False
    if dest.exists() or dest.is_symlink():
        if not dest.is_file() or dest.is_symlink() or dest.stat().st_size != size:
            return "skipped", "a different file exists at the vault destination"
    else:
        copy_verified(src, dest)
        fresh = True
    hs, hd = hasher(src), dest_hasher(dest)
    if hs != hd:
        if fresh:
            dest.unlink()
        log(op="MISMATCH", src=str(src), dest=str(dest), sha_src=hs, sha_dest=hd, removed_fresh_copy=fresh)
        raise Refused(f"SHA-256 mismatch for {src}: stopped; the original is untouched"
                      + ("; the fresh vault copy was removed" if fresh else ""), 2)
    os.rename(src, aside)
    try:
        os.symlink(dest, src)
        ok = verify(src, dest, size)
    except OSError:
        ok = False
    if not ok:
        if src.is_symlink():
            src.unlink()
        os.rename(aside, src)
        log(op="ROLLBACK", src=str(src), dest=str(dest))
        raise Refused(f"the symlink for {src} did not verify: rolled back, the original is in place", 3)
    os.unlink(aside)
    log(op="relocated", src=str(src), dest=str(dest), sha256=hs, bytes=size, reused_vault_copy=not fresh)
    return "relocated", hs


def apply(planned, pol, vault, yes, limit=0, open_files=None, hasher=None, verify=None):
    """Apply a saved plan. `vault` is storage.vault_check()'s result, which must match the plan's vault root."""
    if not yes:
        raise Refused("relocation moves files: review the plan, then pass --yes")
    if vault["state"] != "connected":
        raise Refused(f"Film Vault not usable: {vault.get('why') or vault['state']}")
    if Path(vault["root"]).resolve() != Path(planned["vault_root"]).resolve():
        raise Refused("the connected vault is not the one this plan was made for")
    todo = [i for i in planned["items"] if not i["reuse"]]
    need = sum(i["bytes"] for i in todo) / S.GB
    if vault["free_gb"] - need < pol["external_min_free_gb"]:
        raise Refused(f"the vault has {vault['free_gb']:.1f} GB free; copying {need:.1f} GB would leave less than "
                      f"{pol['external_min_free_gb']} GB")
    busy = (open_files or S.open_paths)([i["src"] for i in planned["items"]]) if planned["items"] else set()
    if busy is None:
        raise Refused("open files cannot be checked (lsof unavailable): nothing moved")
    projects = sorted({i["project"] for i in planned["items"]})
    for proj in projects:
        for o in orphans(proj):
            print(f"recover {recover(o, hasher)}: {o}")
    refs = all_references(projects, pol)
    done = skipped = freed = 0
    for it in planned["items"]:
        if limit and done >= limit:
            break
        state, detail = relocate_one(it, pol, refs, busy, hasher, verify, vault_root=vault["root"])
        if state == "relocated":
            done += 1
            freed += it["bytes"]
            print(f"ok   {it['bytes'] / S.GB:7.2f} GB  {it['src']}")
        else:
            skipped += 1
            log(op="skip", src=it["src"], reason=detail)
            print(f"skip {detail}: {it['src']}")
    return {"relocated": done, "skipped": skipped, "freed_gb": round(freed / S.GB, 3)}


def cmd_plan(a):
    pol = S.load_policy()
    v = S.vault_check(a.vault_config)
    if v["state"] != "connected":
        print(f"vault       : {v['state']}" + (f" — {v.get('why')}" if v.get("why") else ""))
        return 2
    p = plan([S.project_root(x) for x in a.project], pol, v["root"])
    out = Path(a.out) if a.out else S.home_dir() / f"relocation-plan-{dt.date.today():%Y%m%d}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(p, indent=1))
    by = {}
    for i in p["items"]:
        by[i["production"]] = by.get(i["production"], 0) + i["bytes"]
    print(f"plan        : {out}")
    print(f"moves       : {len(p['items'])} files, {p['total_gb']:.2f} GB ({p['copy_gb']:.2f} GB to copy)")
    for k, v_ in sorted(by.items(), key=lambda x: -x[1]):
        print(f"  {v_ / S.GB:8.2f} GB  {k}")
    print(f"skipped     : {len(p['skipped'])} (referenced, recent, protected or conflicting)")
    print(f"apply with  : storage.py relocate-apply --plan {out} --yes")
    return 0


def cmd_apply(a):
    pol = S.load_policy()
    try:
        r = apply(json.loads(Path(a.plan).read_text()), pol, S.vault_check(a.vault_config), a.yes, a.limit)
    except Refused as e:
        print(f"relocate    : STOPPED — {e}")
        return e.code
    print(f"relocated {r['relocated']} files ({r['freed_gb']:.2f} GB), skipped {r['skipped']}; log: {log_path()}")
    return 0
