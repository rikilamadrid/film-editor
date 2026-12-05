#!/usr/bin/env python3
"""Native Premiere sequence retention: obsolete version sequences leave the project, safely and provably.

Standard library only. Run only by the single Premiere operator, holding the Premiere lease (a connector contact of any
kind, a read included, checks it first). Drives Premiere through scripts/premiere_client.py, so the deny list applies.

  native_retention.py plan   --project ROOT --expect-project "Film.prproj" [--film F] [--keep 2] [--json]
  native_retention.py apply  --project ROOT --expect-project "Film.prproj" [--film F] [--keep 2] [--max-ops N]
  native_retention.py status --project ROOT                                 the last run, no Premiere

`plan` is the default and changes nothing. `apply` (or `native_build.py --retention apply`, or the automatic checkpoint path
in Autopilot) removes sequences.

POLICY. ONE version authority: `storage_plan.retention_kept` (latest validated version plus one verified rollback per film,
approved/final/keep/delivered versions, in-flight versions). A sequence is removed only when its version is in ITS film's
`superseded`. On top of that, per deliverable format: the sequences of one (film, format) edition (16x9 and 9x16 are
separate editions; a name with no ratio is the "unlabelled" edition) keep their newest `--keep` versions whatever the
authority says (a format whose newest version is older than the film's current one is never emptied).

IDENTITY. A sequence is the connector's id plus a name parsed as <film> [<ratio>] v<NN> (ratios 16x9, 9x16, 1080x1920,
4:5 are reduced to lowest terms; the last vNN is the version). Its film is matched to a versions.json film key by exact parsed name (with only the catch-all key "*" a sequence also needs ownership evidence: a build journal,
or the production's own name). Two sequences claiming the same (film, format, version), a repeated name, two different
version or ratio tokens, a name with no version or no film are AMBIGUOUS: kept and reported, never guessed. Names such as
`X v03 . before <tool> HH:MM:SS` are connector checkpoint copies: removed only with the one superseded sequence they copy.

PROTECTED (kept and reported): the active sequence and every `--protect NAME`; approved or delivered versions (roles from
the authority, exports/delivery.json, lifecycle deliverables, anything the creative review record or notes of
delivery.json name, `protect_sequences` pins in versions.json, a name carrying APPROVED or FINAL); sequences of a build
whose journal has a started step never confirmed (or stopped after its last finished state) and the sequence an update
cloned from; sequences nested in anything kept (transitively); sequences whose media cannot be decoded or that alone
reference offline media; any sequence missing from the saved project file (dependencies unknown); every sequence when the
saved project cannot be read.

EXECUTION (apply, under the lease): verified save (native_build.save_and_verify) -> plan from the SAVED project -> a verified
copy of the saved project (.film-editor/retention/backups/<run>/, the recovery path) -> `delete_sequence` per sequence, each
journaled intent/done (.film-editor/retention/native.jsonl; a re-run reconciles an intent without done against Premiere and
never deletes twice), the lease re-checked for each deletion, the host memory gate and --max-ops between them ->
verified save -> readback: the removed are gone, every other sequence is present with the same id, and the kept sequences
reference exactly the media they did before. Any failure stops with the backup in place and the reason in the report.
Media files are NOT touched here; file retention stays with retention.py / storage_plan.py.

Exit codes (as native_build): 0 done or nothing to remove, 1 usage, 2 refused or a tool failed, 3 connector not configured,
4 Premiere timeout, 5 server/panel failure, 6 readback mismatch, 7 lease or project check failed, 8 paused (bound or host).
"""
import argparse
import glob
import hashlib
import json
import os
import re
import sys
import time
import unicodedata
import uuid
from math import gcd
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cleanup as C  # noqa: E402
import host_memory  # noqa: E402
import lifecycle as L  # noqa: E402
import native_build as nb  # noqa: E402
import premiere_client as prc  # noqa: E402
import storage  # noqa: E402
import storage_plan as SP  # noqa: E402

BuildError = nb.BuildError
RETENTION_DIR = ".film-editor/retention"
JOURNAL = "native.jsonl"
LAST = "native-last.json"
CHECKPOINT = re.compile(r"^(?P<base>.+?)\s*[·•]\s*(?P<what>(?:before|replaced)\b.*)$", re.I)
RATIO = re.compile(r"(?<![0-9A-Za-z.])(\d{1,4})\s*[x×:]\s*(\d{1,4})(?![0-9A-Za-z])", re.I)
APPROVAL_MARK = re.compile(r"\b(APPROVED|FINAL)\b", re.I)
MODES = ("off", "report", "apply")


def fold(text):
    return unicodedata.normalize("NFC", str(text)).casefold()


