#!/usr/bin/env python3
"""Native Premiere build: a plan JSON (plus optional graphics package specs) becomes an editable sequence.

Standard library only. Run only by the single Premiere operator, after `session.py preflight` said ready and while
this session holds the Premiere lease (`session.py check --premiere` is run first). Drives Premiere through
scripts/premiere_client.py, so the deny list is enforced. See references/premiere.md §6 for the techniques and
limitations this encodes.

  native_build.py --plan PLAN.json --name "SEQ v01" --project ROOT --expect-project "My Film.prproj" [--pkg SPEC.json ...]
                  [--bin "02 Sequences"] [--gfx-bin "03 Graphics"] [--stills-bin "02 Photos/Stills"] [--fps 30]
                  [--media-root DIR] [--limiter-ceiling -2.5 | --no-limiter] [--save] [--remove-empty-tracks]
  native_build.py --plan PLAN.json --name "SEQ v01" --dry-run        track allocation only; no Premiere
  native_build.py ... --resume        continue an interrupted build: reconcile Premiere's real state with the journal
  native_build.py --update --plan NEW.json --name "SEQ v07" [--to "SEQ v08"] ...   surgical revision on a clone

Execution safeguards (references/premiere.md §6b): every mutation is journalled before and after it
(<project>/.film-editor/builds/<sequence>.jsonl); a re-run after an interruption must use --resume, which reads
the project, the sequence and the timeline, skips steps whose effect is verifiably present and never repeats an
unverifiable non-idempotent step (Lumetri, Hard Limiter, markers) unless --redo-unverified. Imports reuse project
items by name, media path and size and go in batches of --import-batch with --import-timeout each; a timeout
records what arrived and stops with exit 4 (a modal dialog is the likely cause), never retrying. --update applies the
plan diff by item `id` to a clone of the existing sequence (the next version) after a create_checkpoint, touching only
removed, moved, changed and added items; it refuses an APPROVED sequence. The Premiere lease is re-verified every
--lease-every mutations and before every batch import; a failed check stops at once with exit 7 and sends nothing more.

PLAN: size [W, H], optional fps, video[] (kind clip|img|photo|mov, src, path?, t0, t1, sourceIn/sourceOut, x, y,
scale, cropLR/cropTB or crop{l,t,r,b}, box [x, y, w, h] + crop_anchor [ax, ay] for cover-fit, role (picture | panel
| photo | background), slide{from_x, to_x, t:[a, b]}, keyframes[{prop, t_seq, value, ease}], lumetri{name: value},
motion[{prop: position|scale, keys[{t, v, ease}]}] in plan coordinates (re-based after cover-fit), freeze_at
(seconds: a still of that source frame, extracted with ffmpeg, replaces the clip), look "bw" | "xerox", blend,
opacity, id), audio[] (src, t0, t1, sourceIn, sourceOut, gain, fin, fout, env[[dt, dB]], role),
markers[{time|t, name, comment, type, color, duration}], track_names{tier: name}.
Package spec: graphics_layers[] (file, role, z_order, seq_in, seq_out, src_in, src_out, under_picture,
native_keyframes[]), photos[] (plan_video = a plan video id, file = a PNG already sized to its box,
box_xywh_px [x, y, w, h], native_keyframes[]): the plan item is replaced by that PNG at 100 %, centred in the box.
A layer file is looked up next to the spec, then under --project.

Every audio clip gets a Hard Limiter as a safety ceiling (default -2.5 dB with Limit True Peak on; --no-limiter
turns it off). It is a ceiling, not the loudness step: loudness is native_finish.py's gain-only offset.
Track names lose the characters Premiere refuses (\\ / : * ? " < > |), which it answers with a modal dialog.

Exit codes: 0 built and read back clean, 1 usage or plan error, 2 refused or a tool failed (or a started step cannot be
reconciled), 3 connector not configured, 4 Premiere timeout (re-run with --resume), 5 server/panel failure, 6 built but the readback found problems, 7 lease or
project check failed.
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
import premiere_client as prc  # noqa: E402
import premiere_levels as levels  # noqa: E402
import storage  # noqa: E402

PICTURE_TIERS = ["background", "picture", "panel", "photo"]     # bottom to top; graphics go above all of them
AUDIO_TIERS = ["spine", "secondary", "ambience"]
DEFAULT_TRACK_NAMES = {"background": "BACKGROUND", "picture": "PICTURE", "panel": "PANEL", "photo": "PHOTO",
                       "gfx": "GFX", "spine": "SPINE", "secondary": "SECONDARY", "ambience": "AMBIENCE"}
OVERLAP_TOLERANCE_FRAMES = 2       # touching or 2-frame overlaps (rounding) share a lane
READBACK_TOLERANCE_FRAMES = 1

# Lumetri Color property indices, verified on Premiere 26.3. Names repeat inside Lumetri (Basic and Creative both
# have Saturation, etc.), so set_effect_property by name hits the wrong one: address by index.
LUMETRI = {"temperature": 14, "tint": 15, "saturation": 16, "exposure": 19, "contrast": 20, "highlights": 21,
           "shadows": 22, "whites": 23, "blacks": 24}
LOOKS = {"bw": {"saturation": 0}, "xerox": {"saturation": 0, "contrast": 45, "blacks": -20}}
KEYFRAME_PROPS = {"position": ("Motion", "Position"), "scale": ("Motion", "Scale"), "rotation": ("Motion", "Rotation"),
                  "opacity": ("Opacity", "Opacity"), "cropLeft": ("Motion", "Crop Left"),
                  "cropRight": ("Motion", "Crop Right"), "cropTop": ("Motion", "Crop Top"),
                  "cropBottom": ("Motion", "Crop Bottom")}
TRACK_NAME_FORBIDDEN = set('\\/:*?"<>|')     # Premiere answers these with a blocking "Invalid Track Name" dialog
MARKER_TYPES = ("comment", "chapter", "segmentation", "weblink")
# EXIF orientations 5-8 store the picture rotated by 90 degrees: displayed width and height are swapped
EXIF_TRANSPOSED = {5, 6, 7, 8}


class BuildError(Exception):
    def __init__(self, message, code=1):
        super().__init__(message)
        self.code = code


def track_name(name):
    """A track name Premiere accepts without a modal dialog."""
    return "".join("-" if ch in TRACK_NAME_FORBIDDEN else ch for ch in str(name)).strip() or "TRACK"


def oriented_size(width, height, rotation=0, exif_orientation=1):
    """Displayed size of a stored frame: a +-90/270 degree rotation (video side data) or an EXIF orientation of
    5-8 (photos) swaps width and height. ffprobe reports the stored size; Premiere places the displayed one."""
    turned = (round(float(rotation or 0)) % 180 == 90) != (int(exif_orientation or 1) in EXIF_TRANSPOSED)
    return (float(height), float(width)) if turned else (float(width), float(height))


def normalise_markers(markers):
    """Plan markers to add_markers arguments: `t` is accepted for `time`, an unknown type becomes a comment, and
    empty fields are dropped."""
    out = []
    for m in markers:
        t = m.get("time", m.get("t"))
        if t is None:
            raise BuildError(f"marker {m!r} has no time")
        mk = dict(time=t, name=m.get("name", ""), comment=m.get("comment"),
                  type=m.get("type") if m.get("type") in MARKER_TYPES else "comment",
                  color=m.get("color"), duration=m.get("duration"))
        out.append({k: v for k, v in mk.items() if v is not None})
    return out


def snap(t, fps):
    """Seconds snapped to the frame grid."""
    return round(round(float(t) * fps) / fps, 4)


def picture_tier(item):
    if item.get("under_picture") or item.get("role") == "background":
        return "background"
    if item["kind"] == "mov":
        return "gfx"
    if item.get("role") in PICTURE_TIERS:
        return item["role"]
    if item.get("role") in ("tile", "grid"):
        return "panel"
    return {"clip": "picture", "img": "photo", "photo": "photo"}.get(item["kind"], "photo")


def audio_tier(item):
    role = (item.get("role") or "spine").lower()
    if "crowd" in role or "secondary" in role:
        return "secondary"
    if "amb" in role or "room" in role:
        return "ambience"
    return "spine"


def overlaps(a, b, fps):
    tol = OVERLAP_TOLERANCE_FRAMES / fps + 1e-6
    return a["t0"] < b["t1"] - tol and b["t0"] < a["t1"] - tol


def allocate(items, tiers, tier_of, fps, base=0):
    """Greedy interval lanes per tier, tiers stacked bottom to top.

    Returns ({item index: absolute track index}, {tier: (first track, count)}, next free track)."""
    tol = OVERLAP_TOLERANCE_FRAMES / fps + 1e-6
    out, tier_tracks = {}, {}
    for tier in tiers:
        lanes = []                                      # end time of the last item on each lane
        members = sorted((i for i, x in enumerate(items) if tier_of(x) == tier), key=lambda i: (items[i]["t0"], i))
        for i in members:
            it = items[i]
            for li, end in enumerate(lanes):
                if it["t0"] >= end - tol:
                    lanes[li] = it["t1"]
                    out[i] = base + li
                    break
            else:
                lanes.append(it["t1"])
                out[i] = base + len(lanes) - 1
        if lanes:
            tier_tracks[tier] = (base, len(lanes))
        base += len(lanes)
    return out, tier_tracks, base


def pack_graphics(layers, fps):
    """Order-preserving packing by z_order: each layer goes on the lowest lane that is above every overlapping
    layer of lower (or equal, earlier) z and free in time. Returns a lane per layer, in input order."""
    order = sorted(range(len(layers)), key=lambda i: (layers[i].get("z", 0), i))
    lanes, lane_of = [], {}
    for pos, i in enumerate(order):
        g = layers[i]
        floor = max([lane_of[j] + 1 for j in order[:pos] if overlaps(g, layers[j], fps)] or [0])
        lane = floor
        while lane < len(lanes) and any(overlaps(g, h, fps) for h in lanes[lane]):
            lane += 1
        if lane == len(lanes):
            lanes.append([])
        lanes[lane].append(g)
        lane_of[i] = lane
    return [lane_of[i] for i in range(len(layers))], len(lanes)


def parse_video_info(text):
    """'1080 x 1920 (1.0)' from get_project_item_info's 'Video Info' -> (1080.0, 1920.0)."""
    try:
        w, h = str(text).split(" (")[0].split(" x ")
        return float(w), float(h)
    except ValueError:
        raise BuildError(f"cannot read dimensions from Video Info {text!r}", 2)


