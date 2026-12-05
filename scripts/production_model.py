#!/usr/bin/env python3
"""Application-independent production representation (SPLICE 87). Standard library only; never runs an app.

A production is the editor-neutral description of a film: tracks, clips (in/out, photo moves, reframing), titles
with an entrance/hold/exit lifecycle, shapes, maps, transitions, masks/mattes, audio (music, fades, ducks, SFX),
markers, variants (e.g. v9x16, composed on its own, never cropped), deliveries and provenance. Every element may
say how it is realised (`editability`, `editable_source`, `backend`).

The format is the neutral edit list the independence benchmark generators consume (times in seconds on the
timeline). `version` is optional: a document without one is read as version 1 (a legacy edit list) and
`wrap` adds it. Vocabulary is reused, not invented: marker/anchor ids are the av_timeline event ids
(`anchor_event`), `sfx` rows follow sound_plan/sfx_cues (`cue`, `anchor_t`, `relation`), titles carry the
motion_lifecycle lifecycle (`entrance`, `exit`), plan items keep edit_build's `in`/`duration`/`fit`/`audio`.

  production_model.py validate EDIT.json [--json]    exit 0 valid, 1 problems, 2 unreadable
  production_model.py describe EDIT.json [--json]    counts, operations, editability, variants
  production_model.py wrap EDIT.json                 print the document with `version` set (never writes)
"""
import argparse
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

VERSION = 1
SCHEMA = "splice87.production/1"

# One vocabulary, shared with references/production.schema.json and references/backends/*.json.
EDITABILITY = ("native", "native-parametric", "rendered-overlay", "baked")
EDITABILITY_RANK = {v: i for i, v in enumerate(EDITABILITY)}          # lower is more editable
PROVENANCE_CLASSES = ("adapted", "original", "learned-idea")           # LICENSES/THIRD-PARTY.md conventions
TRACK_KINDS = ("video", "audio")
SECTIONS = ("clips", "titles", "shapes", "maps", "transitions", "sfx")  # element lists, in a scope
MEDIA_KINDS = ("image", "video", "audio")
RELATIONS = ("sync", "lead", "lag")
TRANSITION_ALIASES = {"whip": "whip_pan", "dissolve": "crossfade", "cross_dissolve": "crossfade",
                      "slide": "slide_left", "wipe": "directional_wipe", "zoom_through": "zoom_through"}

# Operations: what a backend can realise. Transitions are `transition.<type>` for any type.
BASE_OPS = ("clip", "clip.move", "clip.layout", "reframe.follow", "title", "title.plate", "title.counter",
            "shape.polyline", "shape.ellipse", "map", "matte", "audio.music", "audio.fade", "audio.duck",
            "audio.sfx", "marker")


class ProductionError(ValueError):
    pass


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ProductionError(f"cannot read {path}: {e}")


def is_legacy(doc):
    return isinstance(doc, dict) and "version" not in doc


def wrap(doc):
    """The same production with `version` (and `schema`) set; a legacy edit list is wrapped, never altered."""
    if not isinstance(doc, dict):
        raise ProductionError("a production is a JSON object")
    out = dict(doc)
    out.setdefault("version", VERSION)
    out.setdefault("schema", SCHEMA)
    return out


# ---------------------------------------------------------------- validation
def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _keyframes(kf, where, probs):
    if not isinstance(kf, dict):
        probs.append(f"{where}: keyframes must be an object of property -> [{{t, v}}]")
        return
    for prop, pts in kf.items():
        if not isinstance(pts, list) or not pts:
            probs.append(f"{where}: keyframes.{prop} must be a non-empty list")
            continue
        last = -1.0
        for j, p in enumerate(pts):
            if not (isinstance(p, dict) and _num(p.get("t")) and _num(p.get("v"))):
                probs.append(f"{where}: keyframes.{prop}[{j}] needs numeric t and v")
                continue
            if p["t"] < last:
                probs.append(f"{where}: keyframes.{prop} times must not go backwards")
            last = p["t"]


