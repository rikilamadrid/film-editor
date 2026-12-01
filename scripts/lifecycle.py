#!/usr/bin/env python3
"""film-editor production lifecycle: Active -> Editing -> Review -> Approved -> Local cleanup -> Archived.

Standard library only. Harness-neutral. A production's state lives in <production>/.film-editor/lifecycle.json
(schema-validated); a machine index in FILM_EDITOR_HOME/productions.json keeps the state of productions whose
local folder is gone. See references/lifecycle.md.

  lifecycle.py status   [--project ROOT ...] [--json]          every production in storage-policy production_roots
  lifecycle.py show     --project ROOT [--json]
  lifecycle.py set      STATE --project ROOT --by WHO [--note TEXT] [--approved-by NAME] [--deliverable SEQ ...]
                        [--archive VAULT_RELATIVE] [--vault-config FILE]
  lifecycle.py verify   --project ROOT [--archive VAULT_RELATIVE] [--vault-config FILE] [--json]   read-only guard run
  lifecycle.py exception --project ROOT --reason TEXT --approved-by NAME --keep PATH [--keep PATH ...]
  lifecycle.py validate FILE

Rules (enforced):
- Only the transitions in TRANSITIONS are allowed; anything else is refused with the allowed next states.
- review -> approved needs --approved-by (the director) and at least one deliverable sequence name.
- approved -> local-cleanup needs the vault project copy verified: the archive envelope on the connected,
  identity-checked Film Vault is intact (every file re-hashed against its manifest), it holds a .prproj, every
  media file the deliverable sequences reference resolves on the vault with matching size and SHA-256, and a full
  local<->vault comparison finds zero local files without an identical vault copy. Only then may local copies be
  removed (vault.py reclaim-plan / reclaim-apply, with the director's approval; this tool deletes no media).
- local-cleanup -> archived re-runs that verification on what is left and needs the local cleanup completed (no
  local files but this state file) or an explicit recorded exception (`exception`, with reason and approver)
  covering every file kept. Archiving writes the record beside the vault envelope and into the machine index, then
  removes only the local state file and empty folders, so the production root holds active productions only.
- Productions listed in storage-policy `protected_productions` are never touched: every command but `status`
  refuses them, and `status` does not read inside them.

Exit codes: 0 ok, 2 refused (guard, protected, invalid state), 1 usage/internal error.
"""
import argparse
import datetime as dt
import gzip
import json
import os
import re
import sys
import tempfile
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import storage as S  # noqa: E402
import vault as V  # noqa: E402

SCHEMA = 1
KIND = "film-editor/production-lifecycle"
STATE_FILE = ".film-editor/lifecycle.json"
INDEX_FILE = "productions.json"
STATES = ["active", "editing", "review", "approved", "local-cleanup", "archived"]
LABELS = {"active": "Active", "editing": "Editing", "review": "Review", "approved": "Approved",
          "local-cleanup": "Local cleanup", "archived": "Archived"}
TRANSITIONS = {
    "active": {"editing"},
    "editing": {"review"},
    "review": {"editing", "approved"},
    "approved": {"editing", "local-cleanup"},       # back to editing reopens the cut
    "local-cleanup": {"approved", "archived"},      # back to approved abandons cleanup (nothing is restored)
    "archived": {"active"},                         # restored from the vault for a new cut
}
WORKING = {"active", "editing", "review"}          # what a production root (Home Videos) should hold
IGNORED_NAMES = {".DS_Store"}
MEDIA_TAGS = {"filepath", "actualmediafilepath", "pathurl", "mediafilepath"}


class Refused(Exception):
    pass


def now():
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


# ---------------------------------------------------------------- state file + schema

