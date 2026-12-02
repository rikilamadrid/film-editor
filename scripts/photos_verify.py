#!/usr/bin/env python3
"""Verify that local originals also exist, byte for byte, in Apple Photos (PhotoKit). Standard library only; macOS.

  photos_verify.py status                                   Photos authorization (never prompts)
  photos_verify.py index [--refresh] [--max-age-hours N]    private metadata index of the library (no network)
  photos_verify.py match  --path FILE_OR_DIR ... | --project ROOT [--sources] [--json]
                                                            strong / weak / none candidates (no network)
  photos_verify.py verify --path ... | --project ROOT [--sources] [--limit N] [--floor-gb 60] [--dry-run]
                          [--include-weak] [--expect-manifest JSON] [--expect-sha256 HEX] [--recheck]
                          [--timeout S]                     streams originals from Photos into SHA-256, serially

Matching: (lower-cased file name, size) is a strong candidate; size alone is weak and counts only when the hash
confirms it (verify --include-weak). Only original resources are compared (never edits); Live Photos and RAW+JPEG
pairs have several resources and match by resource size.

verify downloads iCloud-only originals through Photos (network ~ bytes verified) and Photos keeps them in its
library (internal disk grows ~ bytes downloaded). It estimates both first, re-checks a free-space floor before
EVERY file (default: the storage policy's warning tier, 60 GB) and stops cleanly below it. Results are resumable:
<project>/.film-editor/photos-verify/results.jsonl, or FILM_EDITOR_HOME/photos-verify/results.jsonl for loose
paths. An unchanged verified file is never hashed again. A Photos error (network, iCloud, throttling, timeout) is
recorded as "error" and retried on the next run, never as a mismatch. No Photos access stops the whole run.

Evidence: "photos-verified" means another accessible copy on the same Apple account. It is NOT an independent
backup (iCloud sync can propagate a deletion) and is weaker than "second-independent-copy".
The index and the results contain personal identifiers: they are private (0600) and never committed.

The PhotoKit tool is scripts/photos_kit.swift, compiled on demand and cached (keyed by source hash) under
FILM_EDITOR_HOME/cache/bin/ (swift_tools.py); the helper, the index and matching are shared with photos_import.py and
media_catalog.py through photos_lib.py. Nothing is ever written inside a .photoslibrary package.
SPLICE87_PHOTOKIT or --photokit points at another binary (tests use a fake).
Exit codes: 0 done; 1 usage or failure; 2 done with mismatches; 3 no Photos access; 4 stopped at the floor.
"""
import argparse
import hashlib
import json
import os
import shutil  # noqa: F401  (tests patch PV.shutil.which for the compile path)
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from splice_home import data_home  # noqa: E402
import photos_lib as PL  # noqa: E402
from photos_lib import (NoAccess, Matcher, append_private, auth_message, build_index, cache_dir,  # noqa: E402,F401
                        index_path, library_mtime, library_path, load_index, now, private_dir, read_jsonl,
                        refuse_photos_library, staleness, write_private_json)
import storage as S  # noqa: E402

SCHEMA = PL.SCHEMA
EVIDENCE = "photos-verified"
EVIDENCE_NOTE = "another accessible copy in Apple Photos on the same account; not an independent backup"
RESULTS_REL = ".film-editor/photos-verify/results.jsonl"
SOURCE_PARTS = {"footage", "originals", "original", "source", "sources", "camera", "raw", "takeout", "photos"}
MEDIA = {".jpg", ".jpeg", ".heic", ".heif", ".png", ".gif", ".tif", ".tiff", ".webp", ".bmp", ".dng", ".cr2", ".cr3",
         ".arw", ".nef", ".raf", ".orf", ".rw2", ".raw", ".srw", ".pef", ".mov", ".mp4", ".m4v", ".avi", ".3gp",
         ".mts", ".m2ts", ".mkv", ".insv", ".insp"}
DEFAULT_LIBRARY = PL.DEFAULT_LIBRARY
AUTH = PL.AUTH
EXIT_DONE, EXIT_FAIL, EXIT_MISMATCH, EXIT_NO_ACCESS, EXIT_FLOOR = 0, 1, 2, 3, 4
RUN = subprocess.run         # injectable