def _lifecycle(el, where, probs, warns):
    for phase in ("entrance", "exit"):
        v = el.get(phase)
        if v is None:
            continue
        if not (isinstance(v, dict) and isinstance(v.get("type"), str) and v["type"]):
            probs.append(f"{where}: {phase} needs a type")
            continue
        if v.get("duration") is not None and not (_num(v["duration"]) and v["duration"] >= 0):
            probs.append(f"{where}: {phase}.duration must be a number >= 0")
    if el.get("hold") is not None and not (_num(el["hold"]) and el["hold"] >= 0):
        probs.append(f"{where}: hold must be a number >= 0 (seconds fully readable)")
    ent, ex, dur = el.get("entrance") or {}, el.get("exit") or {}, el.get("duration")
    if all(_num(x) for x in (ent.get("duration", 0), ex.get("duration", 0), dur)):
        if ent.get("duration", 0) + ex.get("duration", 0) > dur + 1e-6:
            probs.append(f"{where}: entrance + exit last longer than the element ({dur} s): no hold left")


def _realisation(el, where, probs):
    ed = el.get("editability")
    if ed is not None and ed not in EDITABILITY:
        probs.append(f"{where}: editability {ed!r} is not one of {', '.join(EDITABILITY)}")
    src = el.get("editable_source")
    if src is not None and not (isinstance(src, dict) and isinstance(src.get("path"), str) and src["path"]):
        probs.append(f"{where}: editable_source needs a path (and optionally engine, sha256)")
    if ed == "rendered-overlay" and not src:
        probs.append(f"{where}: a rendered-overlay needs its editable_source (the retained JSON/source)")
    if el.get("backend") is not None and not (isinstance(el["backend"], str) and el["backend"]):
        probs.append(f"{where}: backend must be a backend id")
    pv = el.get("provenance")
    if pv is not None:
        if not (isinstance(pv, dict) and pv.get("class") in PROVENANCE_CLASSES):
            probs.append(f"{where}: provenance.class must be one of {', '.join(PROVENANCE_CLASSES)}")


def _scope(sc, label, tracks, media, markers, probs, warns):
    """Validate one scope: the default edit or one variant. Returns the element ids."""
    ids, clip_ids = {}, set()
    for sec in SECTIONS:
        rows = sc.get(sec, [])
        if not isinstance(rows, list):
            probs.append(f"{label}{sec}: must be a list")
            continue
        for i, el in enumerate(rows):
            where = f"{label}{sec}[{i}] ({el.get('id') if isinstance(el, dict) else '?'})"
            if not isinstance(el, dict):
                probs.append(f"{where}: not an object")
                continue
            eid = el.get("id")
            if not isinstance(eid, str) or not eid:
                probs.append(f"{where}: id must be a non-empty string")
            elif eid in ids:
                probs.append(f"{where}: duplicate id (also in {ids[eid]})")
            else:
                ids[eid] = sec
            if sec == "clips" and isinstance(eid, str):
                clip_ids.add(eid)
            if sec != "transitions" and sec != "maps" or "start" in el:
                if not (_num(el.get("start")) and el["start"] >= 0):
                    probs.append(f"{where}: start must be a number >= 0")
            if sec != "transitions":
                if not (_num(el.get("duration")) and el["duration"] > 0):
                    probs.append(f"{where}: duration must be a number > 0")
            if sec in ("clips", "titles", "shapes", "sfx") and el.get("track") not in tracks:
                probs.append(f"{where}: track {el.get('track')!r} is not in tracks")
            if sec in ("clips", "sfx"):
                if el.get("media") not in media:
                    probs.append(f"{where}: media {el.get('media')!r} is not in media")
                if el.get("in") is not None and not (_num(el["in"]) and el["in"] >= 0):
                    probs.append(f"{where}: in must be a number >= 0")
            if sec == "clips":
                if el.get("keyframes") is not None:
                    _keyframes(el["keyframes"], where, probs)
                if el.get("subject_track") is not None and not isinstance(el["subject_track"], str):
                    probs.append(f"{where}: subject_track must be a path to a tracking file")
            if sec == "titles":
                if not isinstance(el.get("text"), str) or not el["text"]:
                    probs.append(f"{where}: text must be a non-empty string")
                if "entrance" not in el:
                    probs.append(f"{where}: a title needs an entrance (lifecycle: entrance, hold, exit)")
            if sec in ("clips", "titles", "shapes"):
                _lifecycle(el, where, probs, warns)
                a = el.get("anchor_event")
                if a is not None and markers and a not in markers:
                    warns.append(f"{where}: anchor_event {a!r} is not a marker id")
            if sec == "sfx":
                if el.get("relation") not in (None,) + RELATIONS:
                    probs.append(f"{where}: relation must be one of {', '.join(RELATIONS)}")
                if el.get("gain_db") is not None and not _num(el["gain_db"]):
                    probs.append(f"{where}: gain_db must be a number")
            if sec == "shapes" and not isinstance(el.get("kind"), str):
                probs.append(f"{where}: kind must name the shape (polyline, ellipse, ...)")
            _realisation(el, where, probs)
    for i, tr in enumerate(sc.get("transitions", []) if isinstance(sc.get("transitions", []), list) else []):
        if not isinstance(tr, dict):
            continue
        where = f"{label}transitions[{i}] ({tr.get('id')})"
        if not isinstance(tr.get("type"), str) or not tr["type"]:
            probs.append(f"{where}: type must be a non-empty string")
        for end in ("from", "to"):
            if tr.get(end) not in clip_ids:
                probs.append(f"{where}: {end} {tr.get(end)!r} is not a clip in this edit")
        if not (_num(tr.get("duration")) and tr["duration"] >= 0):
            probs.append(f"{where}: duration must be a number >= 0")
        if tr.get("overlay") is not None and tr["overlay"] not in clip_ids:
            probs.append(f"{where}: overlay {tr['overlay']!r} is not a clip in this edit")
        if tr.get("mask") is not None and tr["mask"] not in media:
            warns.append(f"{where}: mask {tr['mask']!r} is not a media id")
        if tr.get("mask_keyframes") is not None:
            _keyframes(tr["mask_keyframes"], where, probs)
    return ids


