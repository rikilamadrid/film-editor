#!/usr/bin/env python3
"""SPLICE 87 Studio Experience: one router from "I want to make a film" to the existing studio scripts.

Standard library only. It orchestrates nothing itself: status, phases, leases, storage and lifecycle come from
session.py, lifecycle.py, storage.py, storage_plan.py, production_roots.py, app_lifecycle.py, install_currency.py,
web_render.py and creative_styles.py, which it calls read-only. See references/studio-experience.md.

  splice.py help [VERB]                          the invocation syntax for this host, and every verb
  splice.py doctor [--json] [--deep]             what this machine can do, what is missing and what that means
  splice.py start [WORDS ...] [--project ROOT] [--mode autopilot|director|expert] [--json]
                                                 create or continue the production brief: prints the NEXT question
  splice.py answer KEY VALUE [--project ROOT]    record the director's answer (then prints the next question)
  splice.py skip KEY [--project ROOT]            take the default (recorded as a default, never as their answer)
  splice.py brief show [--project ROOT] [--json]
  splice.py status [--project ROOT] [--json]     production, phase, done work, exports, open decisions, blockers,
                                                 resources and ONE next action
  splice.py resume [--project ROOT] [--json]     what is skipped because it is done, and the next step
  splice.py inspire [--project ROOT]             a reasoned style menu from the brief (creative_styles suggest)
  splice.py update                               install currency and the update command (never runs it)
  splice.py import|edit|review|export|archive    not automated here: prints the plain-language request and the
                                                 existing scripts the agent uses for it

The brief lives in <root>/editing/brief.json (schema 1, the source of truth) and is rendered to
<root>/editing/brief.md (the human view, shaped like assets/templates/brief.md). Its `protagonists` and
`experiences` keys are the brief_check.py inputs, filled only from the director's own answers.
Modes set approval points and question depth; every mode keeps the same safety, factual-integrity and QA gates.
Environment: SPLICE87_HOST=claude-code|codex|unknown overrides host detection (tests); SPLICE87_VOLUMES_DIR
replaces /Volumes when proposing storage (tests). Exit codes: 0 ok (doctor and status always), 1 usage error.
"""
import argparse
import datetime as dt
import json
import os
import platform
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
sys.path.insert(0, str(HERE))
from splice_home import data_home  # noqa: E402

SCHEMA, KIND = 1, "splice87/production-brief"
MARKER = "studio-experience.json"
MODES = ("autopilot", "director", "expert")
DEPTH = {"autopilot": {"essential"}, "director": {"essential", "standard"},
         "expert": {"essential", "standard", "expert"}}
APPROVALS = {"autopilot": ["the final film"],
             "director": ["the creative direction", "the rough cut", "the final film"],
             "expert": ["the brief", "the creative direction", "the treatment", "the music", "the paper edit",
                        "the rough cut", "the fine cut", "colour and sound", "platform versions", "the final film"]}
# Never relaxed by a mode (SKILL.md "Non-negotiable rules"; tests assert they are identical in every mode).
SAFETY_GATES = ("originals stay read-only", "storage preflight before imports and renders",
                "Premiere startup check and exclusive lease before any timeline work",
                "factual integrity: stamps, dates, places and song titles match the media under them",
                "privacy: exclusions and people kept out stay out",
                "technical QA and a verified export before delivery",
                "audio QA, with listening left to the director",
                "nothing is deleted without an approved plan")
HOSTS = ("claude-code", "codex", "unknown")

# ---------------------------------------------------------------- questions (no jargon; skip = recorded default)
Q = [
    {"key": "what", "depth": "essential", "ask": "What would you like to make, and for whom?",
     "example": "a short film of our summer trip for the family", "default": "a short personal film from this material",
     "why": "It sets the length, the tone and who the film is for."},
    {"key": "mode", "depth": "essential", "ask": "How involved would you like to be? autopilot (I decide and show "
     "you the finished film), director (you approve the look, a first cut and the final) or expert (you decide "
     "every step).", "default": "director",
     "why": "It decides when I stop to ask you. Safety and fact checks run the same in every mode."},
    {"key": "sources", "depth": "essential", "ask": "Where are the photos and videos?",
     "example": "the Portugal folder and the 'Summer' album in Photos", "default": "the material found in this folder",
     "why": "I only use what you point me to, and I never change the originals."},
    {"key": "story", "depth": "standard", "ask": "In a sentence or two: what happened, and how should people feel "
     "at the end?", "default": "I find the story in the material and propose it to you",
     "why": "A film with a point of view is remembered; a sequence of clips is not."},
    {"key": "people", "depth": "standard", "ask": "Who matters most in it, and how are they related to you?",
     "example": "Ana, my sister; Leo, our son", "default": "no one named yet; I propose people from the material "
     "and you confirm them", "why": "So the right people carry the film, named correctly."},
    {"key": "events", "depth": "standard", "ask": "Which moments must be in it?",
     "example": "the boat trip, Leo's first swim", "default": "I choose the strongest moments and show you",
     "why": "The moments you care about are never cut for time."},
    {"key": "exclusions", "depth": "essential", "ask": "Is there anything or anyone that must stay out?",
     "example": "no faces of the neighbours' children; nothing from the hospital", "default": "nothing excluded",
     "why": "Privacy: what you exclude never appears, in any version."},
    {"key": "direction", "depth": "standard", "ask": "How should it look and sound? Describe it, name a film or "
     "video you love, or say 'propose it'.", "default": "propose it",
     "why": "Every film gets its own look; 'propose it' gives you a short menu with reasons."},
    {"key": "platforms", "depth": "standard", "ask": "Where will people watch it?",
     "example": "YouTube and an Instagram version", "default": "YouTube (landscape) and an Instagram vertical version",
     "why": "Each screen gets its own version, framed and paced for it."},
    {"key": "length", "depth": "expert", "ask": "Roughly how long should it be?",
     "default": "decided by the material, usually 3 to 8 minutes", "why": "Length shapes the pace of every scene."},
    {"key": "music", "depth": "expert", "ask": "Any music you want or want to avoid, and will the film earn money?",
     "default": "music chosen to fit, cleared for personal YouTube use",
     "why": "Music rights differ between personal, monetised and Instagram use."},
]
QK = {q["key"]: q for q in Q}
PROPOSE = {"propose it", "propose", "you choose", "surprise me", "propose one"}
YES = {"yes", "y", "ok", "use them", "use these", "those", "that"}

