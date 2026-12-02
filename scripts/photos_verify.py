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
FILM_EDITOR_HOME/cache/bin/; nothing is ever written inside a .photoslibrary package.
SPLICE87_PHOTOKIT or --photokit points at another binary (tests use a fake).
Exit codes: 0 done; 1 usage or failure; 2 done with mismatches; 3 no Photos access; 4 stopped at the floor.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from splice_home import data_home  # noqa: E402
import storage as S  # noqa: E402

SCHEMA = 1
EVIDENCE = "photos-verified"
EVIDENCE_NOTE = "another accessible copy in Apple Photos on the same account; not an independent backup"
RESULTS_REL = ".film-editor/photos-verify/results.jsonl"
SOURCE_PARTS = {"footage", "originals", "original", "source", "sources", "camera", "raw", "takeout", "photos"}
MEDIA = {".jpg", ".jpeg", ".heic", ".heif", ".png", ".gif", ".tif", ".tiff", ".webp", ".bmp", ".dng", ".cr2", ".cr3",
         ".arw", ".nef", ".raf", ".orf", ".rw2", ".raw", ".srw", ".pef", ".mov", ".mp4", ".m4v", ".avi", ".3gp",
         ".mts", ".m2ts", ".mkv", ".insv", ".insp"}
DEFAULT_LIBRARY = Path.home() / "Pictures" / "Photos Library.photoslibrary"
AUTH = {0: "not-determined", 1: "restricted", 2: "denied", 3: "authorized", 4: "limited"}
EXIT_DONE, EXIT_FAIL, EXIT_MISMATCH, EXIT_NO_ACCESS, EXIT_FLOOR = 0, 1, 2, 3, 4
RUN = subprocess.run         # injectable