def words(text):
    return " ".join(re.findall(r"[^\W_]+", fold(text)))


# ------------------------------------------------------------------ identity

def parse_identity(name):
    """What a sequence name says: kind ('version', 'checkpoint-copy' or 'unparseable'), film (normalised words), format
    ('16x9', '9x16'... or 'unlabelled'), version (int), base (the copied sequence's name, checkpoint copies) and the
    problems that make it ambiguous. Never guesses: any problem means the sequence is kept."""
    out = dict(name=name, kind="version", film=None, format="unlabelled", version=None, base=None, problems=[])
    text = (name or "").strip()
    m = CHECKPOINT.match(text)
    if m:
        out.update(kind="checkpoint-copy", base=m["base"].strip())
        text = out["base"]
    versions = {int(x) for x in C.VERSION_TOKEN.findall(text)}
    if not versions:
        out["problems"].append("no version (vNN) in the name")
    elif len(versions) > 1:
        out["problems"].append("two different version tokens in the name")
    else:
        out["version"] = versions.pop()
    ratios = set()
    for a, b in RATIO.findall(text):
        a, b = int(a), int(b)
        if a and b:
            ratios.add(f"{a // gcd(a, b)}x{b // gcd(a, b)}")
    if len(ratios) > 1:
        out["problems"].append("two different format ratios in the name")
    elif ratios:
        out["format"] = ratios.pop()
    stripped = C.VERSION_TOKEN.sub(" ", text)
    stripped = RATIO.sub(" ", stripped)
    out["film"] = words(stripped)
    if not out["film"]:
        out["problems"].append("no film name besides the version")
    if out["problems"] and out["kind"] == "version":
        out["kind"] = "unparseable"
    return out


def match_film_key(name, fkeys):
    """Match the parsed film name to its ownership record. A shared word is insufficient."""
    film = parse_identity(name)["film"]
    hits = [k for k in fkeys if k != "*" and words(k) == film]
    if hits:
        return (hits[0], None) if len(hits) == 1 else (None, "ambiguous film records: " + ", ".join(hits))
    if list(fkeys) == ["*"]:
        return "*", None
    return None, "no versions.json film record names this sequence's film"


# ------------------------------------------------------------------ evidence read from the production

def build_evidence(root, sequences):
    """{sequence id: {'journal': 'finished'|'in-flight'|None, 'why': ..}} from <root>/.film-editor/builds, plus the ids a
    journal in flight names as source or target. Never raises: an unreadable journal counts as in flight."""
    live = {}
    for s in sequences:
        live.setdefault(fold(s["name"]), []).append(s["id"])
    out = {s["id"]: {"journal": None, "why": None} for s in sequences}
    for s in sequences:
        path = nb.journal_path(root, s["name"])
        if not path.is_file():
            old = list(path.parent.glob(glob.escape(path.stem) + ".*.old")) if path.parent.is_dir() else []
            if old:
                out[s["id"]].update(journal="in-flight", why="only a rotated journal survives; identity is unverified")
            continue
        try:
            j = nb.Journal(path)
            why = in_flight(j)
        except (OSError, ValueError, AttributeError) as e:
            j, why = None, f"the build journal cannot be read ({e.__class__.__name__})"
        identity = j.last("state") if j is not None else None
        if identity and identity.get("sequenceId") and identity["sequenceId"] != s["id"]:
            why = "the journal records a different native sequence ID"
        if out[s["id"]]["journal"] != "in-flight":
            out[s["id"]].update(journal="in-flight" if why else "finished", why=why)
        if why and j is not None:
            for rec in j.records:
                for field in ("name", "source", "target"):
                    val = rec.get(field)
                    for sid in live.get(fold(val), []) if isinstance(val, str) else []:
                        if out[sid]["journal"] != "in-flight":
                            out[sid].update(journal="in-flight", why=f"named by the in-flight build journal of {s['name']!r}")
    return out


def in_flight(j):
    """Why a build journal is not at rest (None when it is): a started step with no done, no finished state at all, or a
    halt / pause after the last finished state."""
    open_ = [k for k, v in j.state.items() if "intent" in v and "done" not in v]
    if open_:
        return f"{len(open_)} journaled step(s) started and never confirmed (first: {open_[0]})"
    evs = [r.get("ev") for r in j.records]
    last_state = max((i for i, e in enumerate(evs) if e == "state"), default=None)
    if last_state is None:
        return "the build never recorded a finished state"
    state = j.records[last_state]
    if state.get("readback_problems"):
        return "the build recorded readback problems"
    if state.get("sequenceId") and not state.get("saved"):
        return "the build did not record a verified saved state"
    if any(e in ("halt", "pause") for e in evs[last_state + 1:]):
        return "the build stopped (halt or pause) after its last finished state"
    return None