def _music(m, tracks, media, probs, label=""):
    rows = m if isinstance(m, list) else [m]
    for i, row in enumerate(rows):
        where = f"{label}music[{i}] ({row.get('id') if isinstance(row, dict) else '?'})"
        if not isinstance(row, dict):
            probs.append(f"{where}: not an object")
            continue
        if row.get("media") not in media:
            probs.append(f"{where}: media {row.get('media')!r} is not in media")
        if row.get("track") not in tracks:
            probs.append(f"{where}: track {row.get('track')!r} is not in tracks")
        for k in ("start", "duration", "fade_in", "fade_out"):
            if row.get(k) is not None and not (_num(row[k]) and row[k] >= 0):
                probs.append(f"{where}: {k} must be a number >= 0")
        if row.get("gain_db") is not None and not _num(row["gain_db"]):
            probs.append(f"{where}: gain_db must be a number")
        for j, d in enumerate(row.get("duck") or []):
            if not (isinstance(d, dict) and _num(d.get("db")) and (d.get("under") or _num(d.get("t")))):
                probs.append(f"{where}: duck[{j}] needs db and either under (a clip id) or t")
        _realisation(row, where, probs)


def check(doc):
    """-> {"errors": [...], "warnings": [...], "legacy": bool}. Reads only; the benchmark edit list passes as is."""
    probs, warns = [], []
    if not isinstance(doc, dict):
        return {"errors": ["a production is a JSON object"], "warnings": [], "legacy": False}
    legacy = is_legacy(doc)
    if legacy:
        warns.append("no version field: read as a version 1 legacy edit list (wrap adds it)")
    elif doc.get("version") != VERSION:
        probs.append(f"version must be {VERSION}")
    for k in ("width", "height"):
        if not (isinstance(doc.get(k), int) and not isinstance(doc.get(k), bool) and doc[k] > 0):
            probs.append(f"{k} must be a positive integer")
    if not (_num(doc.get("fps")) and doc["fps"] > 0):
        probs.append("fps must be a number > 0")
    if doc.get("duration") is not None and not (_num(doc["duration"]) and doc["duration"] > 0):
        probs.append("duration must be a number > 0")
    media = {}
    for i, m in enumerate(doc.get("media", [])):
        where = f"media[{i}] ({m.get('id') if isinstance(m, dict) else '?'})"
        if not (isinstance(m, dict) and isinstance(m.get("id"), str) and m["id"]):
            probs.append(f"{where}: id must be a non-empty string")
        elif m["id"] in media:
            probs.append(f"{where}: duplicate id")
        else:
            media[m["id"]] = m
            if m.get("kind") not in MEDIA_KINDS:
                probs.append(f"{where}: kind must be one of {', '.join(MEDIA_KINDS)}")
            if not isinstance(m.get("file"), str) or not m["file"]:
                probs.append(f"{where}: file must be a path relative to the sources folder")
            if m.get("provenance") is not None:
                _realisation({"provenance": m["provenance"]}, where, probs)
    tracks = {}
    for i, t in enumerate(doc.get("tracks", [])):
        if not (isinstance(t, dict) and isinstance(t.get("id"), str) and t.get("kind") in TRACK_KINDS):
            probs.append(f"tracks[{i}]: needs an id and kind {' or '.join(TRACK_KINDS)}")
        elif t["id"] in tracks:
            probs.append(f"tracks[{i}]: duplicate id {t['id']!r}")
        else:
            tracks[t["id"]] = t["kind"]
    if not tracks:
        probs.append("tracks must list at least one track")
    markers = set()
    for i, m in enumerate(doc.get("markers", [])):
        if not (isinstance(m, dict) and isinstance(m.get("id"), str) and _num(m.get("t")) and m["t"] >= 0):
            probs.append(f"markers[{i}]: needs an id and t >= 0 (an av_timeline event id and time)")
        else:
            markers.add(m["id"])
    for i, s in enumerate(doc.get("sections", [])):
        if not (isinstance(s, dict) and _num(s.get("start")) and _num(s.get("end")) and s["end"] > s["start"]):
            probs.append(f"sections[{i}]: needs start < end")
    _scope(doc, "", tracks, media, markers, probs, warns)
    if doc.get("music") is not None:
        _music(doc["music"], tracks, media, probs)
    variants = doc.get("variants", {})
    if not isinstance(variants, dict):
        probs.append("variants must be an object of id -> an edit that replaces the default one")
        variants = {}
    for vid, v in variants.items():
        if not isinstance(v, dict):
            probs.append(f"variants.{vid}: not an object")
            continue
        for k in ("width", "height"):
            if not (isinstance(v.get(k), int) and v[k] > 0):
                probs.append(f"variants.{vid}: {k} must be a positive integer")
        _scope(v, f"variants.{vid}.", tracks, media, markers, probs, warns)
    for i, d in enumerate(doc.get("deliveries", [])):
        if not (isinstance(d, dict) and isinstance(d.get("id"), str)):
            probs.append(f"deliveries[{i}]: needs an id")
        elif d.get("variant") is not None and d["variant"] not in variants:
            probs.append(f"deliveries[{i}] ({d['id']}): variant {d['variant']!r} is not in variants")
    return {"errors": probs, "warnings": warns, "legacy": legacy}