VIDEO = {".mov", ".mp4", ".m4v", ".mts", ".avi", ".mxf", ".3gp", ".mkv"}
PHOTO = {".jpg", ".jpeg", ".heic", ".png", ".dng", ".tif", ".tiff", ".cr2", ".cr3", ".nef", ".arw", ".raf"}
ARCHIVE = {".zip", ".tgz", ".tar"}
SKIP_DIRS = {".film-editor", "editing", "exports", "graphics", "node_modules", "__pycache__"}


def now():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def write_atomic(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp{os.getpid()}")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


# ---------------------------------------------------------------- host and first run

def detect_host(environ=None, ancestor=None):
    """(host, basis). Reuses session.py's harness detection: process ancestry first, then the same environment rule."""
    environ = os.environ if environ is None else environ
    if environ.get("SPLICE87_HOST") in HOSTS:
        return environ["SPLICE87_HOST"], "SPLICE87_HOST"
    if ancestor is None:
        try:
            import session
            ancestor = session.harness_ancestor(os.getppid()) or False
        except Exception:                                    # noqa: BLE001 - detection must never break help
            ancestor = False
    if ancestor:
        return ancestor[2], "process ancestry"
    if environ.get("CLAUDECODE"):
        return "claude-code", "environment"
    if any(k.startswith("CODEX_") for k in environ):
        return "codex", "environment"
    return "unknown", "neither Claude Code nor Codex was found"


def alias_installed(host):
    """Is the thin `splice` alias skill linked where this host looks for skills?"""
    if host == "claude-code":
        base = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").expanduser()
    elif host == "codex":
        base = Path.home() / ".agents"
    else:
        return False
    return (base / "skills" / "splice" / "SKILL.md").is_file()


def syntax(host, alias=None):
    """The explicit command forms this host really has (never a slash command where there is none)."""
    alias = alias_installed(host) if alias is None else alias
    if host == "claude-code":
        forms = (["/splice <verb>"] if alias else []) + ["/splice87 <verb>"]
    elif host == "codex":
        forms = (["$splice <verb>"] if alias else []) + ["$splice87 <verb>"]
    else:
        forms = []
    return forms


def marker_path():
    return data_home() / MARKER


def first_run():
    return not marker_path().is_file()


def mark_seen(what):
    p = marker_path()
    doc = json.loads(p.read_text()) if p.is_file() else {"first_seen": now()}
    doc.setdefault("done", {})[what] = now()
    write_atomic(p, json.dumps(doc, indent=1) + "\n")


def welcome():
    if first_run():
        print("Welcome to SPLICE 87. This looks like the first time here: `splice.py doctor` checks what this "
              "machine can do, and `splice.py start` begins a film.\n")


# ---------------------------------------------------------------- verbs

def py(script, *args):
    return " ".join(["python3", f"scripts/{script}", *args])


VERBS = {
    "start": ("start a new film, or continue its brief", "Start a new film", None),
    "resume": ("continue where the production stopped", "Resume", None),
    "status": ("where are we, and what comes next", "Where are we?", None),
    "doctor": ("check this machine: apps, tools, storage", "Check my setup", None),
    "inspire": ("a short menu of looks for this film, with reasons", "Propose a look for this film", None),
    "update": ("is this install current, and how to update it", "Is SPLICE 87 up to date?", None),
    "help": ("these commands", "What can you do?", None),
    "import": ("bring photos and videos in", "Bring in my photos and videos from <folder or Photos album>",
               [py("photos_import.py", "inspect") + " (Apple Photos), then import and verify",
                py("photo_ingest.py") + " (photo folders and ZIPs, with duplicates removed)",
                py("takeout_import.py", "inspect") + " (Google Takeout)",
                py("media_catalog.py") + " (a large library that grows over time)",
                "references/footage-analysis.md and references/media-sources.md"]),
    "edit": ("build or change the cut in Premiere", "Make the first cut / tighten the opening",
             [py("session.py", "startup", "--project ROOT", '--expect-project "<Film>.prproj"') + " (always first)",
              py("native_build.py") + " (resumable plan builds)",
              "SKILL.md stages 6 to 10 and references/workflow.md"]),
    "review": ("review the latest export", "Review the latest version",
               [py("verify_export.py") + " (technical checks)", py("story_review.py") + " (plan and story QA)",
                "references/creative-review.md (the independent creative review)"]),
    "export": ("platform versions and the delivery package", "Export it for YouTube and Instagram",
               [py("delivery.py", "check", "--project ROOT") + " (the delivery package)",
                py("verify_export.py") + " (every export measured)",
                "references/delivery-qa.md and references/publication.md"]),
    "archive": ("approve, archive and free space", "This is the final cut; archive it",
                [py("lifecycle.py", "show", "--project ROOT"), py("cleanup.py", "archive-products"),
                 py("vault.py") + " (the Film Vault)", "references/lifecycle.md and references/cleanup.md"]),
}


def cmd_help(a):
    host, basis = detect_host()
    forms = syntax(host)
    welcome()
    print(f"host: {host} ({basis})")
    if host == "unknown":
        print("unknown host: use plain language (\"start a new film\", \"where are we?\", \"resume\").")
    else:
        print("commands: " + "  or  ".join(forms) + "   - and plain language always works")
        if not alias_installed(host):
            print("  (the short `splice` form needs the alias skill: ./install.sh links it)")
    verbs = [a.verb] if getattr(a, "verb", None) in VERBS else list(VERBS)
    print()
    for v in verbs:
        summary, plain, route = VERBS[v]
        say = f"{forms[0].replace('<verb>', v)}" if forms else f"\"{plain}\""
        print(f"  {v:<8} {summary}\n           say: {say}" + (f"  or \"{plain}\"" if forms else "")
              + ("" if route is None else "  (guided by the agent; not automated by splice.py)"))
    return 0


def cmd_fallback(a):
    summary, plain, route = VERBS[a.verb]
    print(f"`{a.verb}` ({summary}) is not automated by splice.py yet. Ask in plain language: \"{plain}\".")
    print("The agent does it with the existing tools (run from the skill folder):")
    for r in route:
        print(f"  - {r}")
    print("Then `splice.py status` shows the result and the next step.")
    return 0


# ---------------------------------------------------------------- doctor

MEANING = {
    "premiere": "without Premiere I can plan, analyse your material and render graphics, but not cut a timeline",
    "after-effects": "without After Effects there are no editable AE compositions; graphics come from the built-in "
                     "motion kit instead",
    "photoshop": "without Photoshop there are no layered PSD collages; cut-outs use the built-in Apple Vision route",
    "media-encoder": "without Media Encoder, exports run from Premiere itself, one at a time",
    "ffmpeg": "without ffmpeg I cannot analyse footage, measure sound or verify exports",
    "ffprobe": "without ffprobe I cannot read your media's technical details",
    "swiftc": "without Swift the built-in motion graphics, on-screen text reading and Apple Vision analysis are off",
    "python": "SPLICE 87's scripts need Python 3.11 or newer",
    "web_render": "the optional web graphics backend is off; every other feature works without it",
    "storage": "no production storage is configured yet; productions stay in the folder you open me in",
}


def tool_versions():
    out = {"python": {"ok": sys.version_info >= (3, 11), "version": platform.python_version()}}
    for t in ("ffmpeg", "ffprobe", "swiftc", "node"):
        out[t] = {"ok": bool(shutil.which(t)), "path": shutil.which(t)}
    return out


def lease_of(app, env):
    """free | mine | held | stale for an Adobe application lease (read-only; session.lease_state)."""
    import session
    path = data_home() / ("premiere-lease.json" if app == "premiere" else f"leases/{app}.json")
    state, lease = session.lease_state(path, env)
    holder = (lease or {}).get("holder") or {}
    return state, (f"{holder.get('harness')} pid {holder.get('pid')}" if state == "held" else None)


def adobe_report():
    import app_lifecycle as al
    host_pid = None
    try:
        import session
        anc = session.harness_ancestor(os.getppid())
        host_pid = anc[0] if anc else None
    except Exception:                                        # noqa: BLE001
        pass
    found, out = al.discover(), {}
    for app in al.APPS:
        rec = found.get(app)
        row = {"installed": bool(rec), "version": (rec or {}).get("version"), "running": False}
        if rec:
            try:
                row["running"] = bool(al.running(rec))
            except Exception:                                # noqa: BLE001 - no pgrep: unknown, not an error
                row["running"] = None
        try:
            row["lease"], row["held_by"] = lease_of(app, {"pid": host_pid})
        except Exception as e:                               # noqa: BLE001
            row["lease"], row["held_by"] = f"unreadable ({e.__class__.__name__})", None
        out[app] = row
    return out


def volume_candidates():
    """Mounted external volumes with free space (names come from the machine, never from this file)."""
    import production_roots as pr
    probe, base = pr.Probe(), Path(os.environ.get("SPLICE87_VOLUMES_DIR") or "/Volumes")
    out = []
    for name in sorted(os.listdir(base)) if base.is_dir() else []:
        p = base / name
        if not p.is_dir() or p.is_symlink() or name.startswith("."):
            continue
        try:
            if probe.is_internal(p) or not probe.writable(p):
                continue
            out.append({"path": str(p), "free_gib": round(probe.free_gib(p), 1)})
        except OSError:
            continue
    return sorted(out, key=lambda v: -v["free_gib"])


def storage_report():
    import production_roots as pr
    import storage as S
    import storage_plan as SP
    internal = S.disk(Path.home())
    tier = S.tier_of(internal["free_gb"], S.tiers(policy=S.load_policy()))
    try:
        roots = [{"name": r["name"], "path": r["path"], "available": r["available"], "free_gib": r["free_gib"],
                  "problems": r["problems"]} for r in pr.check_all()]
    except Exception as e:                                   # noqa: BLE001
        roots = [{"name": "configuration", "available": False, "problems": [str(e)]}]
    render = SP.estimate("prores422hq", seconds=600)
    need_gib = round(SP.required_free(render) / SP.GiB, 1)
    proposal = None
    if not roots:
        vols = [v for v in volume_candidates() if v["free_gib"] >= need_gib]
        if vols:
            proposal = {"production_root": str(Path(vols[0]["path"]) / "Productions"), "kind": "external",
                        "why": f"the external drive with the most free space ({vols[0]['free_gib']:.0f} GiB)"}
        else:
            proposal = {"production_root": str(Path.home() / "Movies" / "Productions"), "kind": "internal",
                        "why": "no external drive with enough free space is connected; the internal disk works for "
                               "small films"}
        proposal["how"] = ("record it in the data home's storage-roots.json (example: "
                           "assets/templates/storage-roots.example.json) once you agree")
    return {"internal": {"free_gb": round(internal["free_gb"], 1), "total_gb": round(internal["total_gb"]),
                         "tier": tier, "advice": S.ACTIONS[tier]},
            "roots": roots, "configured_volumes": SP.volumes(),
            "render_need_gib": need_gib, "render_need_basis": "a 10-minute 1080p ProRes 422 HQ render (storage_plan)",
            "proposal": proposal}


def install_report():
    try:
        import install_currency as ic
        r = ic.check()
        return {"version": r["version"], "verdict": r["verdict"], "update_command": r["update_command"],
                "lines": ic.summary_lines(r)}
    except Exception as e:                                   # noqa: BLE001 - never breaks doctor
        return {"version": None, "verdict": "unknown", "update_command": None, "lines": [f"unavailable ({e})"]}


def doctor(deep=False):
    host, basis = detect_host()
    tools, adobe = tool_versions(), adobe_report()
    try:
        import web_render
        web = web_render.check_env(launch=deep)
        web["probed_browser"] = deep
    except Exception as e:                                   # noqa: BLE001
        web = {"ok": False, "problems": [str(e)]}
    store = storage_report()
    missing = [{"what": t, "meaning": MEANING[t]} for t in ("python", "ffmpeg", "ffprobe", "swiftc")
               if not tools[t]["ok"]]
    missing += [{"what": app, "meaning": MEANING[app]} for app, row in adobe.items() if not row["installed"]]
    if not web.get("ok"):
        missing.append({"what": "web_render", "meaning": MEANING["web_render"]})
    if not store["roots"]:
        missing.append({"what": "storage", "meaning": MEANING["storage"]})
    blockers = [f"{app} is held by another session ({row['held_by']}): work read-only on it until it is released"
                for app, row in adobe.items() if row["lease"] == "held"]
    return {"first_run": first_run(), "host": {"name": host, "basis": basis, "commands": syntax(host)},
            "skill": install_report(), "tools": tools, "adobe": adobe, "backends": {"web_render": web},
            "storage": store, "missing": missing, "blockers": blockers}


def cmd_doctor(a):
    rep = doctor(a.deep)
    if a.json:
        print(json.dumps(rep, indent=1, default=str))
    else:
        welcome()
        sk = rep["skill"]
        print(f"SPLICE 87 {sk['version'] or '?'} - install: {sk['lines'][0]}")
        print(f"host: {rep['host']['name']} ({rep['host']['basis']})")
        t = rep["tools"]
        print("tools: " + ", ".join(f"{k} {'ok' if v['ok'] else 'missing'}" for k, v in t.items())
              + f" (Python {t['python']['version']})")
        for app, row in rep["adobe"].items():
            state = (f"{row['version']}, {'running' if row['running'] else 'not running'}" if row["installed"]
                     else "not installed")
            lease = f"; held by another session ({row['held_by']})" if row["lease"] == "held" else ""
            print(f"{app}: {state}{lease}")
        web = rep["backends"]["web_render"]
        print("web graphics backend: " + ("ready" if web.get("ok") else "off (" + "; ".join(web.get("problems") or []) + ")"))
        st = rep["storage"]
        print(f"storage: internal disk {st['internal']['free_gb']:.0f} GB free ({st['internal']['tier']}: "
              f"{st['internal']['advice']}); a long render needs about {st['render_need_gib']:.0f} GiB free")
        for r in st["roots"]:
            print(f"  root {r['name']}: " + (f"available, {r['free_gib']} GiB free" if r["available"]
                                              else "unavailable: " + "; ".join(r["problems"])))
        if st["proposal"]:
            p = st["proposal"]
            print(f"  proposal: keep productions in {p['production_root']} ({p['why']}); {p['how']}")
        for m in rep["missing"]:
            print(f"- {m['meaning']}")
        for b in rep["blockers"]:
            print(f"BLOCKED: {b}")
        if not rep["missing"] and not rep["blockers"]:
            print("Everything SPLICE 87 can use is here.")
    mark_seen("doctor")
    return 0


# ---------------------------------------------------------------- the brief

def brief_path(root):
    return Path(root) / "editing" / "brief.json"


def new_brief(root, mode=None):
    return {"schema": SCHEMA, "kind": KIND, "production": Path(root).resolve().name, "created_at": now(),
            "updated_at": now(), "mode": mode or "director", "answers": {}, "discovered": {}}


def load_brief(root):
    p = brief_path(root)
    if not p.is_file():
        return None
    doc = json.loads(p.read_text(encoding="utf-8"))
    if doc.get("kind") != KIND or not isinstance(doc.get("schema"), int):
        raise SystemExit(f"{p} is not a SPLICE 87 brief (kind {doc.get('kind')!r}); not changed")
    if doc["schema"] > SCHEMA:
        raise SystemExit(f"{p} uses brief schema {doc['schema']}, newer than this skill ({SCHEMA}): update SPLICE 87")
    return doc


def discover_sources(root, max_files=50000):
    """Folders under the project holding photos, videos or archives, plus Apple Photos libraries (named, not opened)."""
    root, groups, seen = Path(root).resolve(), {}, 0
    for dirpath, dirs, files in os.walk(root):
        rel = Path(dirpath).relative_to(root)
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in SKIP_DIRS
                         and not d.endswith(".photoslibrary") and len(rel.parts) < 3)
        for f in files:
            seen += 1
            ext = Path(f).suffix.lower()
            kind = "videos" if ext in VIDEO else "photos" if ext in PHOTO else "archives" if ext in ARCHIVE else None
            if kind:
                g = groups.setdefault(rel.as_posix(), {"path": rel.as_posix(), "videos": 0, "photos": 0, "archives": 0})
                g[kind] += 1
        if seen > max_files:
            break
    pics = Path.home() / "Pictures"
    libraries = sorted(p.name for p in pics.glob("*.photoslibrary")) if pics.is_dir() else []
    return {"folders": sorted(groups.values(), key=lambda g: g["path"]), "photos_libraries": libraries}