def named_protection(root, authority, versions):
    """(exact, blobs): folded names that are protected outright and folded texts any sequence name occurring in them
    protects: lifecycle deliverables, the kept versions' records, delivery.json, the creative review record and notes it
    names, and the explicit `protect_sequences` pins of versions.json."""
    exact, blobs = set(), []

    def take(strings, as_exact=False):
        for s in strings:
            if isinstance(s, str) and s.strip():
                (exact.add(fold(s.strip())) if as_exact else blobs.append(fold(s)))
    try:
        take(L.load(root).get("deliverables") or [], as_exact=True)
    except Exception:  # noqa: BLE001 - an unreadable lifecycle record protects nothing it cannot name; versions guard below
        pass
    take((versions.get("retention") or {}).get("protect_sequences") or [], as_exact=True)
    for fkey, fdoc in (versions.get("films") or {}).items():
        if not isinstance(fdoc, dict):
            continue
        take(fdoc.get("protect_sequences") or [], as_exact=True)
        roles = (authority.get(fkey) or {}).get("roles") or {}
        for key, rec in (fdoc.get("versions") or {}).items():
            n = C.version_num(key)
            if not isinstance(rec, dict) or roles.get(n) == "superseded":
                continue
            take(C._json_strings(rec))
    package = Path(root) / "exports" / "delivery.json"
    if os.path.lexists(package) and not package.is_symlink():
        doc = C._load_json(package) or {}
        take(C._json_strings(doc))
        review = doc.get("creative_review") if isinstance(doc, dict) else None
        for ref in (C._json_strings(review) if review else []):
            p = Path(root) / ref if not ref.startswith("/") else Path(ref)
            if ref.lower().endswith((".md", ".json", ".txt")) and p.is_file() and not p.is_symlink():
                try:
                    blobs.append(fold(p.read_text(errors="replace")[:1_000_000]))
                except OSError:
                    pass
    return exact, blobs


# ------------------------------------------------------------------ the decision (pure: no Premiere)