class NoAccess(Exception):
    pass


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def gb(n):
    return f"{(n or 0) / S.GB:.2f} GB"


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(4 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def refuse_photos_library(path):
    """Never write inside a Photos library package (the bundle belongs to Photos)."""
    p = Path(path).expanduser().resolve()
    if any(part.casefold().endswith(".photoslibrary") for part in p.parts):
        raise SystemExit(f"REFUSING: {p} is inside a Photos library package")
    return p


def private_dir(path):
    path = refuse_photos_library(path)
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def write_private_json(path, doc):
    path = refuse_photos_library(path)
    private_dir(path.parent)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=path.parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(doc, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def append_private(path, record):
    path = refuse_photos_library(path)
    private_dir(path.parent)
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(fd, (json.dumps({"at": now(), **record}, ensure_ascii=False, sort_keys=True) + "\n").encode())
        os.fsync(fd)
    finally:
        os.close(fd)


def read_jsonl(path):
    out = []
    if Path(path).is_file():
        for line in Path(path).read_text(errors="replace").splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                continue                      # a torn last line from an interrupted run
    return out


# ---------------------------------------------------------------- the PhotoKit tool

def photokit_bin(explicit=None):
    exe = explicit or os.environ.get("SPLICE87_PHOTOKIT")
    if exe:
        return str(Path(exe).expanduser())
    src = Path(__file__).with_name("photos_kit.swift")
    if sys.platform != "darwin" or not shutil.which("swiftc"):
        raise SystemExit("missing dependency: Apple Photos verification needs macOS with swiftc (Xcode Command Line "
                         "Tools); the tool is scripts/photos_kit.swift")
    cache = data_home() / "cache" / "bin"          # shared with the other compiled Swift tools, keyed by source hash
    exe = cache / f"photos_kit-{hashlib.sha256(src.read_bytes()).hexdigest()[:12]}"
    if exe.is_file() and os.access(exe, os.X_OK):
        return str(exe)
    cache.mkdir(parents=True, exist_ok=True)
    tmp = cache / f".photos_kit.{os.getpid()}"
    r = RUN(["swiftc", "-O", str(src), "-o", str(tmp)], capture_output=True, text=True)
    if r.returncode:
        tmp.unlink(missing_ok=True)
        raise SystemExit(f"photos_kit.swift failed to compile:\n{r.stderr[-800:]}")
    os.replace(tmp, exe)
    return str(exe)


def authorization(exe):
    r = RUN([exe, "status"], capture_output=True, text=True, timeout=60)
    try:
        doc = json.loads(r.stdout)
    except ValueError:
        raise SystemExit(f"photos_kit status failed ({r.returncode}): {(r.stdout + r.stderr).strip()[-400:]}")
    code = int(doc.get("status", -1))
    return {"status": code, "name": doc.get("name") or AUTH.get(code, "unknown"), "access": code in (3, 4),
            "limited": code == 4}


def auth_message(a):
    if not a["access"]:
        return (f"no Photos access ({a['name']}). Grant it to the app running this tool in System Settings > "
                "Privacy & Security > Photos (this tool never asks: a prompt cannot be answered unattended).")
    if a["limited"]:
        return "limited Photos access: assets not shared with this app are hidden, so results are incomplete."
    return "full Photos access."


# ---------------------------------------------------------------- the index

def cache_dir():
    return data_home() / "cache" / "photos"


def index_path():
    return cache_dir() / "index.json"


def library_path():
    return Path(os.environ.get("SPLICE87_PHOTOS_LIBRARY") or DEFAULT_LIBRARY)


def library_mtime():
    """mtime of the library bundle (a stat of the folder only: nothing inside the bundle is read)."""
    try:
        return os.stat(library_path()).st_mtime
    except OSError:
        return None


def build_index(exe, progress=None):
    a = authorization(exe)
    if not a["access"]:
        raise NoAccess(auth_message(a))
    d = private_dir(cache_dir())
    raw = d / f".raw-{os.getpid()}.json"
    try:
        tail = []
        with subprocess.Popen([exe, "index", "--out", str(raw)], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                              text=True) as p:
            for line in p.stderr:
                tail = (tail + [line])[-20:]
                if progress and line.startswith("progress"):
                    progress(line.strip())
        code, err = p.returncode, "".join(tail)
        if code == 3:
            raise NoAccess(err.strip() or "no Photos access")
        if code:
            raise SystemExit(f"photos_kit index failed ({code}): {err.strip()[-400:]}")
        rows = json.loads(raw.read_text())
    finally:
        raw.unlink(missing_ok=True)
    resources = []
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict) or not r.get("id") or not r.get("name"):
            continue
        size = r.get("size")
        size = int(size) if isinstance(size, (int, float)) and size > 0 else None   # nil / -1: unknown
        local = r.get("local") if isinstance(r.get("local"), bool) else None
        resources.append({"id": r["id"], "name": str(r["name"]), "type": r.get("type"), "size": size, "local": local,
                          "date": r.get("date"), "media": r.get("media"), "dur": r.get("dur")})
    doc = {"schema": SCHEMA, "kind": "splice87/photos-index", "created_at": now(), "created_epoch": time.time(),
           "authorization": a, "library": {"path": str(library_path()), "mtime": library_mtime()},
           "count": {"resources": len(resources), "assets": len({r["id"] for r in resources}),
                     "unknown_size": sum(r["size"] is None for r in resources)},
           "resources": resources}
    write_private_json(index_path(), doc)
    return doc


def staleness(doc, max_age_hours=24.0):
    """Why the cached index may be out of date (empty list: fresh)."""
    why = []
    age = (time.time() - float(doc.get("created_epoch") or 0)) / 3600
    if age > max_age_hours:
        why.append(f"{age:.1f} h old (max {max_age_hours:g} h)")
    lib = (doc.get("library") or {}).get("mtime")
    cur = library_mtime()
    if lib is not None and cur is not None and abs(cur - lib) > 1:
        why.append("the Photos library changed since it was indexed")
    return why


def load_index(max_age_hours=24.0):
    p = index_path()
    if not p.is_file():
        return None, ["no index yet"]
    try:
        doc = json.loads(p.read_text())
    except ValueError:
        return None, ["the cached index is unreadable"]
    if doc.get("schema") != SCHEMA:
        return None, ["the cached index has another schema"]
    return doc, staleness(doc, max_age_hours)


def get_index(exe, refresh=False, max_age_hours=24.0, log=None):
    doc, why = (None, ["refresh requested"]) if refresh else load_index(max_age_hours)
    if doc is None:
        if log:
            log(f"indexing the Photos library ({why[0]}; metadata only, no download)")
        doc = build_index(exe, progress=log)
        why = []
    elif why and log:
        log(f"note: the Photos index is stale ({'; '.join(why)}); `photos_verify.py index --refresh` updates it")
    return doc, why


class Matcher:
    def __init__(self, resources):
        self.by_key, self.by_size, self.by_name = {}, {}, {}
        for r in resources:
            name = r["name"].casefold()
            if r["size"]:
                self.by_key.setdefault((name, r["size"]), []).append(r)
                self.by_size.setdefault(r["size"], []).append(r)
            else:
                self.by_name.setdefault(name, []).append(r)

    def match(self, name, size):
        """('strong'|'weak'|'name-only'|'none', candidates). Locally available resources first (no download)."""
        order = lambda c: (c.get("local") is not True, c["id"])  # noqa: E731
        strong = self.by_key.get((name.casefold(), size))
        if strong:
            return "strong", sorted(strong, key=order)
        weak = self.by_size.get(size)
        if weak:
            return "weak", sorted(weak, key=order)
        if name.casefold() in self.by_name:
            return "name-only", self.by_name[name.casefold()]
        return "none", []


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