def describe_found(found, libraries=True):
    parts = []
    for g in found.get("folders", []):
        what = ", ".join(f"{g[k]} {k}" for k in ("videos", "photos", "archives") if g[k])
        parts.append(f"{'this folder' if g['path'] == '.' else g['path'] + '/'} ({what})")
    parts += [f"Apple Photos library '{n}' (not opened)" for n in found.get("photos_libraries", []) if libraries]
    return "; ".join(parts)


def film_type(text):
    t = (text or "").lower()
    for kind, words in (("travel", ("trip", "travel", "journey", "holiday", "vacation", "road")),
                        ("music", ("concert", "band", "music video", "gig", "festival")),
                        ("reel", ("reel", "instagram", "tiktok", "short vertical")),
                        ("family", ("family", "birthday", "wedding", "kids", "son", "daughter", "baby")),
                        ("documentary", ("documentary", "interview", "history", "portrait of"))):
        if any(w in t for w in words):
            return kind
    return "other"


def has_media(doc):
    has = set()
    for g in doc.get("discovered", {}).get("folders", []):
        has |= {"footage"} if g["videos"] else set()
        has |= {"photos"} if g["photos"] else set()
        has |= {"archive"} if g["archives"] else set()
    return sorted(has)


def propose_styles(doc, limit=3):
    import creative_styles as cs
    what = answer_value(doc, "what")
    return cs.suggest(cs.load_all(), film_type=film_type(what), has=has_media(doc), limit=limit)