def decide(root, sequences, *, active=(), project_file=None, keep=2, film=None, protect=(), evidence=None):
    """{'remove': [...], 'keep': [...], 'blockers': [...]} for the sequences the connector lists. Every sequence gets a
    decision with its reason; `remove` holds only what passed every guard. Reads versions.json and the saved project."""
    root = Path(root).resolve()
    blockers, notes = [], []
    decisions = {s["id"]: dict(id=s["id"], name=s["name"], action="keep", reason=None, ident=parse_identity(s["name"]))
                 for s in sequences}

    def keep_(d, why):
        if d["action"] == "keep" and d["reason"] is None:
            d["reason"] = why

    versions, authority = None, {}
    try:
        versions = C.load_versions(root)
        authority = SP.retention_kept(root, keep, film) if versions else {}
    except (C.Refused, SP.Refused, ValueError, OSError) as e:
        blockers.append(f"the version authority is unavailable ({e}): nothing is removed")
    if versions is None and not blockers:
        blockers.append("no .film-editor/versions.json: nothing records which versions are superseded")
    if blockers:
        for d in decisions.values():
            keep_(d, blockers[0])
        return _result(decisions, blockers, notes)
    evidence = evidence if evidence is not None else build_evidence(root, sequences)
    exact, blobs = named_protection(root, authority, versions)
    pins = {fold(x) for x in protect} | {fold(x) for x in active}
    prod_words = words(root.name)

    # identity
    claims = {}
    for d in decisions.values():
        i = d["ident"]
        if i["kind"] == "version":
            fkey, why = match_film_key(d["name"], list(authority))
            d["fkey"], d["fkey_why"] = fkey, why
            claims.setdefault((fkey, i["film"], i["format"], i["version"]), []).append(d)
        else:
            d["fkey"] = None
    names = {}
    for d in decisions.values():
        names.setdefault(fold(d["name"]), []).append(d)
    for d in decisions.values():
        i = d["ident"]
        if i["kind"] == "unparseable":
            keep_(d, "unparseable name, kept: " + "; ".join(i["problems"]))
        elif len(names[fold(d["name"])]) > 1:
            keep_(d, "ambiguous: %d sequences are named %r" % (len(names[fold(d["name"])]), d["name"]))
        elif i["kind"] == "version":
            same = claims[(d["fkey"], i["film"], i["format"], i["version"])]
            if len(same) > 1:
                keep_(d, "ambiguous: %d sequences claim %s %s v%02d (%s)"
                      % (len(same), i["film"], i["format"], i["version"], ", ".join(repr(x["name"]) for x in same)))
        if d["reason"]:
            d["ambiguous"] = True

    # policy
    groups = {}
    for d in decisions.values():
        i = d["ident"]
        if d["reason"] or i["kind"] != "version":
            continue
        if d["fkey"] is None:
            keep_(d, d["fkey_why"])
            continue
        groups.setdefault((d["fkey"], i["film"], i["format"]), []).append(d)
    for (fkey, ffilm, fmt), members in groups.items():
        auth = authority[fkey]
        # Two unvalidated edits must not displace the last known recoverable versions of an edition.
        records = {C.version_num(key): rec for key, rec in versions["films"][fkey]["versions"].items()
                   if isinstance(rec, dict)}
        top = set()
        for n in sorted({m["ident"]["version"] for m in members}, reverse=True):
            role = auth["roles"].get(n)
            rec = records.get(n, {})
            if role in ("current", "rollback") or role in ("superseded", "approved") and SP._verify_master(root, rec)[0]:
                top.add(n)
            if len(top) >= keep:
                break
        if len(top) < keep:
            for d in members:
                keep_(d, "edition has insufficient verified versions for rollback")
            continue
        owned_by_film_key = fkey != "*"
        for d in members:
            n = d["ident"]["version"]
            ev = evidence.get(d["id"]) or {}
            d["role"] = auth["roles"].get(n)
            if n not in auth["superseded"]:
                keep_(d, "kept by the version authority (%s)" % (d["role"] or "version not recorded in versions.json"))
            elif n in top:
                keep_(d, "one of the newest %d %s versions of its edition (%s): latest plus rollback per format"
                      % (keep, fmt, ffilm))
            elif not (owned_by_film_key or ev.get("journal") or ffilm == prod_words):
                keep_(d, "no ownership evidence (no build journal, film not named by the production): not ours")

    # protections
    for d in decisions.values():
        if d["reason"]:
            continue
        ev = evidence.get(d["id"]) or {}
        f = fold(d["name"])
        if f in pins or fold(d["id"]) in pins:
            keep_(d, "the active or explicitly protected sequence")
        elif ev.get("journal") == "in-flight":
            keep_(d, "interrupted build, kept until recovered: " + (ev.get("why") or ""))
        elif APPROVAL_MARK.search(d["name"]):
            keep_(d, "named APPROVED or FINAL")
        elif f in exact or any(f in b for b in blobs):
            keep_(d, "approved, delivered or pinned: named by a lifecycle, versions, delivery or creative review record")

    # Checkpoint copies are candidates only with an unambiguously superseded base.
    for d in decisions.values():
        i = d["ident"]
        if i["kind"] != "checkpoint-copy" or d["reason"]:
            continue
        base = names.get(fold(i["base"]), [])
        if i["problems"]:
            keep_(d, "unparseable checkpoint copy, kept: " + "; ".join(i["problems"]))
        elif len(base) != 1 or base[0]["reason"]:
            keep_(d, "checkpoint copy of a sequence that is kept or not identified: kept with it")
        else:
            d["checkpoint_of"] = base[0]["id"]

    # Every protection can introduce a new kept dependency root. Resolve the graph
    # only after the media, active, approval and interrupted-build guards have run.
    if not project_file:
        blockers.append("the saved project file is unknown: dependencies unknown, nothing is removed")
    else:
        try:
            nested, in_file = L.sequence_nesting(project_file)
            media = L.sequence_media(project_file, {d["name"] for d in decisions.values()})
        except (OSError, ValueError, SyntaxError) as e:
            blockers.append(f"the saved project cannot be read ({type(e).__name__}: {e}): dependencies unknown")
    if blockers:
        for d in decisions.values():
            keep_(d, blockers[-1])
        return _result(decisions, blockers, notes)

    for d in decisions.values():
        name = d["name"]
        if name not in in_file:
            keep_(d, "not in the saved project file: its dependencies are unknown")
        for item in media.get(name, []):
            if item["undecodable"]:
                keep_(d, "references media whose path cannot be decoded (status unknown)")
            if any(not os.path.exists(path) for path in item["paths"]):
                keep_(d, "references offline media (status unknown)")

    while True:
        candidates = [d for d in decisions.values() if not d["reason"]]
        kept_names = set(in_file) - {d["name"] for d in candidates}
        for d in candidates:
            users = sorted(name for name in kept_names if d["name"] in nested.get(name, []))
            if users:
                keep_(d, "nested in a kept sequence (%s)" % ", ".join(repr(u) for u in users[:3]))
            base_id = d.get("checkpoint_of")
            if base_id and decisions[base_id]["reason"]:
                keep_(d, "checkpoint copy of a sequence that is kept: kept with it")
        if all(not d["reason"] for d in candidates):
            break

    # Delete a parent before any nested child. A bounded or interrupted pass
    # therefore never leaves a surviving parent with a removed dependency.
    ordered = []
    remaining = {d["name"]: d for d in candidates}
    while remaining:
        used = {child for name in remaining for child in nested.get(name, [])}
        ready = [name for name in remaining if name not in used]
        if not ready:
            for d in remaining.values():
                keep_(d, "unresolved cycle in nested sequence dependencies")
            break
        ordered.extend(remaining.pop(name) for name in ready)
    decisions = {d["id"]: d for d in [*ordered, *(d for d in decisions.values() if d["reason"])]}
    return _result(decisions, blockers, notes)