def validate(doc):
    """Problems with a lifecycle document (empty list when valid). Hand-written: the skill is stdlib only."""
    errs = []
    if not isinstance(doc, dict):
        return ["not a JSON object"]
    if doc.get("schema") != SCHEMA:
        errs.append(f"schema must be {SCHEMA}")
    if doc.get("kind") != KIND:
        errs.append(f"kind must be {KIND!r}")
    if not isinstance(doc.get("production"), str) or not doc.get("production"):
        errs.append("production must be a non-empty string")
    if doc.get("state") not in STATES:
        errs.append(f"state must be one of {STATES}")
    for key in ("deliverables",):
        v = doc.get(key, [])
        if not isinstance(v, list) or not all(isinstance(x, str) and x for x in v):
            errs.append(f"{key} must be a list of non-empty strings")
    if "archive" in doc and doc["archive"] is not None:
        try:
            V.safe_relative(doc["archive"])
        except V.VaultError as e:
            errs.append(f"archive: {e}")
    ex = doc.get("cleanup_exception")
    if ex is not None:
        if not isinstance(ex, dict) or not all(isinstance(ex.get(k), str) and ex.get(k).strip()
                                               for k in ("reason", "approved_by", "at")):
            errs.append("cleanup_exception needs non-empty reason, approved_by and at")
        elif not isinstance(ex.get("keep"), list) or not ex["keep"] or not all(isinstance(k, str) and k for k in ex["keep"]):
            errs.append("cleanup_exception.keep must be a non-empty list of relative paths")
    hist = doc.get("history")
    if not isinstance(hist, list):
        errs.append("history must be a list")
    else:
        prev = None
        for i, h in enumerate(hist):
            if not isinstance(h, dict) or h.get("to") not in STATES or not h.get("at") or not h.get("by"):
                errs.append(f"history[{i}] needs at, by and a valid to")
                continue
            if h.get("from") is not None and h["from"] not in STATES:
                errs.append(f"history[{i}].from is not a state")
            elif h.get("from") is not None and h["to"] not in TRANSITIONS[h["from"]]:
                errs.append(f"history[{i}] {h['from']} -> {h['to']} is not an allowed transition")
            if prev is not None and h.get("from") != prev:
                errs.append(f"history[{i}] starts from {h.get('from')} but the previous entry ended at {prev}")
            prev = h["to"]
        if hist and isinstance(hist[-1], dict) and doc.get("state") in STATES and hist[-1].get("to") != doc["state"]:
            errs.append("state differs from the last history entry")
    return errs


def fresh(production):
    return {"schema": SCHEMA, "kind": KIND, "production": production, "state": "active", "deliverables": [],
            "history": []}


def state_path(prod):
    return Path(prod) / STATE_FILE


def load(prod):
    """The production's lifecycle document; an unrecorded production is Active. An invalid file is refused,
    never silently reset."""
    p = state_path(prod)
    if not p.is_file():
        doc = fresh(Path(prod).name)
        doc["unrecorded"] = True
        return doc
    try:
        doc = json.loads(p.read_text())
    except ValueError as e:
        raise Refused(f"{p} is not valid JSON: {e}")
    errs = validate(doc)
    if errs:
        raise Refused(f"{p} is invalid: " + "; ".join(errs))
    return doc