def validate(doc):
    """-> list of problems (empty when valid), like av_timeline.validate."""
    return check(doc)["errors"]


# ---------------------------------------------------------------- operations
def _transition_op(tr):
    t = str(tr.get("type") or "").replace("-", "_")
    t = TRANSITION_ALIASES.get(t, t)
    return f"transition.{t}"


def element_ops(doc, variant=None):
    """The operations a scope asks for: [{"id", "section", "op", "scope", "editability"}], in document order.

    Refinements come from the element itself: keyframes make a move, subject_track a reframing track, plate and
    counter their own operations, `duck` an audio.duck. A variant's own element list replaces the default one."""
    sc = doc if variant is None else (doc.get("variants") or {}).get(variant)
    if sc is None:
        raise ProductionError(f"no variant {variant!r}")
    scope = variant or "default"
    out = []

    def add(el, sec, op):
        out.append({"id": el.get("id"), "section": sec, "op": op, "scope": scope,
                    "editability": el.get("editability"), "backend": el.get("backend")})

    for el in sc.get("clips", []):
        add(el, "clips", "clip")
        if el.get("keyframes") and not el.get("layout"):
            add(el, "clips", "clip.move")
        if el.get("layout") or el.get("frame"):
            add(el, "clips", "clip.layout")
        if el.get("subject_track"):
            add(el, "clips", "reframe.follow")
        if el.get("blend"):
            add(el, "clips", "matte" if "matte" in str(el["blend"]) else "clip")
    for el in sc.get("titles", []):
        add(el, "titles", "title")
        if el.get("plate"):
            add(el, "titles", "title.plate")
        if el.get("counter"):
            add(el, "titles", "title.counter")
    for el in sc.get("shapes", []):
        add(el, "shapes", f"shape.{el.get('kind') or 'polyline'}")
    for el in sc.get("maps", []):
        add(el, "maps", "map")
    for el in sc.get("transitions", []):
        add(el, "transitions", _transition_op(el))
        if el.get("mask"):
            add(el, "transitions", "matte")
    for el in sc.get("sfx", []):
        add(el, "sfx", "audio.sfx")
    if variant is None:
        music = doc.get("music")
        for el in (music if isinstance(music, list) else [music] if music else []):
            add(el, "music", "audio.music")
            if el.get("fade_in") or el.get("fade_out"):
                add(el, "music", "audio.fade")
            if el.get("duck"):
                add(el, "music", "audio.duck")
        for el in doc.get("markers", []):
            add(el, "markers", "marker")
    return out