def _result(decisions, blockers, notes):
    rows = []
    for d in decisions.values():
        i = d["ident"]
        action = "keep" if d["reason"] else "remove"
        rows.append(dict(id=d["id"], name=d["name"], action=action, reason=d["reason"] or
                         ("superseded: older than the kept versions of its edition" if i["kind"] == "version"
                          else "checkpoint copy of a removed sequence"),
                         film=i["film"], format=i["format"], version=i["version"], kind=i["kind"],
                         ambiguous=bool(d.get("ambiguous"))))
    plan_id = hashlib.sha1(json.dumps(sorted((r["id"], r["name"]) for r in rows if r["action"] == "remove")).encode()).hexdigest()[:12]
    return dict(plan_id=plan_id, remove=[r for r in rows if r["action"] == "remove"],
                keep=[r for r in rows if r["action"] == "keep"], blockers=blockers, notes=notes)


# ------------------------------------------------------------------ running it against Premiere

def retention_dir(root):
    return Path(root) / RETENTION_DIR


def write_json(path, doc):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("." + path.name + ".tmp")
    tmp.write_text(json.dumps(doc, indent=1, default=str) + "\n")
    os.replace(tmp, path)


def media_of(project_file, names):
    found = L.sequence_media(project_file, set(names))
    return {n: sorted({p for m in found.get(n, []) for p in m["paths"]}) for n in names}


def backup_project(root, project_file, run_id, plan, override=False):
    """A verified copy of the SAVED project: the recovery path of every sequence this run removes."""
    src = Path(project_file)
    size = src.stat().st_size
    try:
        storage.gate(retention_dir(root), "package", need_gb=size / 1e9, override=override)
    except storage.StorageRefused as e:
        raise BuildError(f"no room for the pre-retention project copy: {e}", 2)
    dest = retention_dir(root) / "backups" / run_id / src.name
    SP.clone(src, dest)
    want, got = SP.digest_file(src), SP.digest_file(dest)
    if want != got:
        raise BuildError(f"the pre-retention project copy {dest} does not match the saved project (sha256): not removing "
                         "anything", 2)
    write_json(dest.parent / "manifest.json", dict(
        kind="splice87/native-retention-backup", run=run_id, source=str(src), copy=str(dest), sha256=got, bytes=size,
        at=time.strftime("%Y-%m-%dT%H:%M:%S"), removes=[dict(id=r["id"], name=r["name"]) for r in plan["remove"]],
        recover="open the copy in Premiere and copy the sequence back into the live project; the live project is never replaced"))
    return str(dest)


class Conn:
    """The connector as the retention step uses it: JSON calls, nothing cached."""

    def __init__(self, client):
        self.client = client

    def __call__(self, tool, **args):
        return self.client.call_json(tool, **args)


def sequence_inventory(call):
    seqs = call("get_sequences")
    if not isinstance(seqs, list) or not all(isinstance(s, dict) and all(isinstance(s.get(k), str) and s[k] for k in ("id", "name")) for s in seqs):
        raise BuildError("get_sequences did not return sequences with an id and a name: nothing is removed", 2)
    ids = {s["id"] for s in seqs}
    if len(ids) != len(seqs):
        raise BuildError("duplicate sequence IDs: the native identity is ambiguous", 2)
    if any(s["name"] in ids - {s["id"]} for s in seqs):
        raise BuildError("a sequence name collides with another sequence ID: connector identity is ambiguous", 2)
    return seqs


def snapshot(call, expect_project, root):
    seqs = sequence_inventory(call)
    info = nb.check_open_project(call, expect_project, root)
    names = [s["name"] for s in seqs if s.get("active")]
    act = info.get("activeSequence") if isinstance(info, dict) else None
    if isinstance(act, dict):
        names.extend(str(act[k]) for k in ("id", "name") if act.get(k))
        act = None
    if isinstance(act, str) and act:
        names.append(act)
    return seqs, sorted(set(names)), info