def answer_value(doc, key):
    a = doc["answers"].get(key)
    return a["value"] if a and a["source"] != "default" else None


def asked(doc):
    """The questions this mode asks, in order."""
    depth = DEPTH[doc.get("mode") or "director"]
    out = [q for q in Q if q["depth"] in depth]
    if doc.get("mode") == "autopilot" and doc.get("discovered", {}).get("folders"):
        out = [q for q in out if q["key"] != "sources"]          # found material is used; the dashboard shows it
    return out


def next_question(doc):
    return next((q for q in asked(doc) if q["key"] not in doc["answers"]), None)


def effective(doc, key):
    """(value, source): the director's answer, a recorded default or discovery, or the default of an unasked question."""
    a = doc["answers"].get(key)
    if a:
        return a["value"], a["source"]
    if key == "sources" and doc.get("discovered", {}).get("folders"):
        return describe_found(doc["discovered"], libraries=False), "discovered"
    return QK[key]["default"], "default"


def gates(mode):
    return {"mode": mode, "approvals": list(APPROVALS[mode]), "question_depth": sorted(DEPTH[mode]),
            "safety": list(SAFETY_GATES)}


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:40] or "item"


def split_list(v):
    return [x.strip() for x in re.split(r"[;\n]|,(?![^()]*\))", v or "") if x.strip()]


