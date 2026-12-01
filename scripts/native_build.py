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

Exit codes: 0 built and read back clean, 1 usage or plan error, 2 refused or a tool failed, 3 connector not
configured, 4 Premiere timeout, 5 server/panel failure, 6 built but the readback found problems, 7 lease or
project check failed.
"""
import argparse
import hashlib
import json
import os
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
    crop = {"l": ox * ax, "r": ox * (1 - ax), "t": oy * ay, "b": oy * (1 - ay)}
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
                             role=g.get("role"),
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


def check_lease(project):
    """The build mutates Premiere: this session must hold the Premiere lease."""
    r = subprocess.run([sys.executable, str(Path(__file__).resolve().parent / "session.py"), "check",
                        "--project", str(project), "--premiere"], capture_output=True, text=True)
    if r.returncode != 0:
        raise BuildError("this session does not hold the Premiere lease (`session.py check --premiere`): "
                         + (r.stdout + r.stderr).strip()[-400:], 7)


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


class Builder:
    def __init__(self, client, plan, fps, vids, auds, args):
        self.s, self.plan, self.fps, self.vids, self.auds, self.a = client, plan, fps, vids, auds, args
        self.nodes, self.dims, self.bins = {}, {}, set()

    def call(self, tool, **kw):
        return self.s.call_json(tool, **kw)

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
                try:
                    self.call("create_bin", name=leaf, parentBinPath="/".join(parts[:k - 1]))
                except prc.ClientError as e:
                    if e.code != 2:                # a tool error is reported by the import that follows
                        raise
            self.bins.add(sub)

    def node(self, src, path=None, bin_path=None):
        if src in self.nodes:
            return self.nodes[src]
        def find():
            return [h for h in self.call("find_project_items", query=src) if h["name"] == src and h.get("type") != "bin"]
        hits = find()
        if not hits and path:
            target = bin_path or self.a.gfx_bin
            self.ensure_bin(target)
            self.call("import_media", filePaths=[path], targetBinPath=target)
            hits = find()
        if not hits:
            raise BuildError(f"project item not found: {src}", 2)
        if len(hits) > 1:
            raise BuildError(f"{len(hits)} project items are named {src!r}: rename or remove the duplicates so the "
                             "plan names one item", 2)
        self.nodes[src] = hits[0]["nodeId"]
        return self.nodes[src]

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

    def transform(self, v, cid):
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
        values = dict(LOOKS.get(v.get("look"), {}), **(v.get("lumetri") or {}))
        if v.get("look") and v["look"] not in LOOKS:
            raise BuildError(f"{v['src']}: unknown look {v['look']!r} (known: {', '.join(LOOKS)})")
        if values:
            unknown = sorted(set(values) - set(LUMETRI))
            if unknown:
                raise BuildError(f"{v['src']}: unknown Lumetri properties {unknown} (known: {', '.join(LUMETRI)})")
            self.call("apply_effect", clipId=cid, effectName="Lumetri Color")
            for k, val in values.items():
                self.call("set_effect_property", clipId=cid, effect="Lumetri Color", property=LUMETRI[k], value=val)

    def run(self, vmap, vt, nv, amap, at, na):
        a, s = self.a, self.s
        check_open_project(self.call, a.expect_project, a.project)
        if any(q["name"] == a.name for q in self.call("get_sequences")):
            raise BuildError(f"sequence {a.name!r} exists: bump the version instead", 1)
        W, H = self.plan["size"]
        self.call("create_sequence", name=a.name, width=W, height=H, fps=self.fps)
        if a.bin:
            leaf = a.bin.rstrip("/").split("/")[-1]
            seqs = [h for h in self.call("find_project_items", query=a.name, type="sequence") if h["name"] == a.name]
            dest = [h for h in self.call("find_project_items", query=leaf, type="bin") if h["name"] == leaf]
            if seqs and dest:
                self.call("move_project_item", nodeId=seqs[0]["nodeId"], targetBinPath=a.bin)
            else:
                print(f"NOTE: bin {a.bin!r} not found; the sequence stays where Premiere created it")
        cur = [q for q in self.call("get_sequences") if q["name"] == a.name][0]
        # every track, clip and readback call acts on the active sequence: make it the new one, and check
        self.call("set_active_sequence", sequence=cur.get("id") or a.name)
        active = self.call("get_active_sequence") or {}
        if active.get("name") != a.name:
            raise BuildError(f"the active sequence is {active.get('name')!r}, not the new {a.name!r}: stop", 2)
        if nv > cur["videoTracks"] or na > cur["audioTracks"]:
            self.call("add_tracks", videoTracks=max(0, nv - cur["videoTracks"]), audioTracks=max(0, na - cur["audioTracks"]))
        names = dict(DEFAULT_TRACK_NAMES, **(self.plan.get("track_names") or {}))
        for kind, tiers in (("video", vt), ("audio", at)):
            for tier, (first, n) in tiers.items():
                for k in range(n):
                    try:
                        self.call("rename_track", trackType=kind, trackIndex=first + k,
                                  name=track_name(names.get(tier, tier.upper()) + (f" {k + 1}" if n > 1 else "")))
                    except prc.ClientError as e:
                        print(f"NOTE: rename_track: {e}")
        placed, removed, limited = [], 0, 0
        for i, v in enumerate(self.vids):
            dur = v["t1"] - v["t0"]
            sin = float(v.get("sourceIn") or 0.0)
            sout = v.get("sourceOut") if v["kind"] in ("clip", "mov") and v.get("sourceOut") else sin + dur
            r = self.call("overwrite_clip", nodeId=self.node(v["src"], v.get("path"), v.get("bin")), trackType="video",
                          trackIndex=vmap[i], sourceIn=sin, sourceOut=sout, time=v["t0"])
            cid = [p for p in r["placed"] if p["trackType"] == "video"][0]["clipId"]
            removed += self.only(r["placed"], "video", cid)
            placed.append((v, cid, vmap[i]))
            self.transform(v, cid)
        # Locked tracks do not block linked media, they only redirect it to the next unlocked track. Lock picture
        # anyway (so nothing is overwritten), and remove whatever the overwrite brings along.
        for i in range(nv):
            self.call("set_track_locked", trackType="video", trackIndex=i, locked=True)
        try:
            for i, x in enumerate(self.auds):
                ain = float(x.get("sourceIn") or 0.0)
                r = self.call("overwrite_clip", nodeId=self.node(x["src"], x.get("path")), trackType="audio",
                              trackIndex=amap[i], sourceIn=ain, sourceOut=x.get("sourceOut") or ain + x["t1"] - x["t0"],
                              time=x["t0"])
                cid = [p for p in r["placed"] if p["trackType"] == "audio"][0]["clipId"]
                removed += self.only(r["placed"], "audio", cid)
                placed.append((x, cid, amap[i]))
                if x.get("gain"):
                    self.call("set_clip_volume", clipId=cid, volumeDb=x["gain"])
                if x.get("fin") or x.get("fout"):
                    self.call("fade_clip_volume", clipId=cid, fadeIn=x.get("fin") or 0, fadeOut=x.get("fout") or 0,
                              **({"volumeDb": x["gain"]} if x.get("gain") else {}))
                for dt, db in x.get("env") or []:
                    self.call("set_clip_volume", clipId=cid, volumeDb=db, time=snap(x["t0"] + dt, self.fps))
                if a.limiter_ceiling is not None:
                    # safety ceiling only; Maximum Amplitude is normalised (1.0 = 0 dB, linear in dB to 0 = -100 dB)
                    self.call("apply_effect", clipId=cid, effectName="Hard Limiter")
                    self.call("set_effect_property", clipId=cid, effect="Hard Limiter", property=levels.MAX_AMPLITUDE_INDEX,
                              value=round(levels.db_to_limiter(a.limiter_ceiling), 4))
                    self.call("set_effect_property", clipId=cid, effect="Hard Limiter",
                              property=levels.LIMIT_TRUE_PEAK_INDEX, value=1)
                    limited += 1
        finally:
            for i in range(nv):
                self.call("set_track_locked", trackType="video", trackIndex=i, locked=False)
        if self.plan.get("markers"):
            self.call("add_markers", markers=normalise_markers(self.plan["markers"]))
        clips = self.call("get_timeline_clips", trackType="all")["clips"]
        problems = readback(placed, clips, len(self.vids), len(self.auds), self.fps)
        if a.remove_empty_tracks and not problems:
            self.call("remove_empty_tracks", checkpoint=False)
        if a.save and not problems:
            self.call("save_project")
        return dict(sequence=a.name, plan=str(a.plan), packages=[str(p) for p in a.pkg],
                    built_at=time.strftime("%Y-%m-%dT%H:%M:%S"), video_items=len(self.vids), audio_items=len(self.auds),
                    video_tracks=nv, audio_tracks=na, linked_halves_removed=removed,
                    limiter_ceiling_db=a.limiter_ceiling, limited_audio_clips=limited, readback_problems=problems,
                    saved=bool(a.save and not problems))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--plan", required=True)
    ap.add_argument("--name", required=True, help="new sequence name; an existing name is refused (bump the version)")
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
    ap.add_argument("--assume-lease", action="store_true", help=argparse.SUPPRESS)   # tests against a fake server only
    storage.add_override(ap)
    a = ap.parse_args(argv)
    try:
        if a.limiter_ceiling is not None:
            levels.db_to_limiter(a.limiter_ceiling)            # 0 .. -100 dB, else a usage error
        plan, fps, vids, auds = load_plan(a.plan, a.pkg, a.fps, a.project, a.gfx_bin)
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
        if not a.assume_lease:
            check_lease(a.project)
        if a.pkg or any(v.get("still") for v in vids):     # imports graphics packages and writes stills
            storage.gate_or_exit(a.project, "import", override=a.storage_override)
        vids = extract_stills(vids, a.plan, a.media_root, a.stills_bin)
        log = Path(a.plan).resolve().parent / f"build_{a.name.replace(' ', '_')}.calls.jsonl"
        with prc.open_client(a.project, a.timeout, log=log) as client:
            connected, text = client.status(wait=15)
            if not connected:
                raise prc.ClientError(prc.NOT_CONNECTED, 5)
            report = Builder(client, plan, fps, vids, auds, a).run(vmap, vt, nv, amap, at, na)
        out = Path(a.report) if a.report else Path(a.plan).resolve().parent / f"build_{a.name.replace(' ', '_')}.json"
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