def write_atomic(path, doc):
    path = Path(path)
    if path.is_symlink():
        raise Refused(f"refusing a symlink state file: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".lifecycle-", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(doc, f, indent=1, ensure_ascii=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def vault_record(archive, vault_config=None, inspector=None):
    """The lifecycle record kept beside a vault archive envelope (outside data/), or None."""
    vroot, _ = vault_root(vault_config, inspector)
    p = V.safe_under(vroot, archive) / "lifecycle.json"
    if not p.is_file():
        return None
    doc = V.read_json(p)
    errs = validate(doc)
    if errs:
        raise Refused(f"{p} is invalid: " + "; ".join(errs))
    return doc


def load_any(prod, vault_config=None, inspector=None):
    """The local record; when local cleanup removed it (or the whole folder), the copy beside the vault archive
    that the index names."""
    rec = load_index()["productions"].get(str(Path(prod)))
    if state_path(prod).is_file():
        local = load(prod)
        if rec and rec.get("archive") and rec.get("state") in ("local-cleanup", "archived"):
            try:                     # a production restored from the vault brings back the state it was archived with
                newer = vault_record(rec["archive"], vault_config, inspector)
            except Refused:
                newer = None         # vault unplugged: the local record stands
            if newer and len(newer["history"]) > len(local["history"]) and \
                    newer["history"][:len(local["history"])] == local["history"]:
                return newer
        return local
    if rec and rec.get("archive") and rec.get("state") in ("local-cleanup", "archived"):
        doc = vault_record(rec["archive"], vault_config, inspector)
        if doc is not None:
            return doc
        raise Refused(f"{Path(prod).name}: the index says {rec['state']} at {rec['archive']}, but the vault holds no "
                      "lifecycle record there")
    if not Path(prod).is_dir():
        raise Refused(f"production folder not found: {prod}")
    return load(prod)


def save(prod, doc):
    doc = {k: v for k, v in doc.items() if k != "unrecorded"}
    errs = validate(doc)
    if errs:
        raise Refused("refusing to write an invalid lifecycle document: " + "; ".join(errs))
    write_atomic(state_path(prod), doc)
    return doc


def index_path():
    return S.home_dir() / INDEX_FILE


def load_index():
    p = index_path()
    if not p.is_file():
        return {"schema": SCHEMA, "productions": {}}
    try:
        doc = json.loads(p.read_text())
    except ValueError as e:
        raise Refused(f"{p} is not valid JSON: {e}")
    if doc.get("schema") != SCHEMA or not isinstance(doc.get("productions"), dict):
        raise Refused(f"{p} is not a lifecycle index")
    return doc


def update_index(prod, doc, local_present=True):
    idx = load_index()
    idx["productions"][str(Path(prod))] = {"production": doc["production"], "state": doc["state"],
                                          "archive": doc.get("archive"), "local_present": local_present,
                                          "updated_at": now()}
    write_atomic(index_path(), idx)


def is_protected(prod, pol):
    return Path(prod).name in set(pol.get("protected_productions") or [])


# ---------------------------------------------------------------- Premiere project: deliverable sequence media

def _read_prproj(path):
    raw = Path(path).read_bytes()
    try:
        raw = gzip.decompress(raw)
    except OSError:
        pass
    return ET.fromstring(raw)


def _local(tag):
    return tag.split("}")[-1]


def _decode(raw):
    raw = raw.strip()
    if raw.lower().startswith("file:"):
        u = urllib.parse.urlsplit(raw)
        if u.netloc and u.netloc != "localhost":
            return None
        return urllib.parse.unquote(u.path)
    return raw if raw.startswith("/") else None


def sequence_media(prproj, names):
    """{sequence name: [[path, ...] per Media object]} for the named sequences. Walks the project's object graph
    (ObjectRef / ObjectURef to ObjectID / ObjectUID) from each Sequence, so nested sequences, subclips and
    multicam sources count. Over-inclusion only makes the guard stricter. Missing names are omitted."""
    root = _read_prproj(prproj)
    by_id = {}
    for el in root.iter():
        for attr in ("ObjectID", "ObjectUID"):
            if el.get(attr):
                by_id[el.get(attr)] = el
    out = {}
    for seq in (el for el in root.iter() if _local(el.tag) == "Sequence"):
        name = next((c.text.strip() for c in seq if _local(c.tag) == "Name" and c.text), None)
        if name not in names or name in out:
            continue
        seen, stack, media = set(), [seq], []
        while stack:
            el = stack.pop()
            if id(el) in seen:
                continue
            seen.add(id(el))
            if _local(el.tag) == "Media":
                paths = [p for c in el.iter() if _local(c.tag).lower() in MEDIA_TAGS and c.text
                         for p in [_decode(c.text)] if p]
                if paths:
                    media.append(list(dict.fromkeys(paths)))
            for d in el.iter():
                for attr in ("ObjectRef", "ObjectURef"):
                    target = by_id.get(d.get(attr)) if d.get(attr) else None
                    if target is not None and id(target) not in seen:
                        stack.append(target)
        out[name] = media
    return out


# ---------------------------------------------------------------- vault verification

def vault_root(vault_config=None, inspector=None):
    """(root, Vault) for the registered, mounted, identity-checked Film Vault, or Refused."""
    cfg = Path(vault_config) if vault_config else S.home_dir() / "vault.json"
    vault = V.Vault(cfg, inspector=inspector)
    try:
        root, _ = vault.connected()
    except V.VaultError as e:
        raise Refused(f"Film Vault not usable: {e}")
    return root, vault


def _envelope_of(path, vroot):
    """(envelope folder, manifest) for a vault file inside some archive envelope's data/, else (None, None)."""
    cur = Path(path).parent
    while cur != vroot and cur.is_relative_to(vroot):
        if cur.name == "data" and (cur.parent / "manifest.json").is_file():
            try:
                doc = V.read_json(cur.parent / "manifest.json")
                V.validate_manifest(doc)
                return cur.parent, doc
            except (V.VaultError, OSError, ValueError, KeyError):
                return None, None
        cur = cur.parent
    return None, None


def verify_vault_copy(prod, doc, vroot, archive=None, hasher=None, vault=None):
    """The guard for leaving Approved. Returns a report with `ok` and `problems`."""
    hasher = hasher or V.sha256
    prod = Path(prod)
    archive = archive or doc.get("archive")
    problems = []
    rep = {"archive": archive, "deliverables": list(doc.get("deliverables") or []), "problems": problems,
           "media_checked": 0, "local_files": 0, "local_matched": 0, "local_relocated": 0, "unique_local": []}
    if not archive:
        problems.append("no vault archive recorded: pass --archive VAULT_RELATIVE (the vault.py archive destination)")
        rep["ok"] = False
        return rep
    try:
        folder = V.safe_under(vroot, archive)
        mpath = folder / "manifest.json"
        manifest = V.read_json(mpath)
        V.validate_manifest(manifest)
    except (V.VaultError, OSError, ValueError, KeyError) as e:
        problems.append(f"vault archive {archive}: no valid manifest ({e})")
        rep["ok"] = False
        return rep
    if manifest.get("status") != "verified":
        problems.append(f"vault archive {archive} is not verified (status {manifest.get('status')!r}): rerun vault.py archive")
    data = folder / "data"
    if vault is not None:                              # re-hash every archived file against its manifest
        try:
            vault.verify_files(folder, manifest)
        except V.VaultError as e:
            problems.append(f"vault archive {archive} integrity: {e}")
    else:
        problems.append("vault integrity not checked (no connected Vault given)")
    entries = {e["path"]: e for e in manifest["entries"]}
    by_content = {(e["size"], e["sha256"]) for e in manifest["entries"]}
    source_root = Path(manifest.get("source_root") or prod)

    # 1. a project copy on the vault, and every deliverable sequence's media on the vault
    projects = [p for p in entries if p.endswith(".prproj") and not S.is_backup_project("/" + p, "/")]
    rep["vault_projects"] = projects
    if not projects:
        problems.append(f"vault archive {archive} holds no Premiere project (.prproj)")
    if not rep["deliverables"]:
        problems.append("no deliverable sequences recorded (set them when approving: --deliverable NAME)")
    found = {}
    for rel in projects:
        try:
            for name, media in sequence_media(data / rel, set(rep["deliverables"])).items():
                found.setdefault(name, []).extend(media)
        except (OSError, ET.ParseError, EOFError) as e:
            problems.append(f"{rel}: cannot read the vault project copy ({e})")
    for name in rep["deliverables"]:
        if name not in found:
            problems.append(f"deliverable sequence {name!r} not found in the vault project copy")
    cache = {}

    def vault_match(path):
        """None when the referenced file resolves on the vault with a recorded, matching size and SHA-256."""
        p = Path(os.path.normpath(path))
        if p.is_relative_to(source_root) and not p.is_relative_to(vroot):
            p = data / p.relative_to(source_root)         # a reference to the original location: its archived copy
        if not p.is_relative_to(vroot):
            return f"{path}: outside the production and the vault"
        if p.is_symlink() or not p.is_file():
            return f"{path}: not on the vault ({p})"
        env, mdoc = (folder, manifest) if p.is_relative_to(data) else _envelope_of(p, vroot)
        if env is None:
            return f"{path}: on the vault but in no archive manifest, so no recorded checksum"
        rel = str(p.relative_to(env / "data"))
        e = {x["path"]: x for x in mdoc["entries"]}.get(rel) if env != folder else entries.get(rel)
        if e is None:
            return f"{path}: not recorded in the manifest of {env.relative_to(vroot)}"
        if p.stat().st_size != e["size"]:
            return f"{path}: size {p.stat().st_size} differs from the manifest ({e['size']})"
        if str(p) not in cache:
            cache[str(p)] = hasher(p)
        if cache[str(p)] != e["sha256"]:
            return f"{path}: SHA-256 differs from the manifest"
        return None

    for name, media in found.items():
        for paths in media:
            rep["media_checked"] += 1
            why = [vault_match(x) for x in paths]
            if all(why):
                problems.append(f"{name}: {why[0]}")

    # 2. full local <-> vault comparison: zero local files without an identical vault copy
    for fp in walk(prod):
        rel = str(fp.relative_to(prod))
        if rel == STATE_FILE or fp.name in IGNORED_NAMES:
            continue
        rep["local_files"] += 1
        if fp.is_symlink():
            try:
                target = fp.resolve(strict=True)
            except (OSError, RuntimeError):
                rep["unique_local"].append(f"{rel} (dangling link)")
                continue
            if target.is_relative_to(vroot):
                rep["local_relocated"] += 1        # storage_relocate.py moved it to the vault and left a link
            else:
                rep["unique_local"].append(f"{rel} (link outside the vault)")
            continue
        st = fp.stat()
        e = entries.get(rel)
        if e is not None and e["size"] == st.st_size:
            h = hasher(fp)
            if h == e["sha256"]:
                rep["local_matched"] += 1
                continue
            if (st.st_size, h) in by_content:
                rep["local_matched"] += 1
                continue
            rep["unique_local"].append(f"{rel} (differs from the vault copy)")
            continue
        if any(s == st.st_size for s, _ in by_content) and (st.st_size, hasher(fp)) in by_content:
            rep["local_matched"] += 1
            continue
        rep["unique_local"].append(rel if e is None else f"{rel} (differs from the vault copy)")
    if rep["unique_local"]:
        problems.append(f"{len(rep['unique_local'])} local files have no identical vault copy: "
                        + ", ".join(rep["unique_local"][:10]) + (" ..." if len(rep["unique_local"]) > 10 else ""))
    rep["ok"] = not problems
    return rep


def walk(root):
    """Every file and symlink under root, links not followed."""
    for d, dirs, files in os.walk(root, followlinks=False):
        for n in sorted(dirs):
            if os.path.islink(os.path.join(d, n)):
                yield Path(d, n)
        dirs[:] = sorted(n for n in dirs if not os.path.islink(os.path.join(d, n)))
        for n in sorted(files):
            yield Path(d, n)


def remaining_local(prod, doc):
    """Local files other than the state file: (not covered by the cleanup exception, covered)."""
    keep = [k.rstrip("/") for k in ((doc.get("cleanup_exception") or {}).get("keep") or [])]
    left, kept = [], []
    if not Path(prod).is_dir():
        return left, kept
    for fp in walk(prod):
        rel = str(fp.relative_to(prod))
        if rel == STATE_FILE or fp.name in IGNORED_NAMES:
            continue
        (kept if any(rel == k or rel.startswith(k + "/") for k in keep) else left).append(rel)
    return left, kept


# ---------------------------------------------------------------- transitions

def transition(prod, to, by, pol, note=None, approved_by=None, deliverables=(), archive=None, vault_config=None,
               inspector=None, hasher=None):
    prod = Path(prod).expanduser()
    if is_protected(prod, pol):
        raise Refused(f"{prod.name} is a protected production (storage-policy protected_productions): never touched")
    if to not in STATES:
        raise Refused(f"unknown state {to!r}; states: {', '.join(STATES)}")
    if not by or not by.strip():
        raise Refused("--by is required (who records this transition)")
    doc = load_any(prod, vault_config, inspector)
    if not prod.is_dir() and to != "archived":
        raise Refused(f"production folder not found: {prod}")
    cur = doc["state"]
    if to not in TRANSITIONS[cur]:
        raise Refused(f"{LABELS[cur]} -> {LABELS[to]} is not allowed; from {LABELS[cur]}: "
                      + ", ".join(LABELS[s] for s in STATES if s in TRANSITIONS[cur]))
    entry = {"at": now(), "from": cur, "to": to, "by": by.strip()}
    if note:
        entry["note"] = note
    if deliverables:
        doc["deliverables"] = list(dict.fromkeys(deliverables))
    if archive:
        V.safe_relative(archive)
        doc["archive"] = archive
    if to == "approved":
        if not approved_by or not approved_by.strip():
            raise Refused("Approved needs --approved-by (the director's approval, recorded)")
        if not doc.get("deliverables"):
            raise Refused("Approved needs the deliverable sequences: --deliverable NAME (repeatable)")
        entry["approved_by"] = approved_by.strip()
    if to in ("local-cleanup", "archived"):
        vroot, vault = vault_root(vault_config, inspector)
        rep = verify_vault_copy(prod, doc, vroot, hasher=hasher, vault=vault)
        if not rep["ok"]:
            raise Refused(f"{LABELS[to]} refused — the vault copy is not verified:\n  " + "\n  ".join(rep["problems"]))
        entry["evidence"] = {k: rep[k] for k in ("archive", "media_checked", "local_files", "local_matched",
                                                 "local_relocated")}
        entry["evidence"]["verified_at"] = now()
    if to == "archived":
        left, kept = remaining_local(prod, doc)
        if left:
            raise Refused(f"Archived refused — local cleanup is not complete: {len(left)} files remain "
                          f"({', '.join(left[:8])}{' ...' if len(left) > 8 else ''}). Remove them with vault.py "
                          "reclaim-plan / reclaim-apply (director approval), or record an exception with "
                          "`lifecycle.py exception`.")
        entry["evidence"]["kept_by_exception"] = len(kept)
    if to == "active" and cur == "archived":
        if not note:
            raise Refused("reopening an archived production needs --note (why, e.g. a new director's cut)")
        doc.pop("cleanup_exception", None)
    if to == "editing" and cur == "approved" and not note:
        raise Refused("reopening an approved cut needs --note (what changes)")
    doc["state"] = to
    doc["history"].append(entry)
    doc["updated_at"] = entry["at"]
    if to != "archived":
        doc = save(prod, doc)
        if to == "local-cleanup":                 # survives the cleanup that may remove the local folder
            vroot, _ = vault_root(vault_config, inspector)
            V.write_json(V.safe_under(vroot, doc["archive"]) / "lifecycle.json", doc)
        update_index(prod, doc)
        return doc, []
    return archive_record(prod, doc, vault_config, inspector)


def archive_record(prod, doc, vault_config=None, inspector=None):
    """Write the Archived record beside the vault envelope and into the index; then remove the local state file
    and empty folders unless an exception keeps files there."""
    doc = {k: v for k, v in doc.items() if k != "unrecorded"}
    errs = validate(doc)
    if errs:
        raise Refused("invalid lifecycle document: " + "; ".join(errs))
    vroot, _ = vault_root(vault_config, inspector)
    folder = V.safe_under(vroot, doc["archive"])
    V.write_json(folder / "lifecycle.json", doc)         # beside manifest.json, outside data/: the envelope is unchanged
    left, kept = remaining_local(prod, doc)
    removed = []
    if kept:
        save(prod, doc)
        update_index(prod, doc, local_present=True)
        return doc, removed
    if not Path(prod).is_dir():
        update_index(prod, doc, local_present=False)
        return doc, removed
    sp = state_path(prod)
    if sp.is_file() and not sp.is_symlink():
        sp.unlink()
        removed.append(str(sp))
    for d, dirs, files in os.walk(prod, topdown=False, followlinks=False):
        names = [n for n in files if n not in IGNORED_NAMES]
        if not names and not any(os.path.exists(os.path.join(d, x)) for x in dirs):
            for n in files:                                    # only .DS_Store
                os.unlink(os.path.join(d, n))
            try:
                os.rmdir(d)
                removed.append(d)
            except OSError:
                pass
    update_index(prod, doc, local_present=Path(prod).exists())
    return doc, removed


def record_exception(prod, pol, reason, approved_by, keep):
    prod = Path(prod).expanduser()
    if is_protected(prod, pol):
        raise Refused(f"{prod.name} is a protected production: never touched")
    if not (reason or "").strip() or not (approved_by or "").strip() or not keep:
        raise Refused("an exception needs --reason, --approved-by and at least one --keep PATH")
    doc = load(prod)
    if doc["state"] not in ("approved", "local-cleanup"):
        raise Refused(f"cleanup exceptions are recorded in Approved or Local cleanup, not {LABELS[doc['state']]}")
    for k in keep:
        V.safe_relative(k)
        if not (prod / k).exists():
            raise Refused(f"--keep {k}: not found in {prod}")
    doc["cleanup_exception"] = {"reason": reason.strip(), "approved_by": approved_by.strip(), "at": now(),
                                "keep": sorted(set(k.rstrip("/") for k in keep))}
    return save(prod, doc)


# ---------------------------------------------------------------- status across production roots

def production_status(prod, pol, internal=None, measure=True):
    prod = Path(prod)
    row = {"production": prod.name, "path": str(prod), "protected": is_protected(prod, pol), "warnings": []}
    if row["protected"]:
        row["state"] = None
        return row
    try:
        doc = load(prod)
    except Refused as e:
        row["state"] = "invalid"
        row["warnings"].append(str(e))
        return row
    row["state"], row["recorded"] = doc["state"], not doc.get("unrecorded")
    row["internal"] = S.is_internal(prod, internal)
    size = S.dir_allocated(prod) if measure and doc["state"] not in WORKING else None
    row["allocated_gb"] = None if size is None else round(size / S.GB, 2)
    where = "internal storage" if row["internal"] else "the production root"
    gb = f" ({row['allocated_gb']:.1f} GB)" if row.get("allocated_gb") else ""
    if doc["state"] in ("approved", "local-cleanup"):
        row["warnings"].append(f"{prod.name} is {LABELS[doc['state']]} and still occupies {where}{gb}: verify the vault "
                               "copy and finish local cleanup (lifecycle.py verify / set local-cleanup / set archived)")
    elif doc["state"] == "archived":
        ex = doc.get("cleanup_exception") or {}
        row["warnings"].append(f"{prod.name} is Archived but still in {where}{gb}"
                               + (f" by exception ({ex.get('reason')}, approved by {ex.get('approved_by')})" if ex else ""))
    return row


def status(pol, extra=(), internal=None, measure=True):
    rows = [production_status(p, pol, internal, measure)
            for p in S.productions(list(extra), pol.get("production_roots") or [])]
    try:
        idx = load_index()["productions"]
    except Refused as e:
        idx, rows = {}, rows + [{"production": INDEX_FILE, "state": "invalid", "warnings": [str(e)], "protected": False}]
    local = {r["path"] for r in rows}
    for path, rec in sorted(idx.items()):
        if path not in local and not Path(path).exists():
            rows.append({"production": rec["production"], "path": path, "state": rec["state"], "protected": False,
                         "local_present": False, "archive": rec.get("archive"), "warnings": []})
    return rows


def warnings(pol, extra=(), internal=None):
    """Lifecycle warnings for preflight/startup: finished productions still occupying local storage."""
    out = []
    for r in status(pol, extra, internal):
        out.extend(r.get("warnings") or [])
    return out


# ---------------------------------------------------------------- CLI

def _print_rows(rows):
    for r in rows:
        if r.get("protected"):
            print(f"{r['production']:<32} protected — not managed")
            continue
        state = LABELS.get(r["state"], r["state"])
        where = ("vault only" if r.get("local_present") is False else
                 ("internal" if r.get("internal") else "external"))
        size = f"{r['allocated_gb']:.1f} GB" if r.get("allocated_gb") is not None else ""
        rec = "" if r.get("recorded", True) else " (unrecorded: Active by default)"
        print(f"{r['production']:<32} {state:<14} {where:<10} {size:>9}{rec}")
        for w in r.get("warnings") or []:
            print(f"  WARN: {w}")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("status", help="every production in the policy's production_roots, plus --project")
    s.add_argument("--project", action="append", default=[])
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("show")
    s.add_argument("--project", required=True)
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("set", help="move a production to STATE (guarded)")
    s.add_argument("state", choices=STATES)
    s.add_argument("--project", required=True)
    s.add_argument("--by", required=True, help="who records it (agent or person)")
    s.add_argument("--note")
    s.add_argument("--approved-by", help="the director, for Approved")
    s.add_argument("--deliverable", action="append", default=[], help="deliverable sequence name (repeatable)")
    s.add_argument("--archive", help="vault-relative archive destination (vault.py archive --destination)")
    s.add_argument("--vault-config")
    s = sub.add_parser("verify", help="run the vault guard read-only")
    s.add_argument("--project", required=True)
    s.add_argument("--archive")
    s.add_argument("--vault-config")
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("exception", help="record an explicit local-cleanup exception")
    s.add_argument("--project", required=True)
    s.add_argument("--reason", required=True)
    s.add_argument("--approved-by", required=True)
    s.add_argument("--keep", action="append", default=[], required=True)
    s = sub.add_parser("validate")
    s.add_argument("file")
    a = p.parse_args(argv)
    pol = S.load_policy()
    try:
        if a.cmd == "status":
            rows = status(pol, [Path(x).expanduser() for x in a.project])
            print(json.dumps(rows, indent=1)) if a.json else _print_rows(rows)
            return 0
        if a.cmd == "validate":
            errs = validate(json.loads(Path(a.file).read_text()))
            print("valid" if not errs else "INVALID: " + "; ".join(errs))
            return 0 if not errs else 2
        prod = Path(a.project).expanduser()
        if is_protected(prod, pol):
            raise Refused(f"{prod.name} is a protected production (storage-policy protected_productions): never touched")
        if a.cmd == "show":
            doc = load(prod)
            if a.json:
                print(json.dumps(doc, indent=1))
            else:
                print(f"{doc['production']}: {LABELS[doc['state']]}" + (" (unrecorded)" if doc.get("unrecorded") else ""))
                print(f"next        : {', '.join(LABELS[s] for s in STATES if s in TRANSITIONS[doc['state']])}")
                for h in doc["history"][-5:]:
                    print(f"  {h['at']}  {h.get('from') or '-'} -> {h['to']}  by {h['by']}" + (f" — {h['note']}" if h.get("note") else ""))
            return 0
        if a.cmd == "verify":
            doc = load_any(prod, a.vault_config)
            vroot, vault = vault_root(a.vault_config)
            rep = verify_vault_copy(prod, doc, vroot, archive=a.archive, vault=vault)
            if a.json:
                print(json.dumps(rep, indent=1))
            else:
                print(f"archive     : {rep['archive']}")
                print(f"deliverables: {', '.join(rep['deliverables']) or 'none recorded'} — {rep['media_checked']} media checked")
                print(f"local       : {rep['local_files']} files, {rep['local_matched']} identical on the vault, "
                      f"{rep['local_relocated']} relocated links, {len(rep['unique_local'])} unique")
                for pr in rep["problems"]:
                    print(f"PROBLEM: {pr}")
                print("vault copy  : " + ("VERIFIED" if rep["ok"] else "NOT VERIFIED"))
            return 0 if rep["ok"] else 2
        if a.cmd == "exception":
            doc = record_exception(prod, pol, a.reason, a.approved_by, a.keep)
            print(f"exception recorded: keep {', '.join(doc['cleanup_exception']['keep'])}")
            return 0
        if a.cmd == "set":
            doc, removed = transition(prod, a.state, a.by, pol, a.note, a.approved_by, a.deliverable, a.archive,
                                      a.vault_config)
            print(f"{doc['production']}: {LABELS[doc['history'][-1]['from']]} -> {LABELS[doc['state']]}")
            if removed:
                print(f"local stub removed ({len(removed)} paths); the vault record is authoritative")
            return 0
    except Refused as e:
        print(f"REFUSED: {e}")
        return 2
    return 1


if __name__ == "__main__":
    sys.exit(main())
