#!/usr/bin/env python3
"""Creative Benchmark 001 edit list -> native Kdenlive/MLT project, one file per aspect ratio (direct construction).

Stdlib only (ffprobe for media sizes, `swift` once to measure text with the real system fonts).
  kdenlive_bench001.py EDIT.json OUT.kdenlive --variant h16x9|v9x16 --media-dir SOURCES [--gain-db 0] [--map-json OUT.json]

Structure (the audio part is written the way Kdenlive writes it, to avoid the Wave 02 GUI crash):
  MLT tracks: 0 black | audio tracks A1 (music), A2.. (sfx, first-fit) | video tracks V1.. (first-fit pools).
  Video tracks carry NO audio (hide="audio") and NO audio `mix` transitions or `volume` filters at all.
  Audio tracks hold one `volume` filter per clip (the only volume filter in the project) and the sequence-level
  `mix` transitions exist only for audio tracks. No `panner`/track-level volume is written.
  Video tracks are composited with sequence-level `qtblend` transitions; every move is a clip-level `qtblend` filter.
All animation is sampled from the edit list's easing curves into rect keyframes (linear between samples).
"""
import argparse, json, math, subprocess, sys, uuid, tempfile, os
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from kdenlive_project import prop, esc, tc, probe  # noqa: E402
import edit_v2 as V2  # noqa: E402  (v2 fields: beats, motion, counters, silence, helper plates)

EASE = {"linear": lambda u: u, "outSine": lambda u: math.sin(u * math.pi / 2),
        "inSine": lambda u: 1 - math.cos(u * math.pi / 2),
        "inOutSine": lambda u: -(math.cos(math.pi * u) - 1) / 2}


def kfv(ch, t, default):
    """value of keyframe channel [{t,v,ease}] at t; the ease on a key shapes the segment that ends at it."""
    if not ch: return default
    ch = sorted(ch, key=lambda k: k["t"])
    if t <= ch[0]["t"]: return ch[0]["v"]
    for a, b in zip(ch, ch[1:]):
        if t <= b["t"]:
            u = 1.0 if b["t"] == a["t"] else (t - a["t"]) / (b["t"] - a["t"])
            return a["v"] + (b["v"] - a["v"]) * EASE[b.get("ease", "linear")](u)
    return ch[-1]["v"]


def hexrgb(h):
    h = h.lstrip("#"); return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


# ---------------------------------------------------------------------------------------------- text metrics
SWIFT = r'''
import AppKit
let data = FileManager.default.contents(atPath: CommandLine.arguments[1])!
let items = try! JSONSerialization.jsonObject(with: data) as! [[String:Any]]
var out: [[String:Any]] = []
for it in items {
  let name = it["font"] as! String; let size = it["size"] as! Double
  var f = NSFont(name: name, size: size) ?? NSFont(name: "Helvetica", size: size)!
  var traits: NSFontTraitMask = []
  if (it["bold"] as! Bool) { traits.insert(.boldFontMask) }
  if (it["italic"] as! Bool) { traits.insert(.italicFontMask) }
  if !traits.isEmpty { f = NSFontManager.shared.convert(f, toHaveTrait: traits) }
  let kern = it["kern"] as! Double
  var w = 0.0
  for l in (it["text"] as! String).components(separatedBy: "\n") {
    let s = NSAttributedString(string: l, attributes: [.font: f, .kern: kern]); w = max(w, Double(s.size().width)) }
  out.append(["w": w, "lh": Double(f.ascender - f.descender + f.leading), "used": f.fontName, "asc": Double(f.ascender)])
}
print(String(data: try! JSONSerialization.data(withJSONObject: out), encoding: .utf8)!)
'''


def measure(items, cache):
    """items: [{font,size,bold,italic,kern,text}] -> metrics list (cached by content)."""
    keys = [json.dumps(i, sort_keys=True) for i in items]
    todo = [i for i, k in zip(items, keys) if k not in cache]
    if todo:
        with tempfile.TemporaryDirectory() as td:
            Path(td, "m.swift").write_text(SWIFT); Path(td, "in.json").write_text(json.dumps(todo))
            r = subprocess.run(["swift", str(Path(td, "m.swift")), str(Path(td, "in.json"))], capture_output=True, text=True)
            try:
                res = json.loads(r.stdout)
            except Exception:
                res = [{"w": len(i["text"]) * i["size"] * 0.56, "lh": i["size"] * 1.25, "used": "ESTIMATE", "asc": i["size"]} for i in todo]
        for i, m in zip(todo, res): cache[json.dumps(i, sort_keys=True)] = m
    return [cache[k] for k in keys]


