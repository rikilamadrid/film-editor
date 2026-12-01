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


def selected(rel, pol):
    r = rel.replace(os.sep, "/")
    return any(r.startswith(pre) for pre in pol["relocate"]["select"])


def never(path, pol):
    p = str(path).replace(os.sep, "/")
    return any(n in p for n in pol["relocate"]["never"]) or p.endswith((".partial", ".relocating"))


def plan(projects, pol, vault_root, now_ts=None):
    """Read-only. Returns the plan dict: items to move and skipped files with the reason."""
    now_ts = now_ts or time.time()
    rcfg = pol["relocate"]
    min_bytes = float(rcfg["min_mb"]) * 1024 * 1024
    recent = float(rcfg["recent_minutes"]) * 60
    items, skipped = [], []
    for root in projects:
        root = Path(root).resolve()
        prod = root.name
        if prod in pol["protected_productions"]:
            skipped.append({"production": prod, "why": "protected production"})
            continue
        refs = S.referenced_paths(root)
        for fp, st, dup in S.walk_files([root]):
            rel = os.path.relpath(fp, root)
            if not selected(rel, pol) or never(fp, pol) or st.st_size < min_bytes or dup:
                continue
            why = None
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


def copy_verified(src, dest):
    """src -> dest.partial with fsync, then rename. Never overwrites an existing dest."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".partial")
    with open(src, "rb") as a, open(part, "wb") as b:
        shutil.copyfileobj(a, b, COPY_CHUNK)
        b.flush()
        os.fsync(b.fileno())
    shutil.copystat(src, part)
    if dest.exists():
        part.unlink()
        raise Refused(f"{dest} appeared during the copy; nothing overwritten")
    os.rename(part, dest)
    fd = os.open(dest.parent, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def link_ok(src, dest, size):
    """The symlink at src resolves to dest and reads the same size."""
    return (src.is_symlink() and Path(os.path.realpath(src)) == Path(os.path.realpath(dest))
            and os.stat(src).st_size == size)


def relocate_one(it, pol, refs, busy, hasher=None, verify=None, now_ts=None):
    """Move one plan item. Returns ('relocated'|'skipped', detail). Raises Refused on a stop (mismatch, rollback)."""
    hasher = hasher or S.sha256_file
    verify = verify or link_ok
    src, dest, size = Path(it["src"]), Path(it["dest"]), it["bytes"]
    recent = float(pol["relocate"]["recent_minutes"]) * 60
    if src.is_symlink() or not src.is_file():
        return "skipped", "missing or already a symlink"
    st = src.stat()
    if st.st_size != size:
        return "skipped", "size changed since the plan"
    if it["production"] in pol["protected_productions"]:
        return "skipped", "protected production"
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
    hs, hd = hasher(src), hasher(dest)
    if hs != hd:
        if fresh:
            dest.unlink()
        log(op="MISMATCH", src=str(src), dest=str(dest), sha_src=hs, sha_dest=hd, removed_fresh_copy=fresh)
        raise Refused(f"SHA-256 mismatch for {src}: stopped; the original is untouched"
                      + ("; the fresh vault copy was removed" if fresh else ""), 2)
    aside = src.with_name(src.name + ".relocating")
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
    refs = {}
    done = skipped = freed = 0
    for it in planned["items"]:
        if limit and done >= limit:
            break
        if it["project"] not in refs:
            refs[it["project"]] = S.referenced_paths(Path(it["project"]))
        state, detail = relocate_one(it, pol, refs[it["project"]], busy, hasher, verify)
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