def cover_fit(src_w, src_h, box, anchor=(0.5, 0.5)):
    """Scale, crop and centre that make a source of Premiere's own dimensions cover `box` = [x, y, w, h].

    Premiere's dimensions can differ from ffprobe's (a portrait JPEG's EXIF orientation), so pass the dimensions
    from get_project_item_info. Crops are percent of the source; Premiere crops around the anchor point, so the
    centre moves by x = box_cx - (cropL - cropR)/100 * displayW/2 (and the same vertically)."""
    bx, by, bw, bh = box
    ax, ay = anchor
    scale = max(bw / src_w, bh / src_h)
    dw, dh = src_w * scale, src_h * scale
    ox, oy = (dw - bw) / dw * 100, (dh - bh) / dh * 100
    # float noise can leave -1e-15 on an exact fit; the connector rejects any negative crop
    crop = {k: max(0.0, v) for k, v in {"l": ox * ax, "r": ox * (1 - ax), "t": oy * ay, "b": oy * (1 - ay)}.items()}
    x = bx + bw / 2 - (crop["l"] - crop["r"]) / 100 * dw / 2
    y = by + bh / 2 - (crop["t"] - crop["b"]) / 100 * dh / 2
    return round(scale * 100, 3), crop, x, y


def package_photos(pkgs, gfx_bin="03 Graphics"):
    """{plan video id: replacement} from the packages' photos[]: a PNG already sized to its box."""
    subst = {}
    for sp in pkgs:
        spec = json.loads(Path(sp).read_text())
        root = Path(sp).resolve().parent
        for ph in spec.get("photos", []):
            if ph.get("plan_video") in subst:
                raise BuildError(f"two packages replace plan video {ph['plan_video']!r}")
            bx, by, bw, bh = ph["box_xywh_px"]
            subst[ph["plan_video"]] = dict(src=Path(ph["file"]).name, path=str(root / ph["file"]),
                                           bin=f"{gfx_bin}/{spec.get('id', Path(sp).resolve().parent.name)} photos",
                                           x=bx + bw / 2, y=by + bh / 2, keyframes=ph.get("native_keyframes", []))
    return subst


def layer_path(spec_root, file, project=None):
    """A package layer next to its spec, else under the project root (specs may reference earlier packages)."""
    for base in (spec_root, project):
        if base is not None and (Path(base) / file).exists():
            return str(Path(base) / file)
    raise BuildError(f"layer file missing: {file} (looked next to the spec and under the project root)")


def load_plan(plan_path, pkgs, fps=None, project=None, gfx_bin="03 Graphics"):
    plan = json.loads(Path(plan_path).read_text())
    fps = float(fps or plan.get("fps") or 30)
    if "size" not in plan:
        raise BuildError("plan has no size [W, H]")
    subst = package_photos(pkgs, gfx_bin)
    vids = []
    for v in plan.get("video", []):
        if v["kind"] == "mov":
            continue                                  # graphics layers come from package specs
        v = dict(v, t0=snap(v["t0"], fps), t1=snap(v["t1"], fps))
        if "anchor" in v and "crop_anchor" not in v:
            v["crop_anchor"] = v["anchor"]
        if v.get("id") is not None and v["id"] in subst:
            ph = subst.pop(v["id"])
            # the package PNG is the treated photo at its box size: 100 %, no crop, no look, its own keyframes
            v = dict(v, kind="photo", src=ph["src"], path=ph["path"], bin=ph["bin"], x=ph["x"], y=ph["y"], scale=100,
                     box=None, crop=None, cropLR=0, cropTB=0, look=None, lumetri=None, motion=[], slide=None,
                     keyframes=ph["keyframes"], freeze_at=None, sourceIn=0, sourceOut=None)
        elif v.get("freeze_at") is not None:
            v["still"] = True                         # extracted at build time (the connector has no frame hold)
        vids.append(v)
    if subst:
        raise BuildError(f"package photos name plan videos that do not exist: {sorted(subst)}")
    for sp in pkgs:
        spec = json.loads(Path(sp).read_text())
        root = Path(sp).resolve().parent
        for g in spec.get("graphics_layers", []):
            vids.append(dict(kind="mov", src=Path(g["file"]).name, path=layer_path(root, g["file"], project),
                             id=g.get("id") or f"gfx:{g['file']}@{snap(g['seq_in'], fps)}", role=g.get("role"),
                             t0=snap(g["seq_in"], fps), t1=snap(g["seq_out"], fps), sourceIn=g.get("src_in", 0),
                             sourceOut=g.get("src_out"), z=g.get("z_order", 0),
                             under_picture=g.get("under_picture", False), keyframes=g.get("native_keyframes", [])))
    auds = [dict(a, t0=snap(a["t0"], fps), t1=snap(a["t1"], fps)) for a in plan.get("audio", [])]
    for it in vids + auds:
        if it["t1"] <= it["t0"]:
            raise BuildError(f"{it.get('src')}: t1 {it['t1']} is not after t0 {it['t0']}")
    return plan, fps, vids, auds


def extract_stills(vids, plan_path, media_root=None, stills_bin="02 Photos/Stills"):
    """Before any Premiere call: every freeze_at clip becomes a PNG of that exact source frame (the connector has
    no frame hold), kept in `stills/` next to the plan. A missing source, a failed extraction or a frame past the
    end stops the build here, before anything is created."""
    out_dir = Path(plan_path).resolve().parent / "stills"
    root = Path(media_root) if media_root else Path(plan_path).resolve().parent
    for k, v in enumerate(vids):
        if not v.get("still"):
            continue
        src = Path(v["path"]) if v.get("path") else root / v["src"]
        if not src.is_file():
            raise BuildError(f"{v['src']}: freeze_at needs the source file (plan `path` or --media-root); {src} not found")
        at = float(v["freeze_at"])
        tag = hashlib.sha1(str(src.resolve()).encode()).hexdigest()[:8]   # same stem, other folder: another still
        png = out_dir / f"{src.stem}_{tag}_f{at:.3f}.png"
        if not png.is_file() or png.stat().st_size == 0:
            out_dir.mkdir(exist_ok=True)
            tmp = png.with_name(png.stem + ".part.png")
            r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{at:.3f}", "-i", str(src), "-frames:v", "1",
                                str(tmp)], capture_output=True, text=True)
            if r.returncode != 0 or not tmp.is_file() or tmp.stat().st_size == 0:
                tmp.unlink(missing_ok=True)
                raise BuildError(f"{v['src']}: no frame extracted at freeze_at {at} (past the end?) "
                                 f"{r.stderr.strip()[-200:]}")
            os.replace(tmp, png)                       # never leave a truncated still to be reused
        vids[k] = dict(v, kind="photo", src=png.name, path=str(png), bin=stills_bin, sourceIn=0, sourceOut=None,
                       still=False)
    return vids