# ---------------------------------------------------------------------------------------------- generator
def generate(edit, variant, media_dir, kver="26.08.3", mver="7.43.0", gain_db=0.0, report=None):
    v2 = edit.get("version", 1) >= 2
    if v2:
        V2.build_assets(edit, media_dir)
        fixes = V2.resolve_beats(edit, media_dir)
        if report is not None: report["beat_corrections"] = fixes
    v = edit["variants"]["v9x16"] if variant == "v9x16" else edit
    W = v.get("width", edit["width"]) if variant == "v9x16" else edit["width"]
    H = v.get("height", edit["height"]) if variant == "v9x16" else edit["height"]
    fps = edit["fps"]; F = lambda s: int(round(s * fps))
    total_f = F(edit["duration"])
    C = (W / 2, H / 2)
    media = {m["id"]: m for m in edit["media"]}
    seq_uuid = "{" + str(uuid.uuid4()) + "}"
    nid = [1]
    def newid(): nid[0] += 1; return nid[0]
    defs, bin_entries = [], []
    cls = []   # classification rows: id, kind, native|external, note

    # ---- bin producers for used media
    used = {c["media"] for c in v["clips"]} | {edit["music"]["media"]} | {s["media"] for s in edit["sfx"]}
    info = {}
    for mid in used:
        m = media[mid]; p = Path(media_dir) / m["file"]
        if not p.exists(): sys.exit(f"missing media {p}")
        a, vd, d = probe(p)
        iw = ih = None
        if m["kind"] != "audio":
            o = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                                "-of", "csv=p=0", str(p)], capture_output=True, text=True).stdout.strip().split(",")
            iw, ih = int(o[0]), int(o[1])
        k = newid(); kind = m["kind"]
        dur_f = F(d) if d and kind != "image" else 15000
        need = max([F(c.get("in", 0) + c["duration"]) for c in v["clips"] if c["media"] == mid] or [0])
        loops = kind == "video" and need > dur_f   # source shorter than the edit asks (tram: 5 s used for 7 s): loop it
        if loops: dur_f = need
        ctype = {"audio": 1, "image": 5}.get(kind, 3 if a else 2)
        info[mid] = dict(path=str(p.resolve()), bin=f"chain{k}", frames=dur_f, iw=iw, ih=ih, has_audio=a)
        body = [prop("length", dur_f), prop("eof", "loop" if loops else "pause"), prop("resource", info[mid]["path"]),
                prop("mlt_service", "qimage" if kind == "image" else "avformat-novalidate"), prop("seekable", 1),
                prop("kdenlive:clipname", Path(m["file"]).name), prop("kdenlive:id", k), prop("kdenlive:folderid", -1),
                prop("kdenlive:clip_type", ctype), prop("kdenlive:control_uuid", "{" + str(uuid.uuid4()) + "}"),
                prop("kdenlive:file_size", p.stat().st_size), prop("kdenlive:duration", tc(dur_f, fps)),
                prop("kdenlive:monitorPosition", 0)]
        if kind == "image": body += [prop("ttl", 1), prop("aspect_ratio", 1), prop("meta.media.progressive", 1)]
        else: body += [prop("audio_index", 1 if (kind == "audio" or a) else -1), prop("video_index", 0 if kind != "audio" else -1)]
        tag = "producer" if kind == "image" else "chain"
        defs.append(f'<{tag} id="{info[mid]["bin"]}" in="0" out="{dur_f - 1}">' + "".join(body) + f"</{tag}>")
        bin_entries.append(f'<entry in="0" out="{dur_f - 1}" producer="{info[mid]["bin"]}"/>')

    def color_producer(name, rgb, frames):
        k = newid(); pid = f"color{k}"
        defs.append(f'<producer id="{pid}" in="0" out="{frames - 1}">' + prop("length", frames) + prop("eof", "pause")
                    + prop("resource", "0x%02x%02x%02xff" % rgb) + prop("aspect_ratio", 1) + prop("mlt_service", "color")
                    + prop("kdenlive:clip_type", 4) + prop("kdenlive:id", k) + prop("kdenlive:folderid", -1)
                    + prop("kdenlive:clipname", name) + prop("kdenlive:duration", tc(frames, fps))
                    + prop("kdenlive:control_uuid", "{" + str(uuid.uuid4()) + "}") + prop("mlt_image_format", "rgba")
                    + "</producer>")
        bin_entries.append(f'<entry in="0" out="{frames - 1}" producer="{pid}"/>')
        return pid

    # ---- items to place on tracks
    items = []   # dict(pool, start, n, in_f, prod, filters, name, kind, tag)
    def add(pool, start_s, dur_s, prod, filters, name, kind, in_f=0, tag="", z=0):
        s = F(start_s); n = F(start_s + dur_s) - s
        items.append(dict(pool=pool, start=s, n=n, in_f=in_f, prod=prod, filters=filters, name=name, kind=kind, tag=tag, z=z))
        return items[-1]

    # ---- keyframed qtblend filter from a motion function
    def qtblend(fn, bps, wins, n, in_f, shutter=None, extra_props="", distort=0):
        """fn(t_sec) -> (cx, cy, w, h, opacity, rotation_deg). bps: breakpoint seconds; wins: [(a,b)] sampled every 2 frames."""
        frames = {0, n - 1} | {max(0, min(n - 1, F(b))) for b in bps}
        for a, b in wins:
            f = F(a)
            while f < F(b): frames.add(max(0, min(n - 1, f))); f += 2
            frames.add(max(0, min(n - 1, F(b))))
        rect, rot = [], []
        for f in sorted(frames):
            cx, cy, w, h, op, r = fn(f / fps)
            rect.append(f"{f}={round(cx - w / 2)} {round(cy - h / 2)} {round(w)} {round(h)} {op:.3f}")
            rot.append(f"{f}={r:.3f}")
        body = prop("kdenlive_id", "qtblend") + prop("rect", ";".join(rect)) + prop("rotation", ";".join(rot)) \
            + prop("rotate_center", 1) + prop("compositing", 0) + prop("distort", distort) + prop("kdenlive:kfrhidden", 0)
        if shutter:
            body += prop("shutter_angle", ";".join(f"{f}={a}" for f, a in shutter)) + prop("samples", 6)
        return f'<filter mlt_service="qtblend" in="{in_f}" out="{in_f + n - 1}">' + body + extra_props + "</filter>"

    def window_motion(dur, ent, ex):
        """returns (scale_mult(t), opacity(t), slide_y_px(t), breakpoints, windows) for entrance/exit."""
        bps, wins = [], []
        if ent: bps += [0, ent["duration"]]; wins.append((0, ent["duration"]))
        if ex: bps += [dur - ex["duration"], dur]; wins.append((dur - ex["duration"], dur))
        def sm(t):
            if ent and ent["type"] == "pop" and t < ent["duration"]:
                d = ent["duration"]; u = t / d
                return 0.85 + (1.08 - 0.85) * EASE["outSine"](u / 0.6) if u < 0.6 else 1.08 - 0.08 * ((u - 0.6) / 0.4)
            return 1.0
        def op(t):
            o = 1.0
            if ent:
                d = ent["duration"] if ent["type"] != "pop" else 0.1
                if t < d: o = min(o, t / d)
            if ex and t > dur - ex["duration"]: o = min(o, max(0.0, (dur - t) / ex["duration"]))
            return max(0.0, o)
        def sy(t):
            if ent and ent["type"] in ("slide_up", "slide_down") and t < ent["duration"]:
                d = ent["duration"]; k = (1 - EASE["outSine"](t / d)) * 0.06 * H
                return k if ent["type"] == "slide_up" else -k
            return 0.0
        return sm, op, sy, bps, wins

    # ---- media layers (photos, footage, plates, cards)
    def media_rect(mid, fit, s, px, py):
        i = info[mid]; k = max(W / i["iw"], H / i["ih"]) if fit == "cover" else min(W / i["iw"], H / i["ih"])
        return i["iw"] * k * s, i["ih"] * k * s, W / 2 + px * W, H / 2 + py * H

    clips = {c["id"]: c for c in v["clips"]}
    trans = {t["id"]: t for t in v["transitions"]}
    start_to = {t["to"]: t for t in v["transitions"]}
    end_from = {t["from"]: t for t in v["transitions"]}
    WHIP = 0.2

    def clip_motion(c, with_pop=True):
        kf = c.get("keyframes", {})
        def fn(t):
            s = kfv(kf.get("scale"), t, 1.0); px = kfv(kf.get("pan_x"), t, 0.0); py = kfv(kf.get("pan_y"), t, 0.0)
            w, h, cx, cy = media_rect(c["media"], c.get("fit", "cover"), s, px, py)
            return w, h, cx, cy
        bps = {k["t"] for ch in kf.values() for k in ch}
        wins = [(a["t"], b["t"]) for ch in kf.values() for a, b in zip(sorted(ch, key=lambda k: k["t"]), sorted(ch, key=lambda k: k["t"])[1:]) if b.get("ease", "linear") != "linear"]
        return fn, bps, wins

    shapes_h = {}
    for c in v["clips"]:
        mid = c["media"]; m = media[mid]; i = info[mid]
        dur = c["duration"]; n = F(c["start"] + dur) - F(c["start"]); in_f = F(c.get("in", 0))
        cid = c["id"]
        if c["id"].startswith("c_card_"):
            continue   # cards handled below
        fn, bps, wins = clip_motion(c)
        sm, op, sy, ebps, ewins = window_motion(dur, c.get("entrance"), None)
        shut = None
        extra = {}
        # transitions as opacity / position windows on the incoming and outgoing shots
        tin, tout = start_to.get(cid), end_from.get(cid)
        tin_dur = tin["duration"] if tin else 0; tout_dur = tout["duration"] if tout else 0
        offx = lambda t: 0.0
        tb, tw = [], []
        track = "V1"; pool = "base"
        # shot alternation V1/V2 so every join is a cross-track overlap
        if cid in ("c_tr_b",): pool = "second"
        if cid in ("c_tr_d",): pool = "mask"
        if m["kind"] == "image" and m.get("alpha"): pool = "B"   # scarf swoosh overlay
        if cid.startswith("c_intro_"): pool = "second"
        if v2 and c.get("role", "").startswith("texture"): pool = "T"
        mop = lambda t: 1.0
        if cid == "c_tr_b":   # x_scarf incoming crossfade 0.4 s; x_whip outgoing slide left
            d_in = start_to[cid]["duration"]; d_out = trans["x_whip"]["duration"]
            tb += [0, d_in, dur - d_out, dur]; tw += [(0, d_in), (dur - d_out, dur)]
            mop = lambda t: min(1.0, t / d_in)
            offx = lambda t: 0.0 if t < dur - d_out else -W * EASE["inSine"]((t - (dur - d_out)) / d_out)
            shut = [(0, 0), (F(dur - d_out) - 1, 0), (F(dur - d_out), 180), (F(dur), 180)]
        elif cid == "c_tr_c":  # x_whip incoming slides in from the right
            d_in = WHIP
            tb += [0, d_in]; tw += [(0, d_in)]
            offx = lambda t: 0.0 if t > d_in else W * (1 - EASE["outSine"](t / d_in))
            shut = [(0, 180), (F(d_in), 180), (F(d_in) + 1, 0)]
        elif cid == "c_tr_d":  # x_sun: fades over the plate for 0.6 s at its end (x_mask is the matte below)
            d_out = trans["x_sun"]["duration"]
            tb += [dur - d_out, dur]; tw += [(dur - d_out, dur)]
            mop = lambda t: 1.0 if t < dur - d_out else max(0.0, (dur - t) / d_out)
        def mfn(t, fn=fn, sm=sm, op=op, sy=sy, mop=mop, offx=offx):
            w, h, cx, cy = fn(t); m_ = sm(t)
            return cx + (offx(t) if True else 0), cy + sy(t), w * m_, h * m_, op(t) * mop(t), 0.0
        allb = set(bps) | set(ebps) | set(tb); allw = list(wins) + list(ewins) + tw
        needs = bool(c.get("keyframes")) or c.get("entrance") or cid in ("c_tr_b", "c_tr_c", "c_tr_d") or \
            (abs(i["iw"] / i["ih"] - W / H) > 1e-3 and c.get("fit") == "cover") or (m["kind"] == "image" and c.get("fit") == "contain" and abs(i["iw"] / i["ih"] - W / H) > 1e-3)
        flt = [qtblend(mfn, allb, allw, n, in_f, shut)] if (needs or m["kind"] == "image") else []
        it = add(pool, c["start"], dur, i["bin"], flt, cid, "clip", in_f=in_f, tag=c["id"])
        if cid == "c_tr_d": it["mask"] = trans["x_mask"]; it["mask_dur"] = trans["x_mask"]["duration"]
        if cid in ("c_tr_a", "c_tr_b", "c_tr_c", "c_tr_d", "c_close_plate", "c_act_street", "c_act_coast", "c_act_stairs"): pass

    # ---- map-anchored push (basemap scale 1.0 -> 1.08 about the frame centre)
    mapc = clips["c_map_base"]; msc = mapc["keyframes"]["scale"]
    map_t0, map_t1 = mapc["start"], mapc["start"] + mapc["duration"]
    def push(tabs):
        t = min(max(tabs - map_t0, 0), map_t1 - map_t0)
        return kfv(msc, t, 1.0)
    anchored = set(edit["maps"][0]["native_elements"]) - {"t_map_dist"}

    # ---- v2 transform of a full-frame or centred layer: anchor (map / closing plate push), camera, motion, rest rotation
    def anchor_fn(cid):
        """(scale, (tx, ty)) of the clip a layer is anchored to, at absolute time: scale about the frame centre, then pan_y."""
        c_ = clips[cid]; kf_ = c_.get("keyframes", {})
        def fn(tabs):
            t = min(max(tabs - c_["start"], 0), c_["duration"])
            return kfv(kf_.get("scale"), t, 1.0), (kfv(kf_.get("pan_x"), t, 0.0) * W, kfv(kf_.get("pan_y"), t, 0.0) * H)
        return fn

    def camera_fn(name):
        keys = (v.get("cameras") or edit.get("cameras", {}))[name]["keys"]
        def fn(tabs):
            return (V2.channel_value(keys, "scale", tabs) if False else _chv(keys, "scale", tabs), (_chv(keys, "x", tabs) * W, _chv(keys, "y", tabs) * H))
        return fn

    def _chv(keys, ch, t):
        pts = [k for k in keys if ch in k]
        if t <= pts[0]["t"]: return pts[0][ch]
        for a_, b_ in zip(pts, pts[1:]):
            if t <= b_["t"]:
                u = 1.0 if b_["t"] == a_["t"] else (t - a_["t"]) / (b_["t"] - a_["t"])
                return a_[ch] + (b_[ch] - a_[ch]) * EASE[b_.get("ease", "linear")](u)
        return pts[-1][ch]

    def xf(Q, motion, dur, anch=None, t_off=0.0, abs_start=0.0, shadow=False, rot0=0.0, alpha=1.0, rect_wh=None):
        """layer function: the point Q (frame px) of a layer follows anchor -> motion (dx dy rot scale opacity lift) about itself.
        rect_wh=None: the layer is full frame (titles, cut-outs); else a centred rect (w,h) at Q (cards)."""
        q = (Q[0] - C[0], Q[1] - C[1])
        def fn(tt):
            a = tt + t_off
            S, T = (1.0, (0.0, 0.0)) if anch is None else anch(abs_start + a)
            st = V2.motion_state(motion, a, dur) if motion else dict(V2.REST)
            sc = S * st["scale"]
            Qp = (C[0] + S * q[0] + T[0], C[1] + S * q[1] + T[1])
            off = (st["dx"] * W, st["dy"] * H)
            op = st["opacity"] * alpha
            if shadow:
                sx, sy, sa = V2.shadow_params(st["lift"]); off = (off[0] + sx, off[1] + sy); op = st["opacity"] * sa
            r = rot0 + st["rot"]; th = math.radians(r)
            rq = (q[0] * math.cos(th) - q[1] * math.sin(th), q[0] * math.sin(th) + q[1] * math.cos(th))
            if rect_wh is None:
                P = (Qp[0] + off[0] - sc * rq[0], Qp[1] + off[1] - sc * rq[1])
                return P[0], P[1], W * sc, H * sc, op, r
            return Qp[0] + off[0], Qp[1] + off[1], rect_wh[0] * sc, rect_wh[1] * sc, op, r
        return fn

    def mwins(motion, dur, cont=False):
        return motion_w(motion, dur) + ([(0, dur)] if cont else [])
    motion_w = V2.motion_windows

    if v2:
        cream = color_producer("polaroid cream", (0xFB, 0xF6, 0xEC), F(9))
        for c in v["clips"]:
            if not c["id"].startswith("c_card_"): continue
            mid = c["media"]; i = info[mid]; L = c["layout"]; fr = c["frame"]
            dur = c["duration"]; n = F(c["start"] + dur) - F(c["start"]); in_f = F(c.get("in", 0))
            b, bb = fr["border_px"], fr["bottom_border_px"]
            Hc = L["h"] * H; ph = Hc - b - bb; pw = ph * i["iw"] / i["ih"]; Wc = pw + 2 * b
            cx, cy = W / 2 + L["x"] * W, H / 2 + L["y"] * H
            rot = L["rot"]; th0 = math.radians(rot); off = (b - bb) / 2
            mo = c.get("motion"); lane = int(c.get("z", 0)) % 8
            cam = camera_fn(c["camera"]) if c.get("camera") else None
            def combo(S0=None):
                return None
            anch = (lambda tabs, cam=cam: cam(tabs)) if cam else None
            ffn_ = xf((cx, cy), mo, dur, anch, 0.0, c["start"], rot0=rot, rect_wh=(Wc, Hc))
            # photo centre is offset inside the frame, along the card's own (rotating) axis
            def pfn(tt, ffn_=ffn_, mo=mo, dur=dur, anch=anch, start=c["start"]):
                fcx, fcy, fw_, fh_, op_, r_ = ffn_(tt)
                S, T = (1.0, (0, 0)) if anch is None else anch(start + tt)
                st = V2.motion_state(mo, tt, dur) if mo else dict(V2.REST)
                sc = S * st["scale"]; th = math.radians(r_)
                return fcx - math.sin(th) * off * sc, fcy + math.cos(th) * off * sc, pw * sc, ph * sc, op_, r_
            shadow = ('<filter mlt_service="dropshadow">' + prop("kdenlive_id", "dropshadow") + prop("color", "#66000000")
                      + prop("radius", 6) + prop("x", 5) + prop("y", 7) + "</filter>")
            bp = V2.motion_breakpoints(mo, dur); wn = mwins(mo, dur, bool(cam))
            add(f"F{lane}", c["start"], dur, cream, [qtblend(ffn_, bp, wn, n, 0, distort=1), shadow], c["id"] + "/frame", "card-frame", tag=c["id"])
            add(f"P{lane}", c["start"], dur, i["bin"], [qtblend(pfn, bp, wn, n, in_f)], c["id"], "card-photo", in_f=in_f, tag=c["id"])
    else:
        # ---- polaroid cards: cream frame (color clip + drop shadow) under the photo/clip, same rotation
        cream = color_producer("polaroid cream", (0xFB, 0xF6, 0xEC), F(9))
        for c in v["clips"]:
            if not c["id"].startswith("c_card_"): continue
            mid = c["media"]; i = info[mid]; L = c["layout"]; fr = c["frame"]
            dur = c["duration"]; n = F(c["start"] + dur) - F(c["start"]); in_f = F(c.get("in", 0))
            b, bb = fr["border_px"], fr["bottom_border_px"]
            Hc = L["h"] * H; ph = Hc - b - bb; pw = ph * i["iw"] / i["ih"]; Wc = pw + 2 * b
            cx, cy = W / 2 + L["x"] * W, H / 2 + L["y"] * H
            rot = L["rot"]; th = math.radians(rot); off = (b - bb) / 2
            pcx, pcy = cx - math.sin(th) * off, cy + math.cos(th) * off
            sm, op, sy, ebps, ewins = window_motion(dur, c.get("entrance"), None)
            def ffn(t, sm=sm, op=op):
                m_ = sm(t); return cx, cy, Wc * m_, Hc * m_, op(t), rot
            def pfn(t, sm=sm, op=op):
                m_ = sm(t); return cx + (pcx - cx) * m_, cy + (pcy - cy) * m_, pw * m_, ph * m_, op(t), rot
            shadow = ('<filter mlt_service="dropshadow">' + prop("kdenlive_id", "dropshadow") + prop("color", "#66000000")
                      + prop("radius", 6) + prop("x", 5) + prop("y", 7) + "</filter>")
            add("A", c["start"], dur, cream, [qtblend(ffn, ebps, ewins, n, 0, distort=1), shadow], c["id"] + "/frame", "card-frame", tag=c["id"])
            add("B", c["start"], dur, i["bin"], [qtblend(pfn, ebps, ewins, n, in_f)], c["id"], "card-photo", in_f=in_f, tag=c["id"])

    # ---- titles (native kdenlivetitle), plates, counter
    mcache_path = Path(tempfile.gettempdir()) / "kdl_bench001_textmetrics.json"
    mcache = json.loads(mcache_path.read_text()) if mcache_path.exists() else {}
    def mreq(t):
        return dict(font=t["font"], size=float(t["size"]), bold=t.get("font_weight") == "bold",
                    italic=t.get("font_style") == "italic", kern=float(t.get("letter_spacing", 0)), text=t["text"])
    mets = measure([mreq(t) for t in v["titles"]], mcache)
    mcache_path.write_text(json.dumps(mcache))
    fonts_used = {}

    def title_xml(t, met, text, plate_on=True, text_on=True, plate_text_w=None):
        size = t["size"]; lines = text.count("\n") + 1
        tw = plate_text_w if plate_text_w is not None else met["w"]
        lh = met["lh"]; th_ = lh * lines
        cx = W / 2 + t["pos"]["x"] * W; cy = H / 2 + t["pos"]["y"] * H
        col = ",".join(str(x) for x in hexrgb(t["color"])) + ",255"
        items = []; z = 0
        if t.get("plate") and plate_on:
            p = t["plate"]; pad = p["padding_px"]; pwd = tw + 2 * pad; phh = th_ + 2 * pad
            if p.get("full_width"): pwd = W + 24
            px0, py0 = cx - pwd / 2, cy - phh / 2
            if p.get("shadow"):
                items.append(f'<item type="QGraphicsRectItem" z-index="{z}"><position x="{px0 + 7:.0f}" y="{py0 + 9:.0f}"><transform>1,0,0,0,1,0,0,0,1</transform></position>'
                             f'<content brushcolor="58,35,48,70" pencolor="0,0,0,0" penwidth="0" rect="0,0,{pwd:.0f},{phh:.0f}"></content></item>'); z += 1
            br = ",".join(str(x) for x in hexrgb(p["fill"])) + ",255"; pc = ",".join(str(x) for x in hexrgb(p["border"])) + ",255"
            items.append(f'<item type="QGraphicsRectItem" z-index="{z}"><position x="{px0:.0f}" y="{py0:.0f}"><transform>1,0,0,0,1,0,0,0,1</transform></position>'
                         f'<content brushcolor="{br}" pencolor="{pc}" penwidth="{p["border_px"]}" rect="0,0,{pwd:.0f},{phh:.0f}"></content></item>'); z += 1
        if text_on:
            bw = tw + 60
            items.append(f'<item type="QGraphicsTextItem" z-index="{z}"><position x="{cx - bw / 2:.0f}" y="{cy - th_ / 2 - 4:.0f}"><transform>1,0,0,0,1,0,0,0,1</transform></position>'
                         f'<content font="{esc(t["font"])}" font-pixel-size="{size}" font-italic="{1 if t.get("font_style") == "italic" else 0}" font-underline="0" '
                         f'letter-spacing="{t.get("letter_spacing", 0)}" line-spacing="0" shadow="0;#64000000;3;3;3" font-outline-color="0,0,0,255" font-outline="0" '
                         f'font-color="{col}" font-weight="{700 if t.get("font_weight") == "bold" else 400}" tab-width="80" box-width="{bw:.0f}" box-height="{th_ + 10:.0f}" alignment="4">'
                         f'{esc(text)}</content></item>')
        return (f'<kdenlivetitle LC_NUMERIC="C" width="{W}" height="{H}" out="{{OUT}}">' + "".join(items)
                + f'<startviewport rect="0,0,{W},{H}"/><endviewport rect="0,0,{W},{H}"/><background color="0,0,0,0"/></kdenlivetitle>'), (cx, cy)

    def title_producer(name, xml, n):
        k = newid(); pid = f"title{k}"
        defs.append(f'<producer id="{pid}" in="0" out="{n - 1}">' + prop("length", n) + prop("eof", "pause") + prop("resource", "")
                    + prop("meta.media.progressive", 1) + prop("aspect_ratio", 1) + prop("mlt_service", "kdenlivetitle")
                    + prop("kdenlive:duration", tc(n, fps)) + prop("kdenlive:clipname", name) + prop("kdenlive:customname", name)
                    + prop("xmldata", xml.replace("{OUT}", str(n - 1))) + prop("kdenlive:id", k) + prop("kdenlive:folderid", -1)
                    + prop("kdenlive:clip_type", 6) + prop("kdenlive:control_uuid", "{" + str(uuid.uuid4()) + "}")
                    + prop("force_reload", 0) + prop("transparency", 0) + "</producer>")
        bin_entries.append(f'<entry in="0" out="{n - 1}" producer="{pid}"/>')
        return pid

    def layer_fn(t, ctr, dur, start_abs, anchored_el, sm, op, sy):
        def fn(tt):
            s = push(start_abs + tt) if anchored_el else 1.0
            Q = (C[0] + s * (ctr[0] - C[0]), C[1] + s * (ctr[1] - C[1]))
            m_ = sm(tt)
            cx = Q[0] + m_ * (C[0] - Q[0]); cy = Q[1] + m_ * (C[1] - Q[1]) + sy(tt)
            return cx, cy, W * s * m_, H * s * m_, op(tt), 0.0
        return fn

    def shadow_xml(t, met, plate_text_w=None):
        """plate-shaped solid in the shadow colour (the lifting shadow is its own layer so its offset can be keyed)"""
        size = t["size"]; lines = t["text"].count("\n") + 1
        tw = plate_text_w if plate_text_w is not None else met["w"]
        th_ = met["lh"] * lines; pad = t["plate"]["padding_px"]
        pwd, phh = tw + 2 * pad, th_ + 2 * pad
        if t["plate"].get("full_width"): pwd = W + 24
        cx = W / 2 + t["pos"]["x"] * W; cy = H / 2 + t["pos"]["y"] * H
        xml = (f'<kdenlivetitle LC_NUMERIC="C" width="{W}" height="{H}" out="{{OUT}}"><item type="QGraphicsRectItem" z-index="0">'
               f'<position x="{cx - pwd / 2:.0f}" y="{cy - phh / 2:.0f}"><transform>1,0,0,0,1,0,0,0,1</transform></position>'
               f'<content brushcolor="58,35,48,255" pencolor="0,0,0,0" penwidth="0" rect="0,0,{pwd:.0f},{phh:.0f}"></content></item>'
               f'<startviewport rect="0,0,{W},{H}"/><endviewport rect="0,0,{W},{H}"/><background color="0,0,0,0"/></kdenlivetitle>')
        return xml, (cx, cy), (pwd, phh)

    marker_by_id = {s_["id"]: s_ for s_ in v["shapes"] if s_["kind"] == "ellipse"}
    plate_notes = []
    for t, met in zip(v["titles"], mets):
        if v2 and t.get("plate"):                       # safe area: a plated title spans at most 84 % of the frame width
            room = 0.84 * W - 2 * t["plate"]["padding_px"]
            if met["w"] > room:
                f_ = room / met["w"]
                plate_notes.append(f'{t["id"]}: font size {t["size"]} -> {int(t["size"] * f_)} (plate would be {met["w"] + 2 * t["plate"]["padding_px"]:.0f}px of {W}px)')
                t = {**t, "size": int(t["size"] * f_)}; met = {**met, "w": met["w"] * f_, "lh": met["lh"] * f_}
        if v2 and t.get("anchor"):                      # label plate beside its marker, never on it
            lines_ = t["text"].count("\n") + 1
            pw0 = met["w"] + 2 * t["plate"]["padding_px"]; ph0 = met["lh"] * lines_ + 2 * t["plate"]["padding_px"]
            pos, side = V2.place_label(t["anchor"], marker_by_id[t["anchor"]["marker"]], W, H, pw0, ph0)
            t = {**t, "pos": pos}; plate_notes.append(f'{t["id"]}: plate {pw0:.0f}x{ph0:.0f} placed {side} of {t["anchor"]["marker"]} ({pos})')
        fonts_used[t["font"]] = met["used"]
        dur = t["duration"]; n = F(t["start"] + dur) - F(t["start"])
        mo = t.get("motion") if v2 else None
        sm, op, sy, bps, wins = window_motion(dur, t.get("entrance"), t.get("exit"))
        anch = t["id"] in anchored or (v2 and t.get("anchored_to_map"))
        if v2 and t.get("pinned"): anch = False
        anchf = (lambda tabs: (push(tabs), (0.0, 0.0))) if anch else None
        if mo:
            bps = list(V2.motion_breakpoints(mo, dur)); wins = mwins(mo, dur, bool(anch))
            rest = mo.get("rest_rot", 0.0)
        if t.get("counter"):
            ctr = t["counter"]; cstart, cend = ctr["start"], ctr["end"]
            xml, c0 = title_xml(t, met, t["text"], plate_on=True, text_on=False)
            pid = title_producer(t["id"] + " (plate)", xml, n)
            if mo:
                sxml, _, _ = shadow_xml(t, met)
                add("S", t["start"], dur, title_producer(t["id"] + " (shadow)", sxml, n),
                    [qtblend(xf(c0, mo, dur, anchf, 0.0, t["start"], shadow=True, rot0=rest), bps, wins, n, 0)], t["id"] + "/shadow", "title", tag=t["id"])
                add("C", t["start"], dur, pid, [qtblend(xf(c0, mo, dur, anchf, 0.0, t["start"], rot0=rest), bps, wins, n, 0)],
                    t["id"] + "/plate", "title", tag=t["id"])
            else:
                add("C", t["start"], dur, pid, [qtblend(layer_fn(t, c0, dur, t["start"], False, sm, op, sy), bps, wins, n, 0)],
                    t["id"] + "/plate", "title", tag=t["id"])
            route_ = next((x for x in v["shapes"] if x["kind"] == "polyline"), None)
            if v2 and ctr.get("sync") and route_:
                rows = V2.counter_schedule(ctr, route_, fps, t["start"], t["start"] + dur)
            else:
                steps = 12; edges = [cstart + (cend - cstart) * j / steps for j in range(steps)] + [cend]
                rows = []
                for j in range(steps + 1):
                    u = j / steps; val = round(ctr["from"] + (ctr["to"] - ctr["from"]) * EASE["inOutSine"](u))
                    s0 = edges[j] if j < steps else cend; e0 = edges[j + 1] if j < steps else t["start"] + dur
                    rows.append((s0, e0, val))
            for j, (s0, e0, val) in enumerate(rows):
                txt = f'{val}{ctr["suffix"]}'
                if (not v2 or not ctr.get("sync")) and j == len(rows) - 1: txt = t["text"]
                nn = F(e0) - F(s0)
                if nn <= 0: continue
                tt = dict(t); tt["plate"] = None
                xml2, c2 = title_xml(tt, met, txt, plate_on=False, text_on=True, plate_text_w=met["w"])
                p2 = title_producer(f'{t["id"]} step {val}', xml2, nn)
                rel = s0 - t["start"]
                if mo:
                    fn2 = xf(c0, mo, dur, anchf, rel, t["start"], rot0=rest)
                    sbps = [b - rel for b in bps if 0 <= b - rel <= e0 - s0]
                    swins = [(max(a_, rel) - rel, min(b_, rel + (e0 - s0)) - rel) for a_, b_ in wins if b_ > rel and a_ < rel + (e0 - s0)]
                    add("C", s0, e0 - s0, p2, [qtblend(fn2, sbps, swins, nn, 0)], f'{t["id"]}/step{j}', "title", tag=t["id"])
                    continue
                def sfn(ttl, base=s0):
                    a = base - t["start"] + ttl
                    return W / 2, H / 2, W, H, (op(a) if a >= 0 else 0.0), 0.0
                sbps = [b - rel for b in bps if 0 <= b - rel <= e0 - s0]
                swins = [(max(a_, rel) - rel, min(b_, rel + (e0 - s0)) - rel) for a_, b_ in wins if b_ > rel and a_ < rel + (e0 - s0)]
                add("C", s0, e0 - s0, p2, [qtblend(sfn, sbps, swins, nn, 0)], f'{t["id"]}/step{j}', "title", tag=t["id"])
            continue
        if mo and t.get("plate"):
            xml, ctr_ = title_xml({**t, "plate": {**t["plate"], "shadow": False}}, met, t["text"])
            sxml, _, _ = shadow_xml(t, met)
            add("S", t["start"], dur, title_producer(t["id"] + " (shadow)", sxml, n),
                [qtblend(xf(ctr_, mo, dur, anchf, 0.0, t["start"], shadow=True, rot0=rest), bps, wins, n, 0)], t["id"] + "/shadow", "title", tag=t["id"])
            pid = title_producer(t["id"], xml, n)
            add("C", t["start"], dur, pid, [qtblend(xf(ctr_, mo, dur, anchf, 0.0, t["start"], rot0=rest), bps, wins, n, 0)], t["id"], "title", tag=t["id"])
            continue
        xml, ctr = title_xml(t, met, t["text"])
        pid = title_producer(t["id"], xml, n)
        add("C", t["start"], dur, pid, [qtblend(layer_fn(t, ctr, dur, t["start"], anch, sm, op, sy), bps, wins, n, 0)],
            t["id"], "title", tag=t["id"])

    # ---- shapes: route legs (color clip + qtblend rect/rotation) and markers (title ellipse items)
    route = [s for s in v["shapes"] if s["kind"] == "polyline"][0]
    pts = [(W / 2 + p[0] * W, H / 2 + p[1] * H) for p in route["points"]]
    # legs split at the duplicated vertex (the first repeated point)
    split = next(j for j in range(1, len(pts)) if pts[j] == pts[j - 1])
    legs = [(pts[0], pts[split - 1]), (pts[split], pts[-1])]
    lens = [math.dist(*lg) for lg in legs]; Ltot = sum(lens)
    d0, d1 = route["draw"]["start"], route["draw"]["end"]
    red = color_producer("route red", hexrgb(route["stroke"]), F(7) + 20)
    def prog(tabs):
        if v2: return V2.route_progress(route, tabs) * Ltot       # one definition shared with the counter and FableCut
        u = min(max((tabs - d0) / (d1 - d0), 0), 1); return EASE["inOutSine"](u) * Ltot
    cum = 0
    for li, (S0, E0) in enumerate(legs):
        Ll = lens[li]; th = math.atan2(E0[1] - S0[1], E0[0] - S0[0])
        ts = d0
        # time at which progress reaches the leg start
        def t_at(dist):
            lo, hi = d0, d1
            for _ in range(40):
                mid = (lo + hi) / 2
                if prog(mid) < dist: lo = mid
                else: hi = mid
            return hi
        t_start = d0 if li == 0 else t_at(cum); t_end = t_at(cum + Ll) if li == 0 else d1
        tail_end = route["start"] + route["duration"]
        cum_ = cum
        def lfn(tt, S0=S0, th=th, Ll=Ll, cum_=cum_, ts=t_start):
            tabs = ts + tt; s = push(tabs)
            Ls = min(max(prog(tabs) - cum_, 0.001), Ll)
            Sx = C[0] + s * (S0[0] - C[0]); Sy = C[1] + s * (S0[1] - C[1])
            L_ = Ls * s
            return Sx + L_ / 2 * math.cos(th), Sy + L_ / 2 * math.sin(th), L_, route["stroke_px"] * s, 1.0, math.degrees(th) % 360
        dur = tail_end - t_start; n = F(t_start + dur) - F(t_start)
        add("B", t_start, dur, red, [qtblend(lfn, [], [(0, dur)], n, 0, distort=1)], f'{route["id"]}/leg{li + 1}', "shape", tag=route["id"])
        cum += Ll
    for s in v["shapes"]:
        if s["kind"] != "ellipse": continue
        dur = s["duration"]; n = F(s["start"] + dur) - F(s["start"])
        sw, sh = s["size_px"]; cx = W / 2 + s["pos"]["x"] * W; cy = H / 2 + s["pos"]["y"] * H
        fill = ",".join(str(x) for x in hexrgb(s["fill"])) + ",255"; stc = ",".join(str(x) for x in hexrgb(s["stroke"])) + ",255"
        xml = (f'<kdenlivetitle LC_NUMERIC="C" width="{W}" height="{H}" out="{{OUT}}"><item type="QGraphicsEllipseItem" z-index="0">'
               f'<position x="{cx - sw / 2:.0f}" y="{cy - sh / 2:.0f}"><transform>1,0,0,0,1,0,0,0,1</transform></position>'
               f'<content brushcolor="{fill}" pencolor="{stc}" penwidth="{s["stroke_px"]}" rect="0,0,{sw},{sh}"></content></item>'
               f'<startviewport rect="0,0,{W},{H}"/><endviewport rect="0,0,{W},{H}"/><background color="0,0,0,0"/></kdenlivetitle>')
        pid = title_producer(s["id"], xml, n)
        sm, op, sy, bps, wins = window_motion(dur, s.get("entrance"), None)
        fn = layer_fn(s, (cx, cy), dur, s["start"], True, sm, op, sy)
        add("C", s["start"], dur, pid, [qtblend(fn, bps, wins + [(0, dur)], n, 0)], s["id"], "shape", tag=s["id"])

    # ---- v2 paper cut-outs (dunes, mist): flat ellipses glued to the transform of the clip they are anchored to
    for sh in (x for x in v["shapes"] if x.get("kind") == "cutout"):
        dur = sh["duration"]; n = F(sh["start"] + dur) - F(sh["start"])
        w_, h_ = sh["size_frac"]["w"] * W, sh["size_frac"]["h"] * H
        cx = W / 2 + sh["pos"]["x"] * W; cy = H / 2 + sh["pos"]["y"] * H
        rgb = ",".join(str(x_) for x_ in hexrgb(sh["fill"])) + ",255"
        xml = (f'<kdenlivetitle LC_NUMERIC="C" width="{W}" height="{H}" out="{{OUT}}"><item type="QGraphicsEllipseItem" z-index="0">'
               f'<position x="{cx - w_ / 2:.0f}" y="{cy - h_ / 2:.0f}"><transform>1,0,0,0,1,0,0,0,1</transform></position>'
               f'<content brushcolor="{rgb}" pencolor="0,0,0,0" penwidth="0" rect="0,0,{w_:.0f},{h_:.0f}"></content></item>'
               f'<startviewport rect="0,0,{W},{H}"/><endviewport rect="0,0,{W},{H}"/><background color="0,0,0,0"/></kdenlivetitle>')
        pid = title_producer(sh["id"], xml, n)
        mo = sh.get("motion")
        fn = xf((cx, cy), mo, dur, anchor_fn(sh["anchor_to"]), 0.0, sh["start"], alpha=sh.get("opacity", 1.0))
        add("A", sh["start"], dur, pid, [qtblend(fn, list(V2.motion_breakpoints(mo, dur)), [(0, dur)], n, 0)], sh["id"], "shape", tag=sh["id"])

    # ---- audio items
    music = edit["music"]; mi = info[music["media"]]
    dur_m = music["duration"]
    lv = [(0.0, music.get("gain_db", 0) + gain_db)]
    fo = music.get("fade_out", 0); fi = music.get("fade_in", 0)
    lvl = [(0.0, -60.0 if fi else music.get("gain_db", 0) + gain_db)]
    if fi: lvl.append((fi, music.get("gain_db", 0) + gain_db))
    lvl.append((dur_m - fo, music.get("gain_db", 0) + gain_db))
    if fo: lvl.append((dur_m, -60.0))
    else: lvl.append((dur_m, music.get("gain_db", 0) + gain_db))
    if v2 and (music.get("automation") or edit.get("silence")):
        base = music.get("gain_db", 0) + gain_db
        curve = V2.music_db_curve(edit)
        lvl = [(t, base + db) for t, db in curve]
        lvl.append((dur_m - fo, base + curve[-1][1]))
        lvl.append((dur_m, -60.0))
        fr = []                                       # (frame, dB); two keys on one frame (a hard return) become frame-1 / frame
        for t, d_ in lvl:
            f_ = F(t)
            if fr and fr[-1][0] >= f_: fr[-1] = (f_ - 1, fr[-1][1]) if fr[-1][0] == f_ else fr[-1]
            if fr and fr[-1][0] >= f_: fr.pop()
            fr.append((f_, d_))
        lvl = [(f_ / fps, d_) for f_, d_ in fr]
        if report is not None: report["music_level_curve_db"] = [(round(t, 3), round(d_, 2)) for t, d_ in lvl]
    mflt = ('<filter mlt_service="volume" in="0" out="%d">' % (F(dur_m) - 1) + prop("kdenlive_id", "volume")
            + prop("level", ";".join(f"{F(t)}={d:.2f}" for t, d in lvl)) + prop("kdenlive:collapsed", 0) + "</filter>")
    add("A1", music["start"], dur_m, mi["bin"], [mflt], music["id"], "music", in_f=F(music.get("in", 0)), tag=music["id"])
    for s in edit["sfx"]:
        si = info[s["media"]]
        f = ('<filter mlt_service="volume" in="%d" out="%d">' % (F(s["in"]), F(s["in"]) + F(s["start"] + s["duration"]) - F(s["start"]) - 1)
             + prop("kdenlive_id", "volume") + prop("level", f'{s["gain_db"] + gain_db:.2f}') + "</filter>")
        add("A", s["start"], s["duration"], si["bin"], [f], s["id"], "sfx", in_f=F(s["in"]), tag=s["id"])

    # ---- track allocation (first fit per pool; pool order = z-order bottom to top)
    audio_tracks, video_tracks = [], []   # each: dict(name, segs, kind)
    def first_fit(lst, prefix, it, tracks_list):
        for t in lst:
            if t["end"] <= it["start"]: t["end"] = it["start"] + it["n"]; t["segs"].append(it); return t
        t = dict(name=f"{prefix}{len(lst) + 1}", end=it["start"] + it["n"], segs=[it], mask=False); lst.append(t); return t

    pools = {}
    for p in ("A1", "A"): pools[p] = []
    VPOOLS = ["base", "second", "mask", "A"] + [f"{k}{i}" for i in range(8) for k in "FP"] + ["B", "S", "C", "T"]
    for p in VPOOLS: pools["v" + p] = []
    for it in sorted(items, key=lambda x: (x["start"], x["z"])):
        if it["pool"] == "A1": first_fit(pools["A1"], "A", it, None)
        elif it["pool"] == "A" and it["kind"] == "sfx": first_fit(pools["A"], "A", it, None)
        else: first_fit(pools["v" + it["pool"]], "V", it, None)
    a_tracks = pools["A1"] + pools["A"]
    for i, t in enumerate(a_tracks): t["name"] = f"A{i + 1}"
    v_tracks = []
    for p in VPOOLS: v_tracks += pools["v" + p]
    for i, t in enumerate(v_tracks): t["name"] = f"V{i + 1}"
    for t in a_tracks: t["audio"] = True
    for t in v_tracks: t["audio"] = False
    all_tracks = a_tracks + v_tracks        # MLT index = position + 1

    # ---- playlists / tractors
    pl_xml, tr_xml, seq_tracks = [], [], []
    pc = 0
    for idx, t in enumerate(all_tracks, start=1):
        names = []
        for pl in (0, 1):
            pname = f"playlist{pc}"; pc += 1
            body, cur = [], 0
            segs = sorted(t["segs"], key=lambda s: s["start"]) if pl == 0 else []
            for s in segs:
                if s["start"] > cur: body.append(f'<blank length="{s["start"] - cur}"/>')
                body.append(f'<entry in="{s["in_f"]}" out="{s["in_f"] + s["n"] - 1}" producer="{s["prod"]}">'
                            + prop("kdenlive:id", newid()) + prop("kdenlive:clipname", s["name"]) + "".join(s["filters"]) + "</entry>")
                cur = s["start"] + s["n"]
            pl_xml.append(f'<playlist id="{pname}">' + (prop("kdenlive:audio_track", 1) if t["audio"] else "") + "".join(body) + "</playlist>")
            names.append(pname)
        extra_tr = ""
        # matte reveal: the incoming clip's track gets a second playlist holding the provided matte plate
        masked = [s for s in t["segs"] if s.get("mask")]
        if masked:
            s = masked[0]; mk = s["mask"]; mm = media[mk["mask"]]
            mmid = mk["mask"]
            if mmid not in info:
                p = Path(media_dir) / mm["file"]; k = newid()
                info[mmid] = dict(path=str(p.resolve()), bin=f"chain{k}")
                defs.append(f'<producer id="chain{k}" in="0" out="{F(5) - 1}">' + prop("length", F(5)) + prop("eof", "pause")
                            + prop("resource", str(p.resolve())) + prop("mlt_service", "qimage") + prop("kdenlive:clipname", p.name)
                            + prop("kdenlive:id", k) + prop("kdenlive:folderid", -1) + prop("kdenlive:clip_type", 5)
                            + prop("kdenlive:control_uuid", "{" + str(uuid.uuid4()) + "}") + prop("ttl", 1) + prop("aspect_ratio", 1)
                            + prop("meta.media.progressive", 1) + "</producer>")
                bin_entries.append(f'<entry in="0" out="{F(5) - 1}" producer="chain{k}"/>')
            mdur = F(s["start"] / fps + mk["duration"]) - F(s["start"] / fps)
            sc = mk["mask_keyframes"]["scale"]
            def mfn(tt, sc=sc):
                k_ = kfv(sc, tt, 1.0); return W / 2, H / 2, 1920 * k_, 1080 * k_, 1.0, 0.0
            mflt = (qtblend(mfn, [0, mk["duration"]], [(0, mk["duration"])], mdur, 0)
                    .replace("</filter>", "</filter>"))
            colorkey = ('<filter mlt_service="avfilter.colorkey">' + prop("av.color", "black") + prop("av.similarity", 0.3)
                        + prop("av.blend", 0.05) + "</filter>")
            if mk.get("mask_mode") == "alpha": colorkey = ""      # alpha matte plate: nothing to key, hard paper-cut edge
            pl_xml[-1] = (f'<playlist id="{names[1]}">' + (f'<blank length="{s["start"]}"/>' if s["start"] else "")
                          + f'<entry in="0" out="{mdur - 1}" producer="{info[mmid]["bin"]}">' + prop("kdenlive:id", newid())
                          + prop("kdenlive:clipname", mk["id"] + " (matte plate)") + colorkey + mflt + "</entry></playlist>")
            extra_tr = (f'<transition mlt_service="qtblend" in="{s["start"]}" out="{s["start"] + mdur - 1}" a_track="0" b_track="1">'
                        + prop("compositing", 6) + prop("distort", 0) + prop("rotate_center", 0) + prop("kdenlive_id", "qtblend")
                        + prop("kdenlive:mask_reveal", mk["id"]) + "</transition>")
        hide = ' hide="video"' if t["audio"] else ' hide="audio"'
        tid = f"tractor_{t['name']}"
        tr_xml.append(f'<tractor id="{tid}" in="0" out="{total_f - 1}">' + prop("kdenlive:trackheight", 67) + prop("kdenlive:timeline_active", 1)
                      + prop("kdenlive:collapsed", 0) + prop("kdenlive:track_name", t["name"])
                      + (prop("kdenlive:audio_track", 1) if t["audio"] else "")
                      + "".join(f'<track producer="{x}"{hide}/>' for x in names) + extra_tr + "</tractor>")
        seq_tracks.append(f'<track producer="{tid}"/>')
    seq_trans = []
    for idx, t in enumerate(all_tracks, start=1):
        if t["audio"]:
            seq_trans.append(f'<transition mlt_service="mix" a_track="0" b_track="{idx}" always_active="1" sum="1">'
                             + prop("internal_added", 237) + prop("kdenlive_id", "mix") + "</transition>")
        else:
            seq_trans.append(f'<transition mlt_service="qtblend" a_track="0" b_track="{idx}" in="0" out="{total_f - 1}">'
                             + prop("compositing", 0) + prop("distort", 0) + prop("rotate_center", 0)
                             + prop("internal_added", 237) + prop("kdenlive_id", "qtblend") + "</transition>")
    black = (f'<producer id="producer_black" in="0" out="{total_f - 1}">' + prop("length", total_f + 1) + prop("eof", "pause")
             + prop("resource", "black") + prop("aspect_ratio", 1) + prop("mlt_service", "color") + prop("kdenlive:playlistid", "black_track")
             + prop("mlt_image_format", "rgba") + prop("set.test_audio", 0) + "</producer>")
    first_video = len(a_tracks) + 1
    seq = (f'<tractor id="{seq_uuid}" in="0" out="{total_f - 1}">' + prop("kdenlive:uuid", seq_uuid)
           + prop("kdenlive:clipname", edit.get("name", "Sequence 1")) + prop("kdenlive:duration", tc(total_f, fps))
           + prop("kdenlive:maxduration", total_f) + prop("kdenlive:producer_type", 17) + prop("kdenlive:control_uuid", seq_uuid)
           + prop("kdenlive:id", newid()) + prop("kdenlive:folderid", 2) + prop("kdenlive:sequenceproperties.hasAudio", 1)
           + prop("kdenlive:sequenceproperties.hasVideo", 1) + prop("kdenlive:sequenceproperties.tracksCount", len(all_tracks))
           + prop("kdenlive:sequenceproperties.verticalzoom", 1) + prop("kdenlive:sequenceproperties.zonein", 0)
           + prop("kdenlive:sequenceproperties.zoneout", total_f) + prop("kdenlive:sequenceproperties.zoom", 8)
           + prop("kdenlive:sequenceproperties.position", 0) + prop("kdenlive:sequenceproperties.scrollPos", 0)
           + prop("kdenlive:sequenceproperties.groups", "[]") + prop("kdenlive:sequenceproperties.activeTrack", first_video)
           + '<track producer="producer_black"/>' + "".join(seq_tracks) + "".join(seq_trans) + "</tractor>")
    ptr = (f'<tractor id="tractor_project" in="0" out="{total_f - 1}">' + prop("kdenlive:projectTractor", 1)
           + f'<track in="0" out="{total_f - 1}" producer="{seq_uuid}"/></tractor>')
    pname = "vertical_hd_30" if variant == "v9x16" else "atsc_1080p_30"
    binpl = ('<playlist id="main_bin">' + prop("kdenlive:folder.-1.2", "Sequences") + prop("kdenlive:sequenceFolder", 2)
             + prop("kdenlive:docproperties.version", "1.1") + prop("kdenlive:docproperties.kdenliveversion", kver)
             + prop("kdenlive:docproperties.uuid", seq_uuid) + prop("kdenlive:docproperties.documentid", str(int(uuid.uuid4().int % 10**13)))
             + prop("kdenlive:docproperties.opensequences", seq_uuid) + prop("kdenlive:docproperties.activetimeline", seq_uuid)
             + prop("kdenlive:docproperties.enableTimelineZone", 0) + prop("kdenlive:docproperties.enableexternalproxy", 0)
             + prop("kdenlive:docproperties.audioChannels", 2) + prop("kdenlive:docproperties.previewextension", "")
             + prop("kdenlive:docproperties.profile", pname) + prop("kdenlive:docproperties.documentnotes", "")
             + prop("kdenlive:docproperties.generateproxy", 0) + prop("kdenlive:docproperties.generateimageproxy", 0)
             + prop("kdenlive:docproperties.sessionid", str(uuid.uuid4())) + prop("xml_retain", 1)
             + f'<entry in="0" out="{total_f - 1}" producer="{seq_uuid}"/>' + "".join(bin_entries) + "</playlist>")
    g = math.gcd(W, H)
    profile = (f'<profile description="{"Vertical HD" if variant == "v9x16" else "HD 1080p"} 30 fps" width="{W}" height="{H}" progressive="1" '
               f'sample_aspect_num="1" sample_aspect_den="1" display_aspect_num="{W // g}" display_aspect_den="{H // g}" '
               f'frame_rate_num="{fps}" frame_rate_den="1" colorspace="709"/>')
    doc = ('<?xml version="1.0" encoding="utf-8"?>\n'
           f'<mlt LC_NUMERIC="C" version="{mver}" title="{esc(edit.get("name", "project"))} ({variant})" producer="tractor_project">\n'
           + "\n".join([profile, black] + defs + pl_xml + tr_xml + [seq, binpl, ptr]) + "\n</mlt>\n")
    if report is not None:
        report["notes"] = plate_notes
        report.update(dict(variant=variant, tracks=dict(audio=[t["name"] for t in a_tracks], video=[t["name"] for t in v_tracks]),
                           fonts=fonts_used, items=[dict(name=i["name"], kind=i["kind"], tag=i["tag"], start=i["start"], n=i["n"]) for i in items]))
    return doc