def all_ops(doc):
    """Every scope's operations: the default edit first, then each variant."""
    rows = element_ops(doc)
    for vid in (doc.get("variants") or {}):
        rows += element_ops(doc, vid)
    return rows


# ---------------------------------------------------------------- describe
def describe(doc):
    res = check(doc)
    ops = all_ops(doc) if not res["errors"] or isinstance(doc, dict) else []
    by_op, by_ed = {}, {}
    for r in ops:
        by_op[r["op"]] = by_op.get(r["op"], 0) + 1
        by_ed[r["editability"] or "unrecorded"] = by_ed.get(r["editability"] or "unrecorded", 0) + 1
    variants = {}
    for vid, v in (doc.get("variants") or {}).items():
        if isinstance(v, dict):
            variants[vid] = {"size": [v.get("width"), v.get("height")],
                             "elements": sum(len(v.get(s, [])) for s in SECTIONS)}
    return {"name": doc.get("name"), "version": doc.get("version", f"{VERSION} (legacy: no version field)"),
            "size": [doc.get("width"), doc.get("height")], "fps": doc.get("fps"), "duration": doc.get("duration"),
            "tracks": [t.get("id") for t in doc.get("tracks", []) if isinstance(t, dict)],
            "elements": {s: len(doc.get(s, [])) for s in SECTIONS}
            | {"music": len(doc["music"]) if isinstance(doc.get("music"), list) else int(bool(doc.get("music"))),
               "markers": len(doc.get("markers", []))},
            "variants": variants, "operations": dict(sorted(by_op.items())),
            "editability": by_ed, "deliveries": [d.get("id") for d in doc.get("deliveries", []) if isinstance(d, dict)],
            "valid": not res["errors"], "problems": len(res["errors"]), "warnings": len(res["warnings"])}


def main(argv=None):
    ap = argparse.ArgumentParser(description="SPLICE 87 production model (see references/backends.md)")
    sub = ap.add_subparsers(dest="verb", required=True)
    for name in ("validate", "describe", "wrap"):
        p = sub.add_parser(name)
        p.add_argument("production")
        if name != "wrap":
            p.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        doc = read_json(a.production)
    except ProductionError as e:
        print(e, file=sys.stderr)
        return 2
    if a.verb == "wrap":
        try:
            print(json.dumps(wrap(doc), indent=1, ensure_ascii=False))
        except ProductionError as e:
            print(e, file=sys.stderr)
            return 2
        return 0
    if a.verb == "validate":
        res = check(doc)
        if a.json:
            print(json.dumps(res, indent=1))
        else:
            for p in res["errors"]:
                print(f"problem: {p}")
            for w in res["warnings"]:
                print(f"note: {w}")
            print("valid production" if not res["errors"] else f"{len(res['errors'])} problem(s)")
        return 1 if res["errors"] else 0
    if not isinstance(doc, dict):
        print("a production is a JSON object", file=sys.stderr)
        return 2
    d = describe(doc)
    if a.json:
        print(json.dumps(d, indent=1))
    else:
        print(f"{d['name']}: {d['size'][0]}x{d['size'][1]} @ {d['fps']} fps, {d['duration']} s, version {d['version']}")
        print("elements: " + ", ".join(f"{k} {v}" for k, v in d["elements"].items() if v))
        print("variants: " + (", ".join(f"{k} {v['size'][0]}x{v['size'][1]} ({v['elements']} elements)"
                                        for k, v in d["variants"].items()) or "none"))
        print("operations: " + ", ".join(f"{k} {v}" for k, v in d["operations"].items()))
        print("editability: " + ", ".join(f"{k} {v}" for k, v in d["editability"].items()))
        print("valid" if d["valid"] else f"{d['problems']} problem(s): run validate")
    return 0


if __name__ == "__main__":
    sys.exit(main())