def layout(vids, auds, fps):
    """Track allocation for the whole plan: picture tiers, then graphics above them, then audio tiers."""
    pic = [i for i, v in enumerate(vids) if picture_tier(v) != "gfx"]
    gfx = [i for i, v in enumerate(vids) if picture_tier(v) == "gfx"]
    pmap, vt, nv = allocate([vids[i] for i in pic], PICTURE_TIERS, picture_tier, fps)
    vmap = {pic[k]: track for k, track in pmap.items()}
    lanes, ng = pack_graphics([vids[i] for i in gfx], fps)
    for k, i in enumerate(gfx):
        vmap[i] = nv + lanes[k]
    if ng:
        vt["gfx"] = (nv, ng)
    nv += ng
    amap, at, na = allocate(auds, AUDIO_TIERS, audio_tier, fps)
    return vmap, vt, nv, amap, at, na


def readback(placed, clips, n_video, n_audio, fps):
    """Compare what Premiere holds with the plan: every placement (start, end within one frame, track) and the
    number of video and audio items. Returns a list of problems (empty when the sequence matches)."""
    tol = READBACK_TOLERANCE_FRAMES / fps + 1e-6
    by_id = {c["clipId"]: c for c in clips}
    problems = []
    for item, cid, track in placed:
        c = by_id.get(cid)
        if not c:
            problems.append(f"missing {item['src']} @{item['t0']}")
            continue
        if abs(c["start"] - item["t0"]) > tol or abs(c["end"] - item["t1"]) > tol or c["trackIndex"] != track:
            problems.append(f"{item['src']} plan {item['t0']}-{item['t1']} track {track + 1} "
                            f"got {c['start']}-{c['end']} track {c['trackIndex'] + 1}")
    nv = sum(1 for c in clips if c.get("trackType") == "video")
    na = sum(1 for c in clips if c.get("trackType") == "audio")
    if nv != n_video:
        problems.append(f"video items {nv} != plan {n_video}")
    if na != n_audio:
        problems.append(f"audio items {na} != plan {n_audio}")
    return problems


def check_open_project(call, expect_name, project_root):
    """The open project must be the expected one: its name, a path inside the project root, and no other project
    open. Anything else stops before any mutation (never switch projects)."""
    info = call("get_project_info") or {}
    name, path = info.get("name"), info.get("path")
    if name != expect_name:
        raise BuildError(f"the open project is {name!r}, not {expect_name!r}: stop, never switch projects", 7)
    root = Path(project_root).resolve()
    try:
        inside = path and Path(path).resolve().is_relative_to(root)
    except (OSError, ValueError):
        inside = False
    if not inside:
        raise BuildError(f"the open project {path!r} is not inside the project root {str(root)!r} "
                         "(a backup or copy with the same name?): stop, never switch projects", 7)
    others = [o for o in info.get("openProjects") or [] if o.get("path") != path]
    if others:
        raise BuildError(f"other projects are open ({', '.join(str(o.get('name')) for o in others)}): "
                         "ask the director to close them", 7)
    return info




def read_generation(project):
    """The project-lease generation this session holds now (lease.json), recorded once at the start of a run."""
    try:
        g = json.loads((Path(project) / ".film-editor" / "lease.json").read_text()).get("generation")
    except (OSError, ValueError, AttributeError):
        return None
    return g if isinstance(g, int) else None


def check_lease(project, generation=None):
    """The build mutates Premiere: this session must hold the Premiere lease (and, with `generation`, the project
    lease at the generation recorded at the start: a takeover in between fails the check)."""
    cmd = [sys.executable, str(Path(__file__).resolve().parent / "session.py"), "check", "--project", str(project),
           "--premiere"] + (["--generation", str(generation)] if generation is not None else [])
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise BuildError("this session does not hold the Premiere lease (`session.py check --premiere`): "
                         + (r.stdout + r.stderr).strip()[-400:] + " Nothing further was sent to Premiere.", 7)


def assumed_lease(flag):
    """--assume-lease [FILE], tests against a fake server only: with a FILE the lease counts as lost once the file
    says 'lost' (the fake server writes it after N mutations). Without one nothing is checked."""
    if not isinstance(flag, str):
        return None

    def check():
        if Path(flag).is_file() and "lost" in Path(flag).read_text():
            raise BuildError("the (assumed) Premiere lease was lost: nothing further was sent to Premiere", 7)
    return check