def run(conn, a):
    """One retention run. `a`: project, expect_project, apply, keep, film, protect, max_ops, lease_every, lease (callable
    or None), gate (MemoryGate or None), storage_override. Returns the report; report['exit'] is the exit code."""
    root = Path(a.project).resolve()
    rep = dict(kind="splice87/native-retention", mode="apply" if a.apply else "report", at=time.strftime("%Y-%m-%dT%H:%M:%S"),
               project=str(root), plan_id=None, remove=[], keep=[], removed=[], blockers=[], backup=None, saved=None,
               readback=None, paused=None, error=None, exit=0, journal=None)
    lease = getattr(a, "lease", None)
    try:
        if lease:
            lease()
        nb.check_open_project(conn, a.expect_project, a.project)
        if a.apply:
            try:
                rep["saved"] = nb.save_and_verify(conn, a.expect_project, a.project, before=lease)
            except nb.SaveUnverified as e:
                raise BuildError(f"refused: the project save could not be verified ({e.why}): nothing was removed", 2)
        seqs, active, info = snapshot(conn, a.expect_project, a.project)
        project_file = (info or {}).get("path")
        plan = decide(root, seqs, active=active, project_file=project_file, keep=a.keep, film=a.film, protect=a.protect)
        rep.update(plan_id=plan["plan_id"], remove=plan["remove"], keep=plan["keep"], blockers=plan["blockers"],
                   project_file=project_file, sequences=len(seqs), active=active)
        jpath = retention_dir(root) / JOURNAL
        rep["journal"] = str(jpath)
        j = nb.Journal(jpath)
        open_ = sorted(k for k, v in j.state.items() if "intent" in v and "done" not in v)
        rep["interrupted_intents"] = open_
        if a.apply and plan["blockers"]:
            raise BuildError("; ".join(plan["blockers"]), 2)
        if a.apply and (plan["remove"] or open_):
            if project_file != rep["saved"]["path"]:
                raise BuildError("the open project path changed after the verified save", 7)
            _apply(conn, a, root, rep, j, plan, seqs, project_file, open_)
    except (BuildError, prc.ClientError, OSError, ValueError) as e:
        rep["error"], rep["exit"] = str(e), getattr(e, "code", 2)
    rep["exit"] = rep["exit"] or (8 if rep["paused"] else 0)
    write_json(retention_dir(root) / LAST, summary(rep))
    return rep


def _apply(call, a, root, rep, j, plan, seqs, project_file, open_):
    lease = getattr(a, "lease", None)
    run_id = time.strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex
    want = {r["id"]: r for r in plan["remove"]}
    # an intent without a done is an interrupted deletion: reconcile it against Premiere, never repeat it blindly
    live = {s["id"]: s["name"] for s in seqs}
    for key in open_:
        sid = key.split(":", 1)[1] if key.startswith("rm:") else None
        intent = j.state[key]["intent"]
        if intent.get("project") and intent["project"] != project_file:
            raise BuildError("an unfinished retention intent belongs to a different project path", 7)
        if sid in live and intent.get("name") != live[sid]:
            raise BuildError("an unfinished retention intent refers to an ID with a different name", 2)
        if sid not in live:
            j.done(key, result="reconciled: the sequence is already gone", id=sid)
        elif sid not in want:
            j.done(key, result="abandoned: the sequence is now protected or no longer planned", id=sid)
    if not plan["remove"]:
        return
    pre = media_of(project_file, [s["name"] for s in seqs])
    rep["backup"] = backup_project(root, project_file, run_id, plan, a.storage_override)
    j.append(ev="run", run=run_id, plan=plan["plan_id"], remove=[dict(id=r["id"], name=r["name"]) for r in plan["remove"]],
             backup=rep["backup"])
    live = {seq["id"]: seq["name"] for seq in seqs}
    for ops, r in enumerate(plan["remove"]):
        if a.max_ops and ops >= a.max_ops:
            rep["paused"] = dict(reason="operation bound", detail=f"{ops} deletions sent (bound {a.max_ops}); run again to continue")
            break
        if a.gate:
            v = a.gate.observe(ops)
            if not v.ok:
                rep["paused"] = dict(reason="memory", detail="; ".join(v.reasons))
                break
        if lease:
            lease()
        now_seqs, active, info = snapshot(call, a.expect_project, root)
        if info["path"] != project_file:
            raise BuildError("the open project path changed during retention", 7)
        if {seq["id"]: seq["name"] for seq in now_seqs} != live:
            raise BuildError("the live sequence inventory changed since the plan", 6)
        if r["name"] in active or r["id"] in active:
            raise BuildError(f"{r['name']!r} became the active sequence since the plan: stopping", 2)
        key = f"rm:{r['id']}"
        j.intent(key, name=r["name"], id=r["id"], run=run_id, project=project_file)
        call("delete_sequence", sequence=r["id"])
        if lease:
            lease()
        after = {seq["id"]: seq["name"] for seq in sequence_inventory(call)}
        del live[r["id"]]
        if after != live:
            problems = []
            if r["id"] in after:
                problems.append(f"{r['name']!r} is still in the project after its removal")
            for sid, name in live.items():
                if after.get(sid) != name:
                    problems.append(f"kept sequence {name!r} ({sid}) is missing or renamed after the deletion")
            rep["readback"] = dict(ok=False, problems=problems or ["unexpected sequence after deletion"])
            raise BuildError("readback mismatch: " + "; ".join(rep["readback"]["problems"]), 6)
        j.done(key, name=r["name"], id=r["id"], run=run_id)
        rep["removed"].append(dict(id=r["id"], name=r["name"], how="deleted"))
    # Verify the durable state after a completed or intentionally bounded pass.
    stopped = None
    try:
        if lease:
            lease()
        if nb.check_open_project(call, a.expect_project, root)["path"] != project_file:
            raise BuildError("the open project path changed before the final save", 7)
        rep["saved_after"] = nb.save_and_verify(call, a.expect_project, a.project, before=lease)
    except nb.SaveUnverified as e:
        stopped = BuildError(f"the save after the removals could not be verified ({e.why}); the pre-retention copy is "
                             f"{rep['backup']}", 2)
    rep["readback"] = readback(call, seqs, rep["removed"], (rep.get("saved_after") or {}).get("path") or project_file,
                               pre)
    j.append(ev="readback", run=run_id, ok=rep["readback"]["ok"], problems=rep["readback"]["problems"][:20])
    if stopped:
        raise stopped
    if not rep["readback"]["ok"]:
        raise BuildError("readback mismatch after the removals: " + "; ".join(rep["readback"]["problems"][:5])
                         + f". Nothing further was removed; the pre-retention copy is {rep['backup']}", 6)