def subject_in_crop(edit, media_dir):
    """QA: per follow_subject shot, fraction of frames whose ground-truth bbox is fully inside the 9:16 crop, using the
    same keyframes the generator wrote (media scaled to the crop height; rect x = W/2 + pan*W - w/2)."""
    v = edit["variants"]["v9x16"]; W, H = v["width"], v["height"]; out = {}
    for c in v["clips"]:
        if "reframe" not in c: continue
        tr = json.loads((Path(media_dir) / c["subject_track"]).read_text())
        k = H / tr["height"]; w = 1920 * k; pan = c["keyframes"]["pan_x"]
        inside = tot = 0
        for fr in range(int(round(c["duration"] * 30))):
            t = fr / 30; f0 = int(round((c["in"] + t) * 30))
            bb = next((b for b in tr["track"] if b["frame"] == f0), None)
            if not bb: continue
            x0 = W / 2 + kfv(pan, t, 0) * W - w / 2
            l, r = x0 + bb["x"] * k, x0 + (bb["x"] + bb["w"]) * k
            tot += 1; inside += (l >= 0 and r <= W)
        out[c["id"]] = dict(ratio=round(inside / tot, 4), frames=tot, pan_keyframes=len(pan))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("edit"); ap.add_argument("out")
    ap.add_argument("--variant", choices=["h16x9", "v9x16"], required=True)
    ap.add_argument("--media-dir", required=True)
    ap.add_argument("--gain-db", type=float, default=0.0)
    ap.add_argument("--map-json")
    a = ap.parse_args()
    edit = json.loads(Path(a.edit).read_text()); rep = {}
    doc = generate(edit, a.variant, a.media_dir, gain_db=a.gain_db, report=rep)
    Path(a.out).write_text(doc, encoding="utf-8")
    if a.variant == "v9x16": rep["subject_in_crop"] = subject_in_crop(edit, a.media_dir)
    if a.map_json: Path(a.map_json).write_text(json.dumps(rep, indent=1))
    print(f"wrote {a.out} ({len(doc)} bytes); video tracks {len(rep['tracks']['video'])}, audio tracks {len(rep['tracks']['audio'])}")


if __name__ == "__main__":
    main()