def gb(n):
    return f"{(n or 0) / S.GB:.2f} GB"


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(4 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------- the PhotoKit tool (shared: photos_lib.py)

def photokit_bin(explicit=None):
    return PL.photokit_bin(explicit, run=lambda *a, **k: RUN(*a, **k))


def authorization(exe):
    return PL.authorization(exe, run=lambda *a, **k: RUN(*a, **k))


def get_index(exe, refresh=False, max_age_hours=24.0, log=None):
    return PL.get_index(exe, refresh, max_age_hours, log, run=lambda *a, **k: RUN(*a, **k))


# ---------------------------------------------------------------- local files

def is_source(rel):
    parts = Path(rel).parts
    return bool(parts) and (S.SOURCE_DIR_RE.match(parts[0]) is not None
                            or any(p.casefold() in SOURCE_PARTS for p in parts[:-1]))


def collect(paths=(), project=None, sources=False):
    """[(absolute path, key)]: key is relative to the project when the file lies inside it."""
    root = Path(project).expanduser().resolve() if project else None
    found, seen = [], set()

    def add(p):
        p = p.resolve()
        if p in seen or not p.is_file() or p.is_symlink() or p.suffix.lower() not in MEDIA:
            return
        rel = None
        if root:
            try:
                rel = p.relative_to(root).as_posix()
            except ValueError:
                rel = None
            if rel and (rel.startswith(".film-editor/") or (sources and not is_source(rel))):
                return
        seen.add(p)
        found.append((p, rel or str(p)))

    def walk(top):
        for folder, dirs, names in os.walk(top, followlinks=False):
            dirs[:] = sorted(d for d in dirs if d != ".film-editor" and not d.startswith(".")
                             and not d.endswith((".photoslibrary", ".prproj")))
            for n in sorted(names):
                if not n.startswith("."):
                    add(Path(folder) / n)

    for raw in paths or ([root] if root else []):
        p = Path(raw).expanduser()
        if p.is_dir():
            walk(p)
        elif p.is_file():
            add(p)
        else:
            raise SystemExit(f"not found: {p}")
    return root, found


def results_path(root):
    return (root / RESULTS_REL) if root else data_home() / "photos-verify" / "results.jsonl"


def latest_results(path):
    out = {}
    for r in read_jsonl(path):
        if r.get("path"):
            out[r["path"]] = r
    return out


def load_expected(manifest, root):
    """{absolute path: sha256} from a JSON manifest: {path: sha}, [{path|local_path, sha256}], or nested
    (photos-manifest.json with companions)."""
    doc = json.loads(Path(manifest).read_text())
    base = root or Path(manifest).resolve().parent
    out = {}

    def put(p, h):
        if isinstance(p, str) and isinstance(h, str) and len(h) == 64:
            q = Path(p).expanduser()
            out[str((q if q.is_absolute() else base / q).resolve())] = h.lower()

    def walk(x):
        if isinstance(x, dict):
            if "sha256" in x:
                put(x.get("local_path") or x.get("path"), x["sha256"])
            elif all(isinstance(v, str) for v in x.values()):
                for k, v in x.items():
                    put(k, v)
            for v in x.values():
                if isinstance(v, (list, dict)):
                    walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(doc)
    return out


# ---------------------------------------------------------------- match

def match(paths=(), project=None, sources=False, exe=None, refresh=False, max_age_hours=24.0, log=None):
    exe = exe or photokit_bin()
    doc, stale = get_index(exe, refresh, max_age_hours, log)
    m = Matcher(doc["resources"])
    root, files = collect(paths, project, sources)
    rows, counts = [], {"strong": 0, "weak": 0, "name-only": 0, "none": 0}
    for p, key in files:
        size = p.stat().st_size
        kind, cands = m.match(p.name, size)
        counts[kind] += 1
        rows.append({"path": key, "size": size, "match": kind, "candidates": len(cands),
                     "in_icloud_only": bool(cands) and all(c.get("local") is not True for c in cands)})
    return {"project": str(root) if root else None, "files": len(files), "counts": counts, "rows": rows,
            "authorization": doc["authorization"], "index": {"created_at": doc["created_at"], "stale": stale,
                                                            "resources": doc["count"]["resources"]},
            "note": "candidates only: a name and size match is not proof; `verify` compares SHA-256"}


# ---------------------------------------------------------------- verify

def free_bytes(path=None):
    """Free space on the volume that holds the Photos library (statvfs through storage.disk)."""
    target = library_path() if library_path().exists() else Path.home()
    return int(S.disk(str(path or target))["free_gb"] * S.GB)


def default_floor_gb():
    try:
        return float(S.load_policy()["tiers_gb"]["warning"])
    except SystemExit:
        return 60.0


def hash_in_photos(exe, cand, size, timeout):
    """('ok', sha, bytes) | ('error', reason) | ('not-found', reason) | ('no-access', reason)."""
    cmd = [exe, "hash", "--id", cand["id"], "--size", str(size)]
    if timeout:
        cmd += ["--timeout", str(int(timeout))]
    try:
        r = RUN(cmd, capture_output=True, text=True, timeout=(timeout + 60) if timeout else None)
    except subprocess.TimeoutExpired:
        return ("error", "timed out")
    msg = (r.stderr or r.stdout or "").strip()[-300:]
    if r.returncode == 0:
        parts = (r.stdout or "").split()
        if len(parts) >= 2 and len(parts[0]) == 64:
            return ("ok", parts[0].lower(), int(parts[1]))
        return ("error", f"unreadable output: {r.stdout.strip()[:120]}")
    if r.returncode == 2:
        return ("not-found", msg or "asset or resource of that size not found")
    if r.returncode == 3:
        return ("no-access", msg or "no Photos access")
    return ("error", msg or f"exit {r.returncode}")


def eta(done_bytes, total_bytes, started):
    el = time.time() - started
    if done_bytes <= 0 or el <= 0:
        return "?"
    s = (total_bytes - done_bytes) / (done_bytes / el)
    return f"{int(s // 3600)}h{int(s % 3600 // 60):02d}m" if s >= 3600 else f"{int(s // 60)}m{int(s % 60):02d}s"


def verify(paths=(), project=None, sources=False, limit=None, floor_gb=None, dry_run=False, include_weak=False,
           expect_manifest=None, expect_sha256=None, recheck=False, timeout=3600, exe=None, refresh=False,
           max_age_hours=24.0, max_candidates=3, log=None):
    log = log or (lambda s: print(s, file=sys.stderr, flush=True))
    exe = exe or photokit_bin()
    floor = int((default_floor_gb() if floor_gb is None else floor_gb) * S.GB)
    a = authorization(exe)
    summary = {"verified": 0, "mismatch": 0, "unverified": 0, "error": 0, "skipped": 0}
    report = {"started_at": now(), "dry_run": dry_run, "authorization": a, "summary": summary, "stopped": None,
              "evidence": EVIDENCE, "evidence_note": EVIDENCE_NOTE}
    if not a["access"]:
        report["stopped"] = "no-access"
        report["message"] = auth_message(a)
        return report, EXIT_NO_ACCESS
    if a["limited"]:
        log("warning: " + auth_message(a))
    doc, stale = get_index(exe, refresh, max_age_hours, log)
    report["index"] = {"created_at": doc["created_at"], "stale": stale}
    m = Matcher(doc["resources"])
    root, files = collect(paths, project, sources)
    out = results_path(root)
    report["results"] = str(out)
    prev = latest_results(out)
    expected = load_expected(expect_manifest, root) if expect_manifest else {}
    if expect_sha256 and len(files) != 1:
        raise SystemExit("--expect-sha256 needs exactly one file")
    plan, skipped = [], []
    for p, key in files:
        st = p.stat()
        last = prev.get(key)
        if last and not recheck and last.get("status") in ("verified", "mismatch", "unverified") \
                and last.get("size") == st.st_size and last.get("mtime_ns") == st.st_mtime_ns:
            skipped.append((key, last["status"]))
            continue
        kind, cands = m.match(p.name, st.st_size)
        plan.append({"path": p, "key": key, "size": st.st_size, "mtime_ns": st.st_mtime_ns, "match": kind,
                     "candidates": cands[:max_candidates]})
    summary["skipped"] = len(skipped)
    report["already_done"] = {s: sum(1 for _, x in skipped if x == s) for s in ("verified", "mismatch", "unverified")}
    eligible = [x for x in plan if x["match"] == "strong" or (include_weak and x["match"] == "weak")]
    if limit:
        eligible = eligible[:limit]
    # up-front estimate: what Photos has to download (and then keeps in its library)
    dl = sum(x["size"] for x in eligible if x["candidates"][0].get("local") is not True)
    total = sum(x["size"] for x in eligible)
    free = free_bytes()
    report["estimate"] = {"files": len(eligible), "bytes": total, "download_bytes": dl,
                          "photos_cache_growth_bytes": dl, "free_bytes": free, "floor_bytes": floor,
                          "fits": free - dl >= floor,
                          "note": "network ~ bytes downloaded from iCloud (a failed file is retried whole); Photos "
                                  "keeps downloaded originals in its library, so internal free space drops about as "
                                  "much. Weak candidates may need several downloads."}
    report["not_eligible"] = {k: sum(1 for x in plan if x["match"] == k)
                              for k in ("weak", "name-only", "none") if k != "weak" or not include_weak}
    log(f"{len(eligible)} files to verify ({gb(total)}); about {gb(dl)} to download from iCloud; "
        f"{gb(free)} free, floor {gb(floor)}" + ("" if report["estimate"]["fits"] else
                                                 " — the floor will be reached before the end"))
    if dry_run:
        report["would_verify"] = [{"path": x["key"], "size": x["size"], "match": x["match"]} for x in eligible]
        return report, EXIT_DONE
    started, done_bytes = time.time(), 0
    for n, x in enumerate(eligible, 1):
        need = x["size"] if x["candidates"][0].get("local") is not True else 0
        free = free_bytes()
        if free - need < floor:
            report["stopped"] = "floor"
            report["message"] = (f"stopped before {x['key']}: {gb(free)} free, this file may need {gb(need)}, "
                                 f"floor {gb(floor)}. Free space (or lower --floor-gb) and run again; it resumes.")
            log(report["message"])
            break
        abs_key = str(x["path"])
        if expect_sha256:
            want, source = expect_sha256.lower(), "provided"
        elif abs_key in expected:
            want, source = expected[abs_key], "manifest"
        else:
            want, source = sha256(x["path"]), "local"
        rec = {"path": x["key"], "size": x["size"], "mtime_ns": x["mtime_ns"], "match": x["match"],
               "expected_sha256": want, "expected_from": source}
        outcomes, reasons = [], []
        for cand in x["candidates"]:
            res = hash_in_photos(exe, cand, x["size"], timeout)
            if res[0] == "no-access":
                report["stopped"] = "no-access"
                report["message"] = f"Photos access was lost: {res[1]}"
                break
            if res[0] == "ok":
                outcomes.append("verified" if res[1] == want else "different")
                rec.update({"photos_id": cand["id"], "photos_sha256": res[1], "photos_bytes": res[2]})
                if res[1] == want:
                    break
            else:
                outcomes.append(res[0])
                reasons.append(res[1])
        if report["stopped"] == "no-access":
            break
        # verified only on identical bytes; any Photos error means "try again later", never a mismatch
        if "verified" in outcomes:
            status = "verified"
        elif "error" in outcomes:
            status, rec["reason"] = "error", "; ".join(r for r in reasons if r)[:300]
        elif "different" in outcomes and x["match"] == "strong":
            status, rec["reason"] = "mismatch", "same name and size in Photos but different bytes: NOT verified"
        else:
            status = "unverified"
            rec["reason"] = ("no size-only candidate had the same bytes" if "different" in outcomes
                             else "; ".join(reasons)[:300] or "not found in Photos")
        rec["status"] = status
        if status == "verified":
            rec["evidence"] = EVIDENCE
        append_private(out, rec)
        summary[status] += 1
        done_bytes += x["size"]
        log(f"[{n}/{len(eligible)}] {status:10} {gb(done_bytes)} of {gb(total)}  ETA {eta(done_bytes, total, started)}")
    report["finished_at"] = now()
    report["limited_note"] = auth_message(a) if a["limited"] else None
    if report["stopped"] == "no-access":
        return report, EXIT_NO_ACCESS
    if report["stopped"] == "floor":
        return report, EXIT_FLOOR
    return report, EXIT_MISMATCH if summary["mismatch"] else EXIT_DONE


# ---------------------------------------------------------------- evidence for other tools (cleanup, archival)

def photos_evidence(root, rel, deep=False, _cache=None):
    """The latest photos-verified evidence for a production file, or None. Valid only while the file is unchanged
    since verification: same size and mtime, and (deep=True) the same SHA-256 re-computed now."""
    root = Path(root)
    latest = _cache if _cache is not None else latest_results(results_path(root))
    r = latest.get(rel)
    if not r or r.get("status") != "verified" or not r.get("expected_sha256"):
        return None
    try:
        st = os.stat(root / rel)
    except OSError:
        return None
    if st.st_size != r.get("size") or st.st_mtime_ns != r.get("mtime_ns"):
        return None
    if deep and sha256(root / rel) != r["expected_sha256"]:
        return None
    return {"evidence": EVIDENCE, "verified_at": r.get("at"), "sha256": r["expected_sha256"], "match": r.get("match"),
            "checked": "size+mtime+sha256" if deep else "size+mtime", "note": EVIDENCE_NOTE}


def evidence_map(root):
    """{rel: record} of the latest verified results (call photos_evidence(root, rel, _cache=...) per file)."""
    return latest_results(results_path(Path(root)))


# ---------------------------------------------------------------- CLI

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--photokit", help="PhotoKit tool binary (default: compile scripts/photos_kit.swift)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    ix = sub.add_parser("index")
    ix.add_argument("--refresh", action="store_true")
    ix.add_argument("--max-age-hours", type=float, default=24.0)
    for name in ("match", "verify"):
        p = sub.add_parser(name)
        p.add_argument("--path", nargs="+", action="extend", default=[])
        p.add_argument("--project")
        p.add_argument("--sources", action="store_true", help="only source folders of the project")
        p.add_argument("--refresh", action="store_true", help="rebuild the index first")
        p.add_argument("--max-age-hours", type=float, default=24.0)
        p.add_argument("--json", action="store_true")
    v = sub.choices["verify"]
    v.add_argument("--limit", type=int)
    v.add_argument("--floor-gb", type=float, help="internal free-space floor (default: storage policy warning tier)")
    v.add_argument("--dry-run", action="store_true", help="estimate only; Photos is not asked for any data")
    v.add_argument("--include-weak", action="store_true", help="also hash size-only candidates")
    v.add_argument("--expect-manifest", help="JSON with known SHA-256 per path (skips local hashing)")
    v.add_argument("--expect-sha256", help="known SHA-256 of the single --path file")
    v.add_argument("--recheck", action="store_true", help="hash again files already verified, mismatched or unverified")
    v.add_argument("--timeout", type=int, default=3600, help="seconds per file before it counts as an error")
    a = ap.parse_args(argv)
    if a.cmd in ("match", "verify") and not (a.path or a.project):
        ap.error("give --path or --project")
    log = lambda s: print(s, file=sys.stderr, flush=True)  # noqa: E731
    try:
        exe = photokit_bin(a.photokit)
        if a.cmd == "status":
            st = authorization(exe)
            st["message"] = auth_message(st)
            print(json.dumps(st, indent=2))
            return EXIT_DONE if st["access"] else EXIT_NO_ACCESS
        if a.cmd == "index":
            doc, why = get_index(exe, a.refresh, a.max_age_hours, log)
            print(json.dumps({"path": str(index_path()), "created_at": doc["created_at"], "count": doc["count"],
                              "library": doc["library"], "authorization": doc["authorization"], "stale": why},
                             indent=2))
            return EXIT_DONE
        if a.cmd == "match":
            r = match(a.path, a.project, a.sources, exe, a.refresh, a.max_age_hours, log)
            if a.json:
                print(json.dumps(r, indent=2, ensure_ascii=False))
            else:
                c = r["counts"]
                print(f"{r['files']} files: {c['strong']} strong (name+size), {c['weak']} weak (size only), "
                      f"{c['name-only']} name only (size unknown in Photos), {c['none']} not in Photos")
                if r["index"]["stale"]:
                    print("index stale: " + "; ".join(r["index"]["stale"]))
            return EXIT_DONE
        r, code = verify(a.path, a.project, a.sources, a.limit, a.floor_gb, a.dry_run, a.include_weak,
                         a.expect_manifest, a.expect_sha256, a.recheck, a.timeout, exe, a.refresh, a.max_age_hours,
                         log=log)
        if a.json:
            print(json.dumps(r, indent=2, ensure_ascii=False))
        else:
            s = r["summary"]
            print(f"verified {s['verified']}, mismatch {s['mismatch']}, unverified {s['unverified']}, "
                  f"error {s['error']}, skipped {s['skipped']}" + (f"  (stopped: {r['stopped']})" if r["stopped"] else ""))
            if r.get("message"):
                print(r["message"])
            print(f"evidence class: {EVIDENCE} ({EVIDENCE_NOTE})")
        return code
    except NoAccess as e:
        print(f"STOPPED: {e}", file=sys.stderr)
        return EXIT_NO_ACCESS
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return EXIT_FAIL


if __name__ == "__main__":
    sys.exit(main())