def spec_hash(item):
    """Identity of an item's content apart from where it sits: a change of anything but t0/t1/track is a change
    of the clip itself (source, in/out, transform, keyframes, look, audio treatment)."""
    body = {k: v for k, v in item.items() if k not in ("t0", "t1")}
    return hashlib.sha1(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()[:12]


def bump_name(name):
    """'SEQ v07' -> 'SEQ v08' (the last vNN in the name; the digits keep their width)."""
    hits = list(re.finditer(r"v(\d+)", name))
    if not hits:
        raise BuildError(f"{name!r} has no version number (vNN) to bump: pass --to with the next version's name", 1)
    m = hits[-1]
    return name[:m.start(1)] + str(int(m.group(1)) + 1).zfill(len(m.group(1))) + name[m.end(1):]


def journal_path(project, name):
    safe = re.sub(r"[^A-Za-z0-9._ -]", "_", name).strip() or "sequence"
    return Path(project) / ".film-editor" / "builds" / f"{safe}.jsonl"


class Journal:
    """Append-only JSONL of every mutation step, written BEFORE (intent) and AFTER (done, with returned ids) it
    runs, and fsynced: a crash or a timeout leaves the last intent without a done. path=None keeps it in memory."""

    def __init__(self, path):
        self.path = Path(path) if path else None
        self.records, self.state = [], {}
        if self.path and self.path.is_file():
            for line in self.path.read_text().splitlines():
                try:
                    self._add(json.loads(line))
                except ValueError:
                    continue                             # a line cut short by the crash itself

    def _add(self, rec):
        self.records.append(rec)
        key = rec.get("key")
        if rec.get("ev") == "intent":
            self.state[key] = {"intent": rec}             # a new intent supersedes an earlier done
        elif rec.get("ev") == "done":
            self.state.setdefault(key, {})["done"] = rec

    def append(self, **rec):
        rec = dict(rec, t=time.strftime("%Y-%m-%dT%H:%M:%S"))
        self._add(rec)
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a") as f:
                f.write(json.dumps(rec, default=str) + "\n")
                f.flush()
                os.fsync(f.fileno())

    def intent(self, key, **info):
        self.append(ev="intent", key=key, **info)

    def done(self, key, **result):
        self.append(ev="done", key=key, **result)

    def rotate(self):
        """Set a finished build's journal aside (its sequence no longer exists): a new build starts a clean one."""
        if self.path and self.path.is_file():
            self.path.rename(self.path.with_name(f"{self.path.stem}.{time.strftime('%Y%m%dT%H%M%S')}.old"))
        self.records, self.state = [], {}

    def last(self, ev):
        return next((r for r in reversed(self.records) if r.get("ev") == ev), None)


# every connector tool the builder calls that changes Premiere (reads are never counted or gated)
MUTATING = {"create_bin", "import_media", "create_sequence", "move_project_item", "set_active_sequence", "add_tracks",
            "rename_track", "overwrite_clip", "unlink_clip", "remove_clip", "set_clip_transform",
            "set_keyframe_interpolation", "apply_effect", "set_effect_property", "set_clip_volume", "fade_clip_volume",
            "add_markers", "set_track_locked", "remove_empty_tracks", "save_project", "clone_sequence",
            "create_checkpoint"}
UNVERIFIED = ("the step was started, never confirmed, and its effect cannot be read back from Premiere "
              "(it may or may not have applied; repeating it could duplicate it). Check it in Premiere, then run "
              "again with --resume --redo-unverified to repeat it, or bump the version")
IMPORT_TIMEOUT_HELP = (
    "Premiere did not finish the import in {secs:g}s. {arrived} The usual cause is a modal dialog open in Premiere "
    "(media offline or unsupported, a codec or save prompt, a warning, a crash report): ask the director to look at "
    "Premiere and dismiss it. Nothing was retried. Run again with --resume: it reads the project, reuses what "
    "arrived and imports only what is missing, in batches of --import-batch.")


class Builder:
    def __init__(self, client, plan, fps, vids, auds, args, journal=None, lease=None):
        self.s, self.plan, self.fps, self.vids, self.auds, self.a = client, plan, fps, vids, auds, args
        self.nodes, self.dims, self.bins = {}, {}, set()
        self.j = journal or Journal(None)
        self.lease = lease                       # callable: raises BuildError(.., 7) when the lease is not held
        self.every = max(1, int(getattr(args, "lease_every", 10) or 10))
        self.since = 0                           # mutations since the last lease check
        self.halted = None                       # once set, nothing more is sent to Premiere
        self.resume = bool(getattr(args, "resume", False))
        self.redo = bool(getattr(args, "redo_unverified", False))
        self._clips = None
        self.claimed = set()
        self.pfx = ""
        self.seqname = getattr(args, "name", None)
        self.reused = []
        self.tol = READBACK_TOLERANCE_FRAMES / fps + 1e-6

    # ---- the connector, gated ----
    def call(self, tool, **kw):
        if self.halted:
            raise self.halted
        if tool in MUTATING:
            self.tick()
            self._clips = None
        try:
            return self.s.call_json(tool, **kw)
        except prc.ClientError as e:
            if e.code in (4, 5):                 # Premiere or the server is not answering: send nothing more
                self.halted = e
            raise

    def verify_lease(self):
        if self.lease:
            try:
                self.lease()
            except BuildError as e:
                self.halted = e
                raise
        self.since = 0

    def tick(self):
        if self.since >= self.every:
            self.verify_lease()
        self.since += 1

    def actual(self):
        """Premiere's real timeline of the active sequence (re-read after any mutation)."""
        if self._clips is None:
            self._clips = self.call("get_timeline_clips", trackType="all")["clips"]
        return self._clips

    def seq_info(self):
        return next((q for q in self.call("get_sequences") if q["name"] == self.seqname), None)

    # ---- journalled steps ----
    def step(self, key, info, do, verify=None, safe=False, adopt=None):
        """Run one mutation under the journal and the reconcile rules.

        verify() reads Premiere and returns a result dict when the step's effect is present, else None. A done step
        whose effect is still there is skipped; one whose effect is gone is repeated. A started step (intent
        without done) is adopted when its effect is present, repeated when it is verifiably absent or `safe`
        (idempotent), and otherwise STOPS the build: it is never repeated blindly."""
        st = self.j.state.get(key, {})
        if st.get("done"):
            if verify is None:
                return st["done"]
            found = verify()
            if found:
                return dict(st["done"], **found)
        elif st.get("intent"):
            found = verify() if verify else None
            if found:
                if adopt:
                    adopt(found)
                self.j.done(key, reconciled=True, **found)
                return found
            if verify is None and not safe and not self.redo:
                raise BuildError(f"step {key}: {UNVERIFIED}", 2)
        elif self.resume and verify is not None:
            found = verify()
            if found:
                if adopt:
                    adopt(found)
                self.j.done(key, reconciled=True, **found)
                return found
        self.j.intent(key, **info)
        result = do() or {}
        self.j.done(key, **result)
        return result

    # ---- bins and imports ----
    def ensure_bin(self, path):
        """Create the bin (and its parents) when no bin of that name exists yet. Premiere may accept a second bin
        with the same name, so an existing one is never created again."""
        parts = [p for p in str(path).split("/") if p]
        for k in range(1, len(parts) + 1):
            sub = "/".join(parts[:k])
            if sub in self.bins:
                continue
            leaf = parts[k - 1]
            hits = [h for h in self.call("find_project_items", query=leaf, type="bin") if h.get("name") == leaf]
            with_path = [h for h in hits if any(key in h for key in ("path", "binPath", "treePath"))]
            if with_path:      # path-aware answer: only the bin at this path counts
                hits = [h for h in with_path if any(str(h.get(key, "")).strip("/") == sub
                                                    for key in ("path", "binPath", "treePath"))]
            # without paths in the answer a same-named bin elsewhere counts as this one (never a duplicate bin)
            if not hits:
                self.j.intent(f"bin:{sub}")
                try:
                    self.call("create_bin", name=leaf, parentBinPath="/".join(parts[:k - 1]))
                except prc.ClientError as e:
                    if e.code != 2:                # a tool error is reported by the import that follows
                        raise
                self.j.done(f"bin:{sub}")
            self.bins.add(sub)

    def lookup(self, src, path=None):
        """Project items named `src`. find_project_items reports {name, nodeId, type, bin?, mediaPath?, offline?}
        and no size. With the plan's local `path` an item is reusable when its mediaPath resolves to the same file
        (realpath), or to another file on disk of the same size. An offline item, one without a media path or whose
        file is gone is not reusable, and neither is one from a different file: stop rather than import a duplicate."""
        hits = [h for h in self.call("find_project_items", query=src) if h["name"] == src and h.get("type") != "bin"]
        if path:
            size = os.path.getsize(path) if os.path.isfile(path) else None
            for h in hits:
                mp = h.get("mediaPath")
                if h.get("offline") or not mp or not os.path.isfile(mp):
                    raise BuildError(f"the project item {src!r} is not reusable ({'offline' if h.get('offline') else 'no readable media path'}"
                                     f"{': ' + mp if mp else ''}): relink or remove it in Premiere. Not importing a "
                                     "duplicate", 2)
                if os.path.realpath(mp) != os.path.realpath(path) and os.path.getsize(mp) != size:
                    raise BuildError(f"the project already holds {src!r} from {mp} ({os.path.getsize(mp)} bytes), not "
                                     f"{path} ({size} bytes): rename one so the plan names one item", 2)
        return hits

    def node(self, src, path=None, bin_path=None):
        if src in self.nodes:
            return self.nodes[src]
        hits = self.lookup(src, path)
        if not hits and path:
            target = bin_path or self.a.gfx_bin
            self.ensure_bin(target)
            self.import_files([(src, path)], target)
            hits = self.lookup(src, path)
        if not hits:
            raise BuildError(f"project item not found: {src}", 2)
        if len(hits) > 1:
            raise BuildError(f"{len(hits)} project items are named {src!r}: rename or remove the duplicates so the "
                             "plan names one item", 2)
        self.nodes[src] = hits[0]["nodeId"]
        return self.nodes[src]

    def import_all(self):
        """Reuse what the project already holds (by name, media path and size), import the rest in small batches."""
        want = {}
        for it in list(self.vids) + list(self.auds):
            if it.get("path") and it["src"] not in want:
                want[it["src"]] = (it["path"], it.get("bin") or self.a.gfx_bin)
        todo = {}
        for src, (path, bin_path) in want.items():
            hits = self.lookup(src, path)
            if len(hits) > 1:
                raise BuildError(f"{len(hits)} project items are named {src!r}: rename or remove the duplicates so "
                                 "the plan names one item", 2)
            if hits:
                self.nodes[src] = hits[0]["nodeId"]
                self.reused.append(src)
            else:
                todo.setdefault(bin_path, []).append((src, path))
        size = max(1, int(getattr(self.a, "import_batch", 8) or 8))
        for bin_path, files in todo.items():
            self.ensure_bin(bin_path)
            for k in range(0, len(files), size):
                self.import_files(files[k:k + size], bin_path)

    def import_files(self, chunk, bin_path):
        """One batch import with its own timeout. The lease is verified first. A timeout reads back what arrived,
        journals it, and stops with exit 4: never retried automatically."""
        self.verify_lease()
        names = [n for n, _ in chunk]
        key = f"import:{bin_path}:" + hashlib.sha1("|".join(names).encode()).hexdigest()[:8]
        secs = float(getattr(self.a, "import_timeout", 300) or 300)
        self.j.intent(key, bin=bin_path, files=[p for _, p in chunk])
        try:
            self.call("import_media", _timeout=secs, filePaths=[p for _, p in chunk], targetBinPath=bin_path)
        except prc.ClientError as e:
            if e.code != 4:
                raise
            arrived, known = [], True
            for n, p in chunk:
                try:
                    if [h for h in self.s.call_json("find_project_items", _timeout=20, query=n)
                            if h["name"] == n and h.get("type") != "bin"]:
                        arrived.append(n)
                except prc.ClientError:
                    known = False
                    break
            self.j.append(ev="timeout", key=key, arrived=arrived if known else None,
                          missing=[n for n in names if n not in arrived] if known else None)
            seen = (f"{len(arrived)} of {len(names)} files had arrived ({', '.join(arrived) or 'none'})."
                    if known else "The project could not be read afterwards (Premiere is still blocked).")
            raise prc.ClientError(IMPORT_TIMEOUT_HELP.format(secs=secs, arrived=seen), 4)
        for src, path in chunk:
            hits = self.lookup(src, path)
            if len(hits) != 1:
                raise BuildError(f"after the import, {len(hits)} project items are named {src!r}", 2)
            self.nodes[src] = hits[0]["nodeId"]
        self.j.done(key, imported=names)

    def source_dims(self, nid):
        if nid not in self.dims:
            self.dims[nid] = parse_video_info(self.call("get_project_item_info", nodeId=nid).get("Video Info", ""))
        return self.dims[nid]

    def only(self, placed, keep, cid):
        """overwrite_clip brings the other half of a linked clip (a video brings its audio; an audio brings its
        video, onto a new top track). Keep `keep`, unlink, and remove the other half without its link."""
        other = [p["clipId"] for p in placed if p["trackType"] != keep]
        if other:
            self.call("unlink_clip", clipId=cid)
            for oc in other:
                self.call("remove_clip", clipId=oc, includeLinked=False)
        return len(other)

    def keyframes(self, v):
        """Package keyframes plus plan motion[], re-based from the plan's position and scale to the placed ones
        (cover-fit moves the centre and changes the scale)."""
        kfs = list(v.get("keyframes") or [])
        px, py = v.get("plan_xy") or (None, None)
        psc = v.get("plan_scale")
        for m in v.get("motion") or []:
            for k in m["keys"]:
                val = k["v"]
                if m["prop"] == "position" and px is not None and "x" in v:
                    val = [val[0] - px + v["x"], val[1] - py + v["y"]]
                elif m["prop"] == "scale" and psc:
                    val = val * v["scale"] / psc
                kfs.append({"prop": m["prop"], "t_seq": k["t"], "value": val, "ease": k.get("ease", "linear")})
        return kfs

    def geometry(self, v, cid):
        """Transform, crop, slide and keyframes: absolute values, so repeating it is harmless."""
        # motion[] keys are in plan coordinates: relative to the plan's x/y and scale, or, for a boxed item
        # without them, to the box centre and 100 %
        box = v.get("box")
        if "x" in v:
            plan_xy = (v["x"], v["y"])
        elif box:
            plan_xy = (box[0] + box[2] / 2, box[1] + box[3] / 2)
        else:
            plan_xy = (None, None)
        v = dict(v, plan_xy=plan_xy, plan_scale=v.get("scale") or (100 if box else None))
        if v.get("box") and v["kind"] != "mov":
            sw, sh = self.source_dims(self.node(v["src"], v.get("path")))
            if v.get("src_size"):     # the plan's (ffprobe) size, oriented, must agree with Premiere's
                ow, oh = oriented_size(*v["src_size"], v.get("rotation", 0), v.get("exif_orientation", 1))
                if (round(ow), round(oh)) != (round(sw), round(sh)):
                    print(f"NOTE: {v['src']}: the plan's oriented size {ow:g} x {oh:g} differs from Premiere's "
                          f"{sw:g} x {sh:g}; fitting with Premiere's")
            scale, crop, x, y = cover_fit(sw, sh, v["box"], tuple(v.get("crop_anchor", (0.5, 0.5))))
            if v.get("slide"):
                sl = v["slide"]
                v = dict(v, slide=dict(sl, to_x=x, from_x=x + (sl["from_x"] - sl["to_x"])))
            v = dict(v, scale=scale, crop=crop, x=x, y=y)
        tr = {}
        if "x" in v and v["kind"] != "mov":
            tr.update(x=v["x"], y=v["y"], scale=v.get("scale", 100))
            c = v.get("crop") or {}
            lr, tb = v.get("cropLR", 0), v.get("cropTB", 0)
            crops = dict(cropLeft=c.get("l", lr), cropRight=c.get("r", lr), cropTop=c.get("t", tb), cropBottom=c.get("b", tb))
            tr.update({k: val for k, val in crops.items() if val})
        if v.get("blend"):
            tr["blendMode"] = v["blend"]
        if v.get("opacity") is not None:
            tr["opacity"] = v["opacity"]
        if v.get("slide"):
            sl = v["slide"]
            still = {k: tr[k] for k in ("y", "scale") if k in tr}
            self.call("set_clip_transform", clipId=cid, x=sl["from_x"], time=snap(sl["t"][0], self.fps), **still)
            self.call("set_clip_transform", clipId=cid, x=sl["to_x"], time=snap(sl["t"][1], self.fps), **still)
            rest = {k: val for k, val in tr.items() if k not in ("x", "y", "scale")}
            if rest:
                self.call("set_clip_transform", clipId=cid, **rest)
            # 'ease' is accepted and reads back as bezier: verify as bezier, not ease
            self.call("set_keyframe_interpolation", clipId=cid, effect="Motion", property="Position", keyframe="all",
                      interpolation="ease")
        elif tr:
            self.call("set_clip_transform", clipId=cid, **tr)
        for kf in self.keyframes(v):
            prop = kf["prop"]
            if prop not in KEYFRAME_PROPS:
                raise BuildError(f"{v['src']}: keyframe property {prop!r} is not supported")
            # a key outside the clip is lost: clamp it to the clip's first and last frame
            t = min(max(snap(kf["t_seq"], self.fps), v["t0"]), snap(v["t1"] - 1 / self.fps, self.fps))
            if prop == "position":
                self.call("set_clip_transform", clipId=cid, x=kf["value"][0], y=kf["value"][1], time=t)
            else:
                self.call("set_clip_transform", clipId=cid, time=t, **{prop: kf["value"]})
            if kf.get("ease", "linear") != "linear":
                effect, name = KEYFRAME_PROPS[prop]
                self.call("set_keyframe_interpolation", clipId=cid, effect=effect, property=name, keyframe={"time": t},
                          interpolation=kf["ease"])

    def lumetri_values(self, v):
        values = dict(LOOKS.get(v.get("look"), {}), **(v.get("lumetri") or {}))
        if v.get("look") and v["look"] not in LOOKS:
            raise BuildError(f"{v['src']}: unknown look {v['look']!r} (known: {', '.join(LOOKS)})")
        unknown = sorted(set(values) - set(LUMETRI))
        if unknown:
            raise BuildError(f"{v['src']}: unknown Lumetri properties {unknown} (known: {', '.join(LUMETRI)})")
        return values

    def lumetri(self, v, cid):
        """apply_effect adds an effect instance each time: never repeated without a way to read it back."""
        values = self.lumetri_values(v)
        if values:
            self.call("apply_effect", clipId=cid, effectName="Lumetri Color")
            for k, val in values.items():
                self.call("set_effect_property", clipId=cid, effect="Lumetri Color", property=LUMETRI[k], value=val)

    def transform(self, v, cid):
        self.geometry(v, cid)
        self.lumetri(v, cid)

    # ---- placing ----
    def match(self, key, kind, item, track):
        """The clip Premiere really holds for this plan item (type, track, start, end, source name), not already
        claimed by another item; the journal's own clip id first."""
        st = self.j.state.get(key, {})
        prefer = (st.get("done") or st.get("intent") or {}).get("clipId")
        cands = [c for c in self.actual() if c.get("trackType") == kind and c.get("trackIndex") == track
                 and c["clipId"] not in self.claimed and c.get("name", item["src"]) == item["src"]
                 and abs(c["start"] - item["t0"]) <= self.tol and abs(c["end"] - item["t1"]) <= self.tol]
        cands.sort(key=lambda c: c["clipId"] != prefer)
        return {"clipId": cands[0]["clipId"]} if cands else None

    def clear_strays(self, kind, item):
        """A placement that was interrupted before its linked other half was removed: remove that half now."""
        other = "audio" if kind == "video" else "video"
        for c in [c for c in self.actual() if c.get("trackType") == other and c["clipId"] not in self.claimed
                  and c.get("name", item["src"]) == item["src"] and abs(c["start"] - item["t0"]) <= self.tol]:
            try:
                self.call("unlink_clip", clipId=c["clipId"])
            except prc.ClientError as e:
                if e.code != 2:
                    raise
            self.call("remove_clip", clipId=c["clipId"], includeLinked=False)

    def place_video(self, key, v, track):
        dur = v["t1"] - v["t0"]
        sin = float(v.get("sourceIn") or 0.0)
        sout = v.get("sourceOut") if v["kind"] in ("clip", "mov") and v.get("sourceOut") else sin + dur

        def do():
            r = self.call("overwrite_clip", nodeId=self.node(v["src"], v.get("path"), v.get("bin")), trackType="video",
                          trackIndex=track, sourceIn=sin, sourceOut=sout, time=v["t0"])
            cid = [p for p in r["placed"] if p["trackType"] == "video"][0]["clipId"]
            return {"clipId": cid, "halves_removed": self.only(r["placed"], "video", cid)}

        res = self.step(key, dict(kind="video", id=v.get("id"), src=v["src"], t0=v["t0"], t1=v["t1"], track=track,
                                  hash=spec_hash(v)), do, verify=lambda: self.match(key, "video", v, track),
                        adopt=lambda f: self.clear_strays("video", v))
        cid = res["clipId"]
        self.claimed.add(cid)
        self.step(f"{key}:xf:{cid}", {"clipId": cid}, lambda: self.geometry(v, cid), safe=True)
        if self.lumetri_values(v):
            self.step(f"{key}:fx:{cid}", {"clipId": cid}, lambda: self.lumetri(v, cid))
        return res

    def place_audio(self, key, x, track):
        a = self.a
        ain = float(x.get("sourceIn") or 0.0)

        def do():
            r = self.call("overwrite_clip", nodeId=self.node(x["src"], x.get("path")), trackType="audio",
                          trackIndex=track, sourceIn=ain, sourceOut=x.get("sourceOut") or ain + x["t1"] - x["t0"],
                          time=x["t0"])
            cid = [p for p in r["placed"] if p["trackType"] == "audio"][0]["clipId"]
            return {"clipId": cid, "halves_removed": self.only(r["placed"], "audio", cid)}

        res = self.step(key, dict(kind="audio", id=x.get("id"), src=x["src"], t0=x["t0"], t1=x["t1"], track=track,
                                  hash=spec_hash(x)), do, verify=lambda: self.match(key, "audio", x, track),
                        adopt=lambda f: self.clear_strays("audio", x))
        cid = res["clipId"]
        self.claimed.add(cid)

        def levels_():
            if x.get("gain"):
                self.call("set_clip_volume", clipId=cid, volumeDb=x["gain"])
            if x.get("fin") or x.get("fout"):
                self.call("fade_clip_volume", clipId=cid, fadeIn=x.get("fin") or 0, fadeOut=x.get("fout") or 0,
                          **({"volumeDb": x["gain"]} if x.get("gain") else {}))
            for dt, db in x.get("env") or []:
                self.call("set_clip_volume", clipId=cid, volumeDb=db, time=snap(x["t0"] + dt, self.fps))

        self.step(f"{key}:ax:{cid}", {"clipId": cid}, levels_, safe=True)
        limited = 0
        if a.limiter_ceiling is not None:
            def limit():
                # safety ceiling only; Maximum Amplitude is normalised (1.0 = 0 dB, linear in dB to 0 = -100 dB)
                self.call("apply_effect", clipId=cid, effectName="Hard Limiter")
                self.call("set_effect_property", clipId=cid, effect="Hard Limiter", property=levels.MAX_AMPLITUDE_INDEX,
                          value=round(levels.db_to_limiter(a.limiter_ceiling), 4))
                self.call("set_effect_property", clipId=cid, effect="Hard Limiter",
                          property=levels.LIMIT_TRUE_PEAK_INDEX, value=1)
            self.step(f"{key}:lim:{cid}", {"clipId": cid}, limit)
            limited = 1
        return res, limited

    # ---- sequence scaffolding ----
    def activate(self):
        a = self.a
        cur = self.seq_info()
        # every track, clip and readback call acts on the active sequence: make it the right one, and check
        self.call("set_active_sequence", sequence=cur.get("id") or self.seqname)
        active = self.call("get_active_sequence") or {}
        if active.get("name") != self.seqname:
            raise BuildError(f"the active sequence is {active.get('name')!r}, not {self.seqname!r}: stop", 2)
        self._clips = None
        return cur

    def setup_tracks(self, vt, at, nv, na, first=(0, 0)):
        def have():
            q = self.seq_info()
            return {"videoTracks": q["videoTracks"], "audioTracks": q["audioTracks"]} \
                if q["videoTracks"] >= nv and q["audioTracks"] >= na else None

        def add():
            q = self.seq_info()
            if nv > q["videoTracks"] or na > q["audioTracks"]:
                self.call("add_tracks", videoTracks=max(0, nv - q["videoTracks"]), audioTracks=max(0, na - q["audioTracks"]))
            return {}

        self.step(f"{self.pfx}tracks", {"video": nv, "audio": na}, add, verify=have)
        names = dict(DEFAULT_TRACK_NAMES, **(self.plan.get("track_names") or {}))
        for ki, (kind, tiers) in enumerate((("video", vt), ("audio", at))):
            for tier, (start, n) in tiers.items():
                for k in range(n):
                    idx = start + k
                    if idx < first[ki]:
                        continue
                    label = track_name(names.get(tier, tier.upper()) + (f" {k + 1}" if n > 1 else ""))

                    def rename(kind=kind, idx=idx, label=label):
                        try:
                            self.call("rename_track", trackType=kind, trackIndex=idx, name=label)
                        except prc.ClientError as e:
                            if e.code in (4, 5):
                                raise
                            print(f"NOTE: rename_track: {e}")
                        return {}
                    self.step(f"{self.pfx}rename:{kind}:{idx}", {"name": label}, rename, safe=True)

    def lock_video(self, nv, locked):
        for i in range(nv):
            self.call("set_track_locked", trackType="video", trackIndex=i, locked=locked)
        return {}

    def finish(self, placed, nv, na, report_extra):
        """Markers are done by the caller; read the timeline back, optionally tidy and save, journal the final state."""
        a = self.a
        clips = self.call("get_timeline_clips", trackType="all")["clips"]
        problems = readback(placed, clips, len(self.vids), len(self.auds), self.fps)
        items = []
        for item, cid, track in placed:
            items.append(dict(id=item.get("id"), kind="video" if any(item is v for v in self.vids) else "audio", src=item["src"],
                              t0=item["t0"], t1=item["t1"], track=track, hash=spec_hash(item), clipId=cid))
        self.j.append(ev="state", name=self.seqname, items=items, readback_problems=len(problems),
                      markers=normalise_markers(self.plan.get("markers") or []))
        if a.remove_empty_tracks and not problems:
            self.call("remove_empty_tracks", checkpoint=False)
        if a.save and not problems:
            self.call("save_project")
        return dict(sequence=self.seqname, plan=str(a.plan), packages=[str(p) for p in a.pkg],
                    built_at=time.strftime("%Y-%m-%dT%H:%M:%S"), video_items=len(self.vids), audio_items=len(self.auds),
                    video_tracks=nv, audio_tracks=na, limiter_ceiling_db=a.limiter_ceiling, readback_problems=problems,
                    saved=bool(a.save and not problems), resumed=self.resume, reused_imports=self.reused,
                    journal=str(self.j.path) if self.j.path else None, **report_extra)

    def guarded(self, fn, *args):
        """Journal why a run stopped, and point a stopped run at --resume."""
        try:
            return fn(*args)
        except (BuildError, prc.ClientError) as e:
            self.j.append(ev="halt", code=e.code, message=str(e)[:500])
            if e.code in (4, 5, 7) and self.j.path and "--resume" not in str(e):
                raise type(e)(f"{e} [journal {self.j.path}: after fixing the cause run again with --resume; it "
                              "reads Premiere's real state and never repeats a step blindly]", e.code)
            raise

    def run(self, vmap, vt, nv, amap, at, na):
        return self.guarded(self._run, vmap, vt, nv, amap, at, na)

    def _run(self, vmap, vt, nv, amap, at, na):
        a = self.a
        check_open_project(self.call, a.expect_project, a.project)
        existing = [q for q in self.call("get_sequences") if q["name"] == a.name]
        if not self.resume:
            if existing:
                raise BuildError(f"sequence {a.name!r} exists: bump the version instead "
                                 "(or --resume to continue an interrupted build of it)", 1)
            if self.j.records and self.j.last("state"):
                self.j.rotate()                  # a finished build whose sequence is gone: start clean
            if self.j.records:
                raise BuildError(f"a build journal for {a.name!r} exists: an earlier run was interrupted. Run again "
                                 "with --resume (it reads Premiere's real state and continues) or bump the version; "
                                 "a blind re-run could duplicate what already arrived", 2)
            self.j.append(ev="start", name=a.name, plan=str(a.plan))
        else:
            if existing and not self.j.records:
                raise BuildError(f"sequence {a.name!r} exists but there is no build journal for it: nothing to "
                                 "reconcile against. Bump the version", 2)
            self.j.append(ev="resume")
        self.seqname = a.name
        self.import_all()
        W, H = self.plan["size"]
        self.step("sequence", {"name": a.name}, lambda: self.call("create_sequence", name=a.name, width=W, height=H,
                                                                  fps=self.fps) and {} or {},
                  verify=lambda: {"id": q["id"]} if (q := self.seq_info()) else None)
        if a.bin:
            self.step("sequence-bin", {"bin": a.bin}, self.move_to_bin, safe=True)
        cur = self.activate()
        self.setup_tracks(vt, at, nv, na)
        placed, removed, limited = [], 0, 0
        for i, v in enumerate(self.vids):
            res = self.place_video(f"v:{v.get('id') or i}", v, vmap[i])
            removed += res.get("halves_removed", 0)
            placed.append((v, res["clipId"], vmap[i]))
        # Locked tracks do not block linked media, they only redirect it to the next unlocked track. Lock picture
        # anyway (so nothing is overwritten), and remove whatever the overwrite brings along.
        self.step("lock", {"tracks": nv}, lambda: self.lock_video(nv, True), safe=True)
        try:
            for i, x in enumerate(self.auds):
                res, lim = self.place_audio(f"a:{x.get('id') or i}", x, amap[i])
                removed += res.get("halves_removed", 0)
                limited += lim
                placed.append((x, res["clipId"], amap[i]))
        finally:
            if not self.halted:           # never send anything to a Premiere or a lease that has stopped us
                self.lock_video(nv, False)
        if self.plan.get("markers"):
            # add_markers duplicates when repeated and markers cannot be read back: an unconfirmed one stops a resume
            self.step("markers", {"count": len(self.plan["markers"])},
                      lambda: self.call("add_markers", markers=normalise_markers(self.plan["markers"])) and {} or {})
        return self.finish(placed, nv, na, dict(linked_halves_removed=removed, limited_audio_clips=limited))

    def move_to_bin(self):
        a = self.a
        leaf = a.bin.rstrip("/").split("/")[-1]
        seqs = [h for h in self.call("find_project_items", query=a.name, type="sequence") if h["name"] == a.name]
        dest = [h for h in self.call("find_project_items", query=leaf, type="bin") if h["name"] == leaf]
        if seqs and dest:
            self.call("move_project_item", nodeId=seqs[0]["nodeId"], targetBinPath=a.bin)
        else:
            print(f"NOTE: bin {a.bin!r} not found; the sequence stays where Premiere created it")
        return {}

    # ---- surgical update ----
    def update(self, vmap, vt, nv, amap, at, na):
        return self.guarded(self._update, vmap, vt, nv, amap, at, na)

    def _update(self, vmap, vt, nv, amap, at, na):
        """Apply the plan diff to a CLONE of an existing sequence (the director's versioning: a new version is a
        clone_sequence of the latest, never an edit in place), touching only the items that changed."""
        a = self.a
        check_open_project(self.call, a.expect_project, a.project)
        src_name, target = a.name, a.to or bump_name(a.name)
        for n in (src_name, target):
            if "APPROVED" in n.upper():
                raise BuildError(f"{n!r} is APPROVED: an approved sequence is never edited or updated (premiere.md §5). "
                                 "Clone it to the next version by hand and update that one", 2)
        seqs = self.call("get_sequences")
        src = next((q for q in seqs if q["name"] == src_name), None)
        tgt = next((q for q in seqs if q["name"] == target), None)
        if src is None and not (self.resume and tgt):
            raise BuildError(f"sequence {src_name!r} not found: --update needs the existing sequence's name", 1)
        self.seqname, self.pfx = target, "u:"
        if not self.resume:
            if tgt:
                raise BuildError(f"{target!r} exists: run again with --resume to continue an interrupted update of it, "
                                 "or pass --to with another name", 1)
            if self.j.records and self.j.last("state"):
                self.j.rotate()
            if self.j.records:
                raise BuildError(f"an update journal for {target!r} exists: an earlier run was interrupted. Run again "
                                 "with --resume, or pass --to with another name", 2)
            base = self.base_items(src_name, src)
            self.j.append(ev="update", source=src_name, target=target, base=base, plan=str(a.plan),
                          markers=(self.last_state(src_name) or {}).get("markers", []))
        else:
            if not self.j.last("update"):
                raise BuildError(f"no update journal for {target!r}: nothing to reconcile against", 2)
            self.j.append(ev="resume")
        upd = self.j.last("update")
        base = upd["base"]

        # 1. the clone (verifiable: the target either exists or it does not)
        def clone():
            self.call("clone_sequence", sequence=(src or {}).get("id") or src_name, newName=target)
            return {}
        self.step("u:clone", {"from": src_name, "to": target}, clone,
                  verify=lambda: {"id": q["id"]} if (q := self.seq_info()) else None)
        if self.seq_info() is None:
            raise BuildError(f"clone_sequence did not produce {target!r}: stop; nothing was changed in {src_name!r}", 2)
        cur = self.activate()
        self.step("u:checkpoint", {"label": f"before surgical update {target}"},
                  lambda: self.call("create_checkpoint", label=f"before surgical update {target}") and {} or {}, safe=True)

        # 2. which clip of the clone is which plan item (read once, journalled)
        mp = self.j.last("map")
        if mp is None:
            self.claimed = set()
            mapping = {}
            for it in base:
                c = self.match("u:map", it["kind"], it, it["track"])
                if not c:
                    raise BuildError(f"the clone {target!r} has no clip for {it['kind']} item {it['id']!r} "
                                     f"({it['src']} {it['t0']}-{it['t1']} on track {it['track'] + 1}): the sequence was "
                                     f"changed by hand since its build. Nothing was updated; {target!r} is a clone: "
                                     "delete it or bump the version and rebuild", 2)
                mapping[f"{it['kind']}:{it['id']}"] = c["clipId"]
                self.claimed.add(c["clipId"])
            self.j.append(ev="map", map=mapping)
            mp = self.j.last("map")
        mapping = mp["map"]

        # 3. the diff, by plan id
        old = {(it["kind"], it["id"]): it for it in base}
        new = {("video", v["id"]): (v, vmap[i]) for i, v in enumerate(self.vids)}
        new.update({("audio", x["id"]): (x, amap[i]) for i, x in enumerate(self.auds)})
        diff = {"removed": [k for k in old if k not in new], "added": [k for k in new if k not in old],
                "changed": [], "moved": [], "same": []}
        for k, (item, track) in new.items():
            o = old.get(k)
            if o is None:
                continue
            if o["hash"] != spec_hash(item):
                diff["changed"].append(k)
            elif o["track"] != track or abs(o["t0"] - item["t0"]) > 1e-4 or abs(o["t1"] - item["t1"]) > 1e-4:
                diff["moved"].append(k)
            else:
                diff["same"].append(k)
        self.claimed = {mapping[f"{k[0]}:{k[1]}"] for k in diff["same"]}

        # 4. tracks the new layout needs, and the removals
        first = (src or cur)["videoTracks"], (src or cur)["audioTracks"]
        self.setup_tracks(vt, at, nv, na, first=first)
        for k in diff["removed"] + diff["changed"] + diff["moved"]:
            cid = mapping[f"{k[0]}:{k[1]}"]
            self.step(f"u:rm:{k[0]}:{k[1]}", {"clipId": cid},
                      lambda cid=cid: self.call("remove_clip", clipId=cid, includeLinked=False) and {} or {},
                      verify=lambda cid=cid: {} if cid not in {c["clipId"] for c in self.actual()} else None)
            self.claimed.discard(cid)

        # 5. placements of what changed, moved or is new
        redo = set(diff["changed"] + diff["moved"] + diff["added"])
        placed, removed, limited = [], 0, 0
        for i, v in enumerate(self.vids):
            k = ("video", v["id"])
            if k in redo:
                res = self.place_video(f"u:v:{v['id']}", v, vmap[i])
                removed += res.get("halves_removed", 0)
                placed.append((v, res["clipId"], vmap[i]))
            else:
                placed.append((v, mapping[f"video:{v['id']}"], vmap[i]))
        audio_todo = [i for i, x in enumerate(self.auds) if ("audio", x["id"]) in redo]
        if audio_todo:
            self.step("u:lock", {"tracks": nv}, lambda: self.lock_video(nv, True), safe=True)
        try:
            for i, x in enumerate(self.auds):
                if i in audio_todo:
                    res, lim = self.place_audio(f"u:a:{x['id']}", x, amap[i])
                    removed += res.get("halves_removed", 0)
                    limited += lim
                    placed.append((x, res["clipId"], amap[i]))
                else:
                    placed.append((x, mapping[f"audio:{x['id']}"], amap[i]))
        finally:
            if audio_todo and not self.halted:
                self.lock_video(nv, False)

        # 6. markers: add the new ones; removing or moving a marker has no verified route, so report them
        old_m = [json.dumps(m, sort_keys=True) for m in upd.get("markers") or []]
        new_m = normalise_markers(self.plan.get("markers") or [])
        add_m = [m for m in new_m if json.dumps(m, sort_keys=True) not in old_m]
        gone_m = [m for m in map(json.loads, old_m) if m not in new_m]
        if add_m:
            self.step("u:markers", {"count": len(add_m)}, lambda: self.call("add_markers", markers=add_m) and {} or {})
        label = lambda ks: sorted(f"{kind}:{i}" for kind, i in ks)
        extra = dict(updated_from=src_name, unchanged=label(diff["same"]), removed=label(diff["removed"]),
                     moved=label(diff["moved"]), changed=label(diff["changed"]), added=label(diff["added"]),
                     markers_added=len(add_m), markers_not_removed=gone_m, linked_halves_removed=removed,
                     limited_audio_clips=limited)
        return self.finish(placed, nv, na, extra)

    def last_state(self, name):
        return Journal(journal_path(self.a.project, name)).last("state")

    def base_items(self, src_name, src):
        """The items of the source sequence as its build journal recorded them, checked against Premiere itself."""
        st = self.last_state(src_name)
        if not st:
            raise BuildError(f"no finished build journal for {src_name!r} ({journal_path(self.a.project, src_name)}): "
                             "--update matches items by plan id against what the build recorded, so a sequence built "
                             "without one cannot be updated surgically. Rebuild it as a new version", 2)
        if any(it.get("id") is None for it in st["items"]):
            raise BuildError(f"{src_name!r} was built from a plan with items that have no `id`: cannot match them. "
                             "Give every item an id and rebuild as a new version", 2)
        keep, self.seqname = self.seqname, src_name
        self.call("set_active_sequence", sequence=src["id"] if src.get("id") else src_name)
        self._clips = None
        live = {c["clipId"]: c for c in self.actual()}
        self.seqname = keep
        gone = [f"{it['kind']} {it['id']}" for it in st["items"] if it["clipId"] not in live]
        if gone:
            raise BuildError(f"{src_name!r} no longer matches its build journal ({', '.join(gone[:6])} missing): it was "
                             "changed since the build (by hand, or restored from a checkpoint, which renumbers clips). "
                             "Nothing was updated", 2)
        return st["items"]


def validate_plan(vids, auds, plan):
    """Plan errors that must stop before Premiere is touched: effects the builder cannot apply."""
    for v in vids:
        for kf in (v.get("keyframes") or []):
            if kf["prop"] not in KEYFRAME_PROPS:
                raise BuildError(f"{v['src']}: keyframe property {kf['prop']!r} is not supported")
        if v.get("look") and v["look"] not in LOOKS:
            raise BuildError(f"{v['src']}: unknown look {v['look']!r} (known: {', '.join(LOOKS)})")
        unknown = sorted(set(v.get("lumetri") or {}) - set(LUMETRI))
        if unknown:
            raise BuildError(f"{v['src']}: unknown Lumetri properties {unknown} (known: {', '.join(LUMETRI)})")


def require_ids(vids, auds):
    """--update matches items by plan id: every item needs one, and they are unique within video and audio."""
    for kind, items in (("video", vids), ("audio", auds)):
        missing = [f"{it.get('src')} @{it['t0']}" for it in items if it.get("id") is None]
        if missing:
            raise BuildError(f"--update needs an `id` on every plan item; {kind} items without one: "
                             f"{', '.join(missing[:6])}", 1)
        ids = [it["id"] for it in items]
        dup = sorted({i for i in ids if ids.count(i) > 1}, key=str)
        if dup:
            raise BuildError(f"--update needs unique plan ids; duplicated {kind} ids: {dup}", 1)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--plan", required=True)
    ap.add_argument("--name", required=True, help="new sequence name; an existing name is refused (bump the version). "
                    "With --update: the EXISTING sequence to revise (it is cloned to the next version)")
    ap.add_argument("--pkg", action="append", default=[], help="graphics package spec JSON (repeatable)")
    ap.add_argument("--project", help="project root: deny rules, lease check, report location")
    ap.add_argument("--expect-project", help="the open Premiere project's name, e.g. 'My Film.prproj'; anything else stops")
    ap.add_argument("--bin", default="", help="bin path to move the new sequence into")
    ap.add_argument("--gfx-bin", default="03 Graphics", help="bin for imported package graphics")
    ap.add_argument("--stills-bin", default="02 Photos/Stills", help="bin for freeze_at stills")
    ap.add_argument("--media-root", help="folder holding the plan's sources, for freeze_at (default: the plan's folder)")
    lim = ap.add_mutually_exclusive_group()
    lim.add_argument("--limiter-ceiling", type=float, default=-2.5,
                     help="Hard Limiter safety ceiling on every audio clip, dB (default -2.5; 0 .. -100)")
    lim.add_argument("--no-limiter", dest="limiter_ceiling", action="store_const", const=None,
                     help="no Hard Limiter on the audio clips")
    ap.add_argument("--fps", type=float, help="frame rate (default: the plan's fps, else 30)")
    ap.add_argument("--save", action="store_true", help="save_project after a clean readback (ask the director first)")
    ap.add_argument("--remove-empty-tracks", action="store_true", help="after a clean readback, on the new sequence only")
    ap.add_argument("--timeout", type=float, help="seconds per connector call")
    ap.add_argument("--report", help="where to write the build report (default: next to the plan)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--resume", action="store_true",
                    help="continue an interrupted build or update: read Premiere's real state (items, sequence, "
                         "timeline), reconcile it with the journal and the plan, skip what is verifiably there, and "
                         "continue from the first missing step. Required after any exit 4/5/7 and whenever a journal exists")
    ap.add_argument("--redo-unverified", action="store_true",
                    help="with --resume: repeat a step that was started but cannot be read back (an effect, a marker) "
                         "after you checked in Premiere that it did not apply")
    ap.add_argument("--update", action="store_true",
                    help="surgical revision: apply the plan diff (by item id) to the existing sequence --name, on a "
                         "clone of it (the next version, or --to), after a create_checkpoint; only removed, moved, "
                         "changed and added items are touched. Refuses an APPROVED sequence")
    ap.add_argument("--to", help="with --update: the name of the new version (default: --name with its vNN bumped)")
    ap.add_argument("--generation", type=int,
                    help="the project-lease generation printed by `session.py claim` (default: read from the project's "
                         "lease at start); every lease re-check passes it")
    ap.add_argument("--lease-every", type=int, default=10, metavar="N",
                    help="re-verify the Premiere lease every N mutations and before every batch import (default 10); "
                         "a failed check stops the build with exit 7 and nothing further is sent")
    ap.add_argument("--import-batch", type=int, default=8, metavar="N", help="files per import_media call (default 8)")
    ap.add_argument("--import-timeout", type=float, default=300.0, metavar="S",
                    help="seconds per import batch (default 300); a timeout reads back what arrived and stops with exit 4")
    ap.add_argument("--assume-lease", nargs="?", const=True, default=False, help=argparse.SUPPRESS)   # tests against a fake server only
    storage.add_override(ap)
    a = ap.parse_args(argv)
    try:
        if a.limiter_ceiling is not None:
            levels.db_to_limiter(a.limiter_ceiling)            # 0 .. -100 dB, else a usage error
        plan, fps, vids, auds = load_plan(a.plan, a.pkg, a.fps, a.project, a.gfx_bin)
        validate_plan(vids, auds, plan)
        if a.update:
            require_ids(vids, auds)
            target = a.to or bump_name(a.name)
        else:
            target = a.name
        vmap, vt, nv, amap, at, na = layout(vids, auds, fps)
        print(f"plan {a.plan}: {len(vids)} video items on {nv} tracks {vt}; {len(auds)} audio on {na} tracks {at}")
        if a.dry_run:
            for i, v in enumerate(vids):
                print(f"  V{vmap[i] + 1:<3} {picture_tier(v):10s} {v['t0']:8.3f}-{v['t1']:8.3f} {v['src']}")
            for i, x in enumerate(auds):
                print(f"  A{amap[i] + 1:<3} {audio_tier(x):10s} {x['t0']:8.3f}-{x['t1']:8.3f} {x['src']} {x.get('gain', 0)} dB")
            return 0
        if not (a.project and a.expect_project):
            raise BuildError("a live build needs --project and --expect-project")
        generation = a.generation if a.generation is not None else read_generation(a.project)
        if a.assume_lease:
            lease = assumed_lease(a.assume_lease)
        else:
            lease = lambda: check_lease(a.project, generation)
        if lease:
            lease()
        if a.pkg or any(v.get("still") for v in vids):     # imports graphics packages and writes stills
            storage.gate_or_exit(a.project, "import", override=a.storage_override)
        vids = extract_stills(vids, a.plan, a.media_root, a.stills_bin)
        log = Path(a.plan).resolve().parent / f"build_{target.replace(' ', '_')}.calls.jsonl"
        journal = Journal(journal_path(a.project, target))
        with prc.open_client(a.project, a.timeout, log=log) as client:
            connected, text = client.status(wait=15)
            if not connected:
                raise prc.ClientError(prc.NOT_CONNECTED, 5)
            b = Builder(client, plan, fps, vids, auds, a, journal=journal, lease=lease)
            report = (b.update if a.update else b.run)(vmap, vt, nv, amap, at, na)
        out = Path(a.report) if a.report else Path(a.plan).resolve().parent / f"build_{target.replace(' ', '_')}.json"
        out.write_text(json.dumps(report, indent=1) + "\n")
        print(json.dumps(report, indent=1))
        return 6 if report["readback_problems"] else 0
    except (BuildError, prc.ClientError) as e:
        print(f"native_build: {e}", file=sys.stderr)
        return e.code
    except (OSError, ValueError, KeyError, TypeError, IndexError) as e:
        print(f"native_build: plan or response error: {e!r}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