def readback(call, before, removed, project_file, pre_media):
    """Prove the result: removed sequences gone, every other sequence present with its id and name, the kept sequences
    still referencing exactly the media they referenced before."""
    problems = []
    gone_ids = {r["id"] for r in removed}
    now = sequence_inventory(call)
    ids = {s["id"]: s for s in now}
    for sid in gone_ids:
        if sid in ids:
            problems.append(f"{ids[sid]['name']!r} ({sid}) is still in the project after its removal")
    kept = [s for s in before if s["id"] not in gone_ids]
    for s in kept:
        if s["id"] not in ids:
            problems.append(f"kept sequence {s['name']!r} ({s['id']}) is missing after the run")
        elif ids[s["id"]]["name"] != s["name"]:
            problems.append(f"kept sequence {s['name']!r} is now named {ids[s['id']]['name']!r}")
    try:
        in_file = set(C.sequences_of(project_file))
        after = media_of(project_file, [s["name"] for s in kept])
        for r in removed:
            if r["name"] in in_file and not any(s["name"] == r["name"] for s in kept):
                problems.append(f"{r['name']!r} is still in the saved project file")
        for s in kept:
            if s["name"] not in in_file:
                problems.append(f"kept sequence {s['name']!r} is missing from the saved project file")
            elif after.get(s["name"]) != pre_media.get(s["name"]):
                problems.append(f"kept sequence {s['name']!r} references different media than before the run")
    except Exception as e:  # noqa: BLE001 - what cannot be read back is not proven
        problems.append(f"the saved project cannot be read back ({type(e).__name__}: {e})")
    return dict(ok=not problems, problems=problems, sequences_after=len(now), kept_checked=len(kept))


def summary(rep):
    return dict(kind=rep["kind"], at=rep["at"], mode=rep["mode"], plan_id=rep["plan_id"], exit=rep["exit"],
                planned_removals=len(rep["remove"]), removed=len(rep["removed"]), kept=len(rep["keep"]),
                ambiguous=[k["name"] for k in rep["keep"] if k.get("ambiguous")], blockers=rep["blockers"],
                backup=rep["backup"], paused=rep["paused"], error=rep["error"],
                readback_ok=(rep["readback"] or {}).get("ok"), interrupted_intents=rep.get("interrupted_intents") or [],
                next=("python3 scripts/native_retention.py apply --project %s --expect-project NAME" % rep["project"])
                if rep["remove"] and rep["mode"] == "report" else None)


# ------------------------------------------------------------------ checkpoint integration

def resolve_mode(root, flag="auto"):
    """Apply at a validated Autopilot checkpoint and report in the other modes."""
    if flag in MODES:
        return flag
    try:
        brief = json.loads((Path(root) / "editing" / "brief.json").read_text())
        mode = brief.get("mode")
    except (OSError, ValueError, AttributeError):
        mode = None
    return "apply" if mode == "autopilot" else "report"