def derive(doc):
    """brief_check.py inputs, from the director's own answers only (never from defaults)."""
    raw = answer_value(doc, "people") or ""
    people = [p.strip() for p in re.split(r"[;\n]" if re.search(r"[;\n]", raw) else ",", raw) if p.strip()]
    events, excl = split_list(answer_value(doc, "events")), split_list(answer_value(doc, "exclusions"))
    doc["protagonists"] = [{"name": re.split(r"\s*[,(:]\s*|\s+-\s+", p)[0], "required": True, "confirmed_by": "",
                            "reference": ""} for p in people if p]
    doc["experiences"] = {"include": [{"id": slug(e), "label": e} for e in events],
                          "exclude": [slug(e) for e in excl if e.lower() not in ("nothing", "none", "no")]}
    doc["gates"] = gates(doc["mode"])
    doc["film_type"] = {"value": film_type(answer_value(doc, "what") or ""), "source": "inferred from 'what'"}
    doc["complete"] = next_question(doc) is None


def render_md(doc):
    def v(key):
        val, src = effective(doc, key)
        return f"{val}" + {"user": "", "discovered": " (found)", "default": " (default)",
                           "proposed": " (proposal)"}.get(src, f" ({src})")
    def items(key):
        val, src = effective(doc, key)
        return [f"- {x}" for x in split_list(val)] if src == "user" else [f"- {v(key)}"]
    d = doc.get("answers", {}).get("direction") or {}
    looks = "".join(f"\n  - {p['name']} (`{p['id']}`): {', '.join(p['why']) or 'a fit'}" for p in d.get("proposals", []))
    g = doc["gates"]
    lines = [f"# Creative brief: {doc['production']}", "",
             "<!-- Generated from editing/brief.json (the source of truth) by scripts/splice.py; edit with "
             "`splice.py answer KEY VALUE`. (default) and (found) mark what the director has not said. -->", "",
             f"- **Working title:** {doc['production']}", f"- **One-sentence story:** {v('story')}",
             f"- **What we are making:** {v('what')}", f"- **Audience:** {v('platforms')}",
             f"- **People:** {v('people')}", "", "## Must-have moments", "", *items("events"), "",
             "## Avoid", "", *items("exclusions"), "", "## Music direction", "", f"- **Character:** {v('music')}",
             "", "## Look and sound", "", f"- **Direction:** {v('direction')}{looks}", "", "## Sources", "",
             f"- {v('sources')}", "", "## Deliverables", "",
             "| Deliverable | Frame | fps | Colour | Target length | Platform notes |", "|---|---|---|---|---|---|",
             f"| main film |  |  |  | {effective(doc, 'length')[0]} | {effective(doc, 'platforms')[0]} |", "",
             "## Constraints", "", f"- **Involvement:** {doc['mode']}: approves {', '.join(g['approvals'])}",
             "- **Always on, in every mode:** " + "; ".join(g["safety"]), "",
             f"**Approved:** {'yes' if doc.get('approved') else 'no'}", ""]
    return "\n".join(lines)


def save_brief(root, doc):
    doc["updated_at"] = now()
    derive(doc)
    write_atomic(brief_path(root), json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
    write_atomic(Path(root) / "editing" / "brief.md", render_md(doc))


def print_question(doc, as_json=False):
    q = next_question(doc)
    total = asked(doc)
    if as_json:
        print(json.dumps({"complete": q is None, "mode": doc["mode"],
                          "progress": f"{len(total) - sum(1 for x in total if x['key'] not in doc['answers'])}/{len(total)}",
                          "next": q, "found": doc.get("discovered")}, indent=1))
        return
    if not q:
        print(f"The brief for {doc['production']} is complete ({doc['mode']} mode). It is in editing/brief.json "
              "(human view: editing/brief.md).")
        print("Next: `splice.py resume` shows the next step.")
        return
    n = [x["key"] for x in total].index(q["key"]) + 1
    print(f"Question {n} of {len(total)} - {q['ask']}")
    if q["key"] == "sources":
        found = describe_found(doc.get("discovered", {}))
        print(f"  I found: {found}. Answer 'yes' to use these, or name other folders or albums." if found
              else "  I found no photos or videos in this folder.")
    if q.get("example"):
        print(f"  For example: {q['example']}")
    print(f"  Why it matters: {q['why']}")
    print(f"  Record: splice.py answer {q['key']} \"...\"   Skip: splice.py skip {q['key']} "
          f"(default: {q['default']}; recorded as a default, not as the director's words)")


def root_of(a):
    return Path(a.project or os.getcwd()).resolve()


def cmd_start(a):
    root = root_of(a)
    if "footage" in root.name.lower():
        raise SystemExit(f"{root} looks like a footage folder; start in the production folder that holds it")
    doc = load_brief(root)
    if doc is None:
        welcome()
        doc = new_brief(root, a.mode)
        doc["discovered"] = discover_sources(root)
    if a.mode:
        doc["mode"] = a.mode
        doc["answers"]["mode"] = {"value": a.mode, "source": "user", "at": now()}
    if a.words and "what" not in doc["answers"]:
        doc["answers"]["what"] = {"value": " ".join(a.words), "source": "user", "at": now()}
    save_brief(root, doc)
    mark_seen("start")
    print_question(doc, a.json)
    return 0


def cmd_answer(a, skip=False):
    root = root_of(a)
    doc = load_brief(root)
    if doc is None:
        raise SystemExit(f"no brief in {root}/editing: run `splice.py start --project {root}` first")
    if a.key not in QK:
        raise SystemExit(f"unknown question {a.key!r}; questions: {', '.join(QK)}")
    if skip:
        rec = {"value": QK[a.key]["default"], "source": "default", "at": now()}
        if a.key == "sources" and doc.get("discovered", {}).get("folders"):
            rec["value"] = describe_found(doc["discovered"], libraries=False)
    else:
        value = " ".join(a.value).strip()
        if not value:
            raise SystemExit("give the answer in the director's words, or use `skip`")
        rec = {"value": value, "source": "user", "at": now()}
        if a.key == "mode":
            if value.lower() not in MODES:
                raise SystemExit(f"mode is one of {', '.join(MODES)}")
            rec["value"] = value.lower()
        if a.key == "sources" and value.lower() in YES and doc.get("discovered", {}).get("folders"):
            rec["value"] = describe_found(doc["discovered"], libraries=False)
            rec["confirmed"] = [g["path"] for g in doc["discovered"]["folders"]]
    if a.key == "direction" and rec["value"].lower() in PROPOSE:
        rec["proposals"] = propose_styles(doc)
    if a.key == "mode":
        doc["mode"] = rec["value"]
    doc["answers"][a.key] = rec
    save_brief(root, doc)
    print(f"recorded {a.key}: {rec['value']}" + (" (default)" if skip else ""))
    for p in rec.get("proposals", []):
        print(f"  proposal {p['id']}: {p['name']} - {', '.join(p['why']) or 'a general fit'}")
    print_question(doc)
    return 0


def cmd_brief(a):
    root = root_of(a)
    doc = load_brief(root)
    if doc is None:
        print(f"no brief in {root}/editing yet: `splice.py start` begins one")
        return 0
    if a.json:
        print(json.dumps(doc, indent=1, ensure_ascii=False))
    else:
        print(render_md(doc))
    return 0


def cmd_inspire(a):
    root = root_of(a)
    doc = load_brief(root) or new_brief(root)
    if not doc.get("discovered"):
        doc["discovered"] = discover_sources(root)
    picks = propose_styles(doc, limit=5)
    print(f"Looks that could suit this {film_type(answer_value(doc, 'what') or '')} film (a menu, not a verdict):")
    for p in picks:
        print(f"  {p['id']}: {p['name']} - {', '.join(p['why']) or 'a general fit'}; avoid when: {p['avoid']}")
    print("Preview one cheaply: " + py("creative_styles.py", "frames", "--style ID", "--out editing/style-frames"))
    return 0


def cmd_update(a):
    r = install_report()
    for line in r["lines"]:
        print(line)
    if r["verdict"] == "outdated":
        print(f"To update, between productions (never mid-session): {r['update_command']}")
    else:
        print("No update needed now." if r["verdict"] in ("current", "ahead") else "Release information is unavailable.")
    return 0


# ---------------------------------------------------------------- status and resume

# Phase -> (label, evidence files in the project, what to do next). Evidence = the stage outputs of SKILL.md.
PHASES = [
    ("brief", "Brief", ["editing/brief.json"], "finish the brief: splice.py start"),
    ("discovery", "Discovery and analysis", [".film-editor/analysis/catalogue.md", "editing/footage-catalogue.md"],
     "catalogue the material (stages 2-3): " + py("analyze_footage.py", "FOOTAGE_DIR", ".film-editor/analysis")),
    ("direction", "Creative direction", ["editing/creative-direction.md", "editing/treatments.md"],
     "propose the creative direction: " + py("creative_direction.py", "init", "--project ROOT", "--film-type TYPE")),
    ("planning", "Story plan (paper edit)", ["editing/paper-edit.md"],
     "write the paper edit (stage 6, references/workflow.md) after creative_direction.py check says READY"),
    ("cut", "Cut in Premiere", ["editing/review-notes.md"],
     "build the rough cut: " + py("session.py", "startup", "--project ROOT", '--expect-project "<Film>.prproj"')),
    ("delivery", "Delivery", ["exports/delivery.json", "editing/handover.md"],
     "finish QA and the delivery package: " + py("delivery.py", "check", "--project ROOT")),
]


def is_production(root):
    return any((root / p).exists() for p in ("editing", ".film-editor", "CLAUDE.md")) or any(root.glob("*.prproj"))


def phase_state(root, doc):
    """[(key, label, done_by or None, next)] from evidence files and the session task ledger (done tasks by phase id)."""
    tasks = {}
    try:
        import session
        tasks = (session.load(session.tasks_path(root), {}) or {}).get("tasks", {})
    except Exception:                                        # noqa: BLE001
        pass
    out = []
    for key, label, files, nxt in PHASES:
        done = None
        if key == "brief":
            done = "editing/brief.json complete" if doc and doc.get("complete") else None
        else:
            done = next((f for f in files if (root / f).is_file() and (root / f).stat().st_size), None)
        t = tasks.get(key)
        if not done and t and t.get("status") == "done":
            done = f"task ledger: {key} done"
        out.append((key, label, done, nxt.replace("ROOT", str(root))))
    return out


def current_stage(root):
    p = root / "editing" / "state.md"
    if p.is_file():
        m = re.search(r"\*\*Current stage:\*\*\s*(.+)", p.read_text(errors="replace"))
        if m and "<name>" not in m.group(1):
            return m.group(1).strip()
    return None


def exports_of(root, n=3):
    ex = root / "exports"
    files = [p for p in ex.glob("*") if p.suffix.lower() in VIDEO] if ex.is_dir() else []
    return [p.name for p in sorted(files, key=lambda p: p.stat().st_mtime, reverse=True)[:n]]


def blockers_of(root):
    out = []
    try:
        import session
        anc = session.harness_ancestor(os.getppid())
        env = {"pid": anc[0] if anc else None}
        for name, path in (("Premiere", data_home() / "premiere-lease.json"),
                           ("this production", session.lease_path(root))):
            state, lease = session.lease_state(path, env)
            if state == "held":
                h = (lease or {}).get("holder") or {}
                out.append(f"{name} is held by another session ({h.get('harness')} pid {h.get('pid')}): "
                           "work read-only until it is released")
    except Exception as e:                                   # noqa: BLE001
        out.append(f"leases could not be read ({e.__class__.__name__}); check `session.py status`")
    return out


def resources_of(root):
    try:
        import storage as S
        d = S.disk(root)
        tier = S.tier_of(d["free_gb"], S.tiers(policy=S.load_policy()))
        return {"free_gb": round(d["free_gb"], 1), "tier": tier, "advice": S.ACTIONS[tier],
                "blocks": tier in ("restricted", "critical")}
    except Exception as e:                                   # noqa: BLE001
        return {"tier": "unknown", "advice": str(e), "blocks": False}


def lifecycle_of(root):
    try:
        import lifecycle as L
        doc = L.load(root)
        return doc["state"] + (" (not recorded yet)" if doc.get("unrecorded") else "")
    except Exception as e:                                   # noqa: BLE001
        return f"unreadable ({e})"


def dashboard(root):
    root = Path(root).resolve()
    if not is_production(root):
        return {"production": None, "root": str(root),
                "next": f"start a film here: splice.py start --project {root}  (or say \"start a new film\")"}
    doc = load_brief(root)
    phases = phase_state(root, doc)
    last_done = max((i for i, p in enumerate(phases) if p[2]), default=-1)
    pending = next((p for p in phases[last_done + 1:] if not p[2]), None)
    decisions = []
    if doc:
        q = next_question(doc)
        if q:
            decisions.append(f"brief question: {q['ask']}")
        decisions += [f"{k}: default in use ({a['value']}), confirm or change" for k, a in doc["answers"].items()
                      if a["source"] == "default" and doc["mode"] != "autopilot"]
        d = doc["answers"].get("direction") or {}
        if d.get("proposals"):
            decisions.append("choose a look: " + ", ".join(p["id"] for p in d["proposals"]))
    res, blockers = resources_of(root), blockers_of(root)
    if res["blocks"]:
        blockers.append(f"storage is {res['tier']}: {res['advice']}")
    if blockers:
        nxt = blockers[0]
    elif doc is None:
        nxt = f"begin the brief: splice.py start --project {root}"
    elif next_question(doc):
        nxt = f"answer the next brief question: splice.py start --project {root}"
    elif pending:
        nxt = pending[3]
    else:
        nxt = "every phase has its evidence: approve and archive (splice.py archive explains how)"
    tasks_running = []
    try:
        import session
        tasks_running = [t["id"] for t in ((session.load(session.tasks_path(root), {}) or {}).get("tasks", {})
                                           .values()) if t.get("status") == "running"]
    except Exception:                                        # noqa: BLE001
        pass
    return {"production": root.name, "root": str(root), "mode": (doc or {}).get("mode"),
            "lifecycle": lifecycle_of(root), "stage": current_stage(root),
            "phases": [{"key": k, "label": lb, "done": bool(d), "evidence": d} for k, lb, d, _ in phases],
            "skipped_gaps": [p[1] for p in phases[:last_done] if not p[2]],
            "tasks_running": tasks_running, "exports": exports_of(root), "decisions": decisions,
            "resources": res, "blockers": blockers, "next": nxt}


def cmd_status(a):
    d = dashboard(root_of(a))
    if a.json:
        print(json.dumps(d, indent=1))
        return 0
    welcome()
    if not d["production"]:
        print(f"No production in {d['root']}.\nNext: {d['next']}")
        return 0
    print(f"{d['production']} - {d['lifecycle']}" + (f", {d['mode']} mode" if d["mode"] else "")
          + (f", stage {d['stage']}" if d["stage"] else ""))
    done = [p["label"] for p in d["phases"] if p["done"]]
    print("done: " + (", ".join(done) or "nothing yet"))
    if d["tasks_running"]:
        print("in progress: " + ", ".join(d["tasks_running"]))
    print("review exports: " + (", ".join(d["exports"]) or "none yet"))
    print("open decisions: " + ("; ".join(d["decisions"]) or "none"))
    r = d["resources"]
    print(f"resources: {r.get('free_gb', '?')} GB free ({r['tier']})")
    for b in d["blockers"]:
        print(f"BLOCKED: {b}")
    print(f"Next: {d['next']}")
    return 0


def cmd_resume(a):
    d = dashboard(root_of(a))
    if a.json:
        print(json.dumps({"skip": [p for p in d.get("phases", []) if p["done"]], "next": d["next"],
                          "production": d["production"]}, indent=1))
        return 0
    if not d["production"]:
        print(f"Nothing to resume in {d['root']}.\nNext: {d['next']}")
        return 0
    print(f"Resuming {d['production']}" + (f" ({d['mode']} mode)" if d["mode"] else "") + ".")
    done = [p for p in d["phases"] if p["done"]]
    if done:
        print("Already done, not repeated:")
        for p in done:
            print(f"  - {p['label']} ({p['evidence']})")
    for g in d["skipped_gaps"]:
        print(f"  - {g}: no record, but later work exists, so it is not redone")
    for b in d["blockers"]:
        print(f"BLOCKED: {b}")
    print(f"Next: {d['next']}")
    return 0


# ---------------------------------------------------------------- main

def main(argv=None):
    ap = argparse.ArgumentParser(description="SPLICE 87 commands (see references/studio-experience.md)")
    sub = ap.add_subparsers(dest="verb")
    h = sub.add_parser("help")
    h.add_argument("verb", nargs="?")
    d = sub.add_parser("doctor")
    d.add_argument("--json", action="store_true")
    d.add_argument("--deep", action="store_true", help="also start the browser for the web backend probe")
    s = sub.add_parser("start")
    s.add_argument("words", nargs="*", help="what to make, in the director's words (optional)")
    s.add_argument("--mode", choices=MODES)
    for name in ("answer", "skip"):
        p = sub.add_parser(name)
        p.add_argument("key")
        if name == "answer":
            p.add_argument("value", nargs="+")
    b = sub.add_parser("brief")
    b.add_argument("action", choices=["show"])
    for name in ("status", "resume", "inspire", "update"):
        sub.add_parser(name)
    for name, (_, _, route) in VERBS.items():
        if route is not None:
            sub.add_parser(name).add_argument("rest", nargs=argparse.REMAINDER)
    for p in sub.choices.values():
        p.add_argument("--project", help="production folder (default: the current folder)")
        if not any(x.dest == "json" for x in p._actions):
            p.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if not a.verb:
        return cmd_help(argparse.Namespace(verb=None))
    if VERBS.get(a.verb, (0, 0, None))[2] is not None:
        return cmd_fallback(a)
    return {"help": cmd_help, "doctor": cmd_doctor, "start": cmd_start, "answer": cmd_answer,
            "skip": lambda x: cmd_answer(x, skip=True), "brief": cmd_brief, "status": cmd_status,
            "resume": cmd_resume, "inspire": cmd_inspire, "update": cmd_update}[a.verb](a)


if __name__ == "__main__":
    sys.exit(main())