def at_checkpoint(client, project, expect_project, mode, lease=None, protect=(), keep=2, film=None, max_ops=25,
                  lease_every=1, storage_override=False):
    """The automatic step at a validated checkpoint (an exact saved working version, or a verified review export), with
    a client the caller already holds. Never raises. Returns the run's summary plus its exit code."""
    ns = argparse.Namespace(project=str(project), expect_project=expect_project, apply=(mode == "apply"), keep=keep,
                            film=film, protect=list(protect), max_ops=max_ops, lease_every=lease_every, lease=lease,
                            storage_override=storage_override, gate=_gate())
    try:
        rep = run(Conn(client), ns)
    except Exception as e:  # noqa: BLE001 - the checkpoint step must never take the build down with it
        return dict(mode=mode, exit=2, error=f"retention step failed: {type(e).__name__}: {e}")
    return dict(summary(rep), report=str(retention_dir(project) / LAST))


def _gate(swap_stop_gb=4.0):
    return host_memory.MemoryGate(host_memory.Policy(swap_stop_mb=swap_stop_gb * 1024, swap_growth_stop_mb=swap_stop_gb * 512))


def last_run(root):
    """The last run's summary (native-last.json), for `splice.py status`; None when there is none."""
    try:
        return json.loads((retention_dir(root) / LAST).read_text())
    except (OSError, ValueError):
        return None


# ------------------------------------------------------------------ command line

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=("plan", "apply", "status"))
    ap.add_argument("--project", required=True)
    ap.add_argument("--expect-project", help="the open Premiere project's name, e.g. 'My Film.prproj'")
    ap.add_argument("--film", help="only this versions.json film key")
    ap.add_argument("--keep", type=int, default=2, help="versions kept per film and per format (latest + rollback; default 2)")
    ap.add_argument("--protect", action="append", default=[], metavar="NAME", help="a sequence never to remove (repeatable)")
    ap.add_argument("--max-ops", type=int, default=0, metavar="N", help="remove at most N sequences this run, then verify, "
                    "save and stop with exit 8; run again for the next batch (0 = all)")
    ap.add_argument("--lease-every", type=int, default=1, metavar="N", help=argparse.SUPPRESS)
    ap.add_argument("--swap-stop-gb", type=float, default=4.0)
    ap.add_argument("--timeout", type=float, help="seconds per connector call")
    ap.add_argument("--generation", type=int, help="project-lease generation printed by `session.py claim`")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--assume-lease", nargs="?", const=True, default=False, help=argparse.SUPPRESS)   # fake server tests only
    storage.add_override(ap)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "status":
            doc = last_run(a.project)
            print(json.dumps(doc, indent=1) if doc else "no native retention run recorded")
            return 0
        if not a.expect_project:
            raise BuildError("--expect-project is required (the open project's name)", 1)
        if a.keep < 1:
            raise BuildError("--keep must be at least 1", 1)
        if a.assume_lease and os.environ.get("SPLICE87_APP_BOUNDARY") != "fake":
            raise BuildError("assumed retention leases require the isolated fake-connector test boundary", 7)
        generation = a.generation if a.generation is not None else nb.read_generation(a.project)
        lease = nb.assumed_lease(a.assume_lease) if a.assume_lease else (lambda: nb.check_lease(a.project, generation))
        a.apply = a.cmd == "apply"
        a.lease, a.gate = lease, _gate(a.swap_stop_gb)
        if lease:
            lease()
        with prc.open_client(a.project, a.timeout) as client:
            connected, _ = client.status(wait=15)
            if not connected:
                raise prc.ClientError(prc.NOT_CONNECTED, 5)
            rep = run(Conn(client), a)
        if a.json:
            print(json.dumps(rep, indent=1, default=str))
        else:
            print(f"native retention ({rep['mode']}): {len(rep['remove'])} planned, {len(rep['removed'])} removed, "
                  f"{len(rep['keep'])} kept; plan {rep['plan_id']}")
            for r in rep["remove"]:
                print(f"  remove {r['name']!r}: {r['reason']}")
            for k in rep["keep"]:
                print(f"  keep   {k['name']!r}: {k['reason']}")
            for b in rep["blockers"]:
                print(f"  blocker: {b}")
            if rep["backup"]:
                print(f"  backup: {rep['backup']}")
            if rep["paused"]:
                print(f"  paused: {rep['paused']['reason']}: {rep['paused']['detail']}")
            if rep["error"]:
                print(f"native_retention: {rep['error']}", file=sys.stderr)
        return rep["exit"]
    except (BuildError, prc.ClientError) as e:
        print(f"native_retention: {e}", file=sys.stderr)
        return e.code
    except (C.Refused, SP.Refused, OSError, ValueError) as e:
        print(f"native_retention: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
