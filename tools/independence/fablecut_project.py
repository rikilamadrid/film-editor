#!/usr/bin/env python3
"""Neutral edit list (JSON) -> FableCut project.json, written in ONE file write.

stdlib only. ffprobe (optional) is used to fill media duration/size and to check
that each clip's source window fits inside its media.

  fablecut_project.py EDIT.json --media-dir DIR_WITH_MEDIA -o project.json [--revision N]

Mapping notes (FableCut 1.23.x, see its CLAUDE.md "project.json schema"):
  transition   -> clip B transitionIn + clip A transitionOut (type fade, curve power), clips overlap
  pan_x/pan_y  -> props.x/y in px (fraction * frame size); same-time x,y keys = a position key
  music fades  -> keyframes.volume; duck -> keyframes.duck (dB, clip-local seconds)
  titles       -> kind:text clip, entrance/exit -> transitionIn/transitionOut
"""
import argparse, json, math, os, subprocess, sys

TRANS = {"crossfade": "fade", "fade": "fade", "slide_up": "slide-up", "slide_down": "slide-down",
         "slide_left": "slide-left", "slide_right": "slide-right", "wipe": "wipe", "zoom": "zoom"}


def probe(path):
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                              "format=duration:stream=codec_type,codec_name,width,height,r_frame_rate,channels,sample_rate",
                              "-of", "json", path], capture_output=True, text=True, check=True).stdout
        d = json.loads(out)
    except Exception:
        return {}
    info = {"duration": float(d.get("format", {}).get("duration", 0) or 0)}
    for s in d.get("streams", []):
        if s["codec_type"] == "video" and "width" not in info:
            info.update(width=s["width"], height=s["height"], codec=s["codec_name"])
            n, _, m = s.get("r_frame_rate", "0/1").partition("/")
            if m and float(m): info["fps"] = round(float(n) / float(m), 3)
        elif s["codec_type"] == "audio" and "audioCodec" not in info:
            info.update(audioCodec=s["codec_name"], audioChannels=s.get("channels"), sampleRate=int(s.get("sample_rate", 0) or 0))
    return info


def kf(frames, scale=1.0):
    out = []
    for k in frames:
        e = {"t": round(k["t"], 4), "v": round(k["v"] * scale, 4)}
        if k.get("ease"): e["ease"] = k["ease"]
        out.append(e)
    return out


def build(edit, media_dir, revision):
    W, H = edit["width"], edit["height"]
    media, info = [], {}
    for m in edit["media"]:
        p = os.path.join(media_dir, m["file"]) if media_dir else m["file"]
        i = probe(p) if os.path.exists(p) else {}
        info[m["id"]] = i
        e = {"id": "m_" + m["id"], "name": m["file"], "kind": m["kind"], "src": "/media/" + m["file"]}
        if m["kind"] != "image" and i.get("duration"): e["duration"] = round(i["duration"], 3)
        e.update({k: v for k, v in i.items() if k != "duration" and not (m["kind"] == "image" and k in ("fps", "codec"))})
        media.append(e)
    clips = {}
    order = []

    def add(c):
        clips[c["id"]] = c
        order.append(c["id"])

    for c in edit["clips"]:
        m = next(x for x in edit["media"] if x["id"] == c["media"])
        i = info[c["media"]]
        if m["kind"] == "video" and i.get("duration") and c.get("in", 0) + c["duration"] > i["duration"] + 1e-6:
            sys.exit(f"clip {c['id']}: source window exceeds media duration {i['duration']}")
        props = {"fit": c.get("fit", "contain")}
        if m["kind"] == "video" and not c.get("audio", True): props["volume"] = 0
        o = {"id": c["id"], "mediaId": "m_" + c["media"], "kind": m["kind"], "track": c["track"],
             "start": c["start"], "in": c.get("in", 0), "duration": c["duration"], "name": c["id"], "props": props}
        k = c.get("keyframes", {})
        keys = {}
        if "scale" in k: keys["scale"] = kf(k["scale"])
        if "pan_x" in k: keys["x"] = kf(k["pan_x"], W)
        if "pan_y" in k: keys["y"] = kf(k["pan_y"], H)
        if keys: o["keyframes"] = keys
        add(o)
    for t in edit.get("titles", []):
        p = {"text": t["text"], "font": t.get("font", "Inter"), "fontSize": t.get("size", 96), "color": t.get("color", "#ffffff"),
             "x": round(t.get("pos", {}).get("x", 0) * W), "y": round(t.get("pos", {}).get("y", 0) * H)}
        o = {"id": t["id"], "mediaId": None, "kind": "text", "track": t["track"], "start": t["start"], "in": 0,
             "duration": t["duration"], "name": t["id"], "props": p}
        if t.get("entrance"): o["transitionIn"] = {"type": TRANS[t["entrance"]["type"]], "duration": t["entrance"]["duration"]}
        if t.get("exit"): o["transitionOut"] = {"type": TRANS[t["exit"]["type"]], "duration": t["exit"]["duration"]}
        add(o)
    for x in edit.get("transitions", []):
        a, b = clips[x["from"]], clips[x["to"]]
        overlap = a["start"] + a["duration"] - b["start"]
        if a["track"] != b["track"] or abs(overlap - x["duration"]) > 1e-6:
            sys.exit(f"transition {x['id']}: clips must share a track and overlap by {x['duration']}s (got {overlap})")
        ty = TRANS[x["type"]]
        b["transitionIn"] = {"type": ty, "duration": x["duration"], "curve": "power"}
        a["transitionOut"] = {"type": ty, "duration": x["duration"], "curve": "power"}
    mu = edit.get("music")
    if mu:
        d = mu["duration"]
        vol = []
        if mu.get("fade_in"): vol += [{"t": 0, "v": 0}, {"t": mu["fade_in"], "v": 1, "ease": "linear"}]
        if mu.get("fade_out"): vol += [{"t": d - mu["fade_out"], "v": 1}, {"t": d, "v": 0, "ease": "linear"}]
        keys = {"volume": kf(vol)} if vol else {}
        duck = []
        for dk in mu.get("duck", []):
            s = clips[dk["under"]]
            t0, t1 = s["start"] - mu["start"], s["start"] + s["duration"] - mu["start"]
            a0 = max(0.0, t0 - dk["attack"])
            duck += [{"t": a0, "v": 0 if a0 < t0 else dk["amount_db"]}]
            if a0 < t0: duck.append({"t": t0, "v": dk["amount_db"], "ease": "linear"})
            duck += [{"t": t1, "v": dk["amount_db"]}, {"t": t1 + dk["release"], "v": 0, "ease": "linear"}]
        if duck: keys["duck"] = kf(duck)
        o = {"id": mu["id"], "mediaId": "m_" + mu["media"], "kind": "audio", "track": mu["track"], "start": mu["start"],
             "in": mu.get("in", 0), "duration": d, "name": "music", "props": {"gain": mu.get("gain_db", 0)}}
        if keys: o["keyframes"] = keys
        add(o)
    return {"name": edit["name"], "width": W, "height": H, "fps": edit["fps"], "revision": revision, "panSchema": 1,
            "background": "#000000",
            "tracks": [{"id": t["id"], "kind": t["kind"]} for t in edit["tracks"]],
            "media": media, "clips": [clips[i] for i in order], "markers": []}



# ---------------------------------------------------------------------------
# Wave 03: Creative Benchmark 001 (whole film, both aspect ratios)
# ---------------------------------------------------------------------------
EASE = {"linear": "linear", "inSine": "ease-in", "outSine": "ease-out", "inOutSine": "ease-in-out",
        "ease-in": "ease-in", "ease-out": "ease-out", "ease-in-out": "ease-in-out"}
INK, CREAM = "#3A2330", "#FBF6EC"
PLATE_TRACKS = {"shadow": "V5", "plate": "V6", "text": "V7"}
SLIDE = 60  # px a slide_up / slide_down title travels
LAYOUT_FIX = {("h16x9", "t_map_illus"): {"x": 0.2}}  # H: the label would sit on the burned-in attribution line


def ez(name):
    return EASE.get(name, "ease-in-out")


def kfs(frames, scale=1.0):
    out = []
    for k in frames:
        e = {"t": round(k["t"], 4), "v": round(k["v"] * scale, 4)}
        if k.get("ease"): e["ease"] = ez(k["ease"])
        out.append(e)
    return out


def est_width(t):
    size = t.get("size", 96)
    return max(len(l) for l in t["text"].split("\n")) * (size * 0.58 + t.get("letter_spacing", 0))


class Builder:
    """Maps the neutral edit list (one variant) to FableCut clips; records what is native and what is not."""

    def __init__(self, edit, variant, media_dir, metrics):
        self.edit, self.variant = edit, variant
        v = edit["variants"][variant] if variant != "h16x9" else {}
        self.W, self.H = v.get("width", edit["width"]), v.get("height", edit["height"])
        self.src = {k: v.get(k, edit.get(k, [])) for k in ("clips", "titles", "shapes", "maps", "transitions")}
        self.metrics = metrics or {}
        self.media_dir = media_dir
        self.clips, self.order = {}, []
        self.minfo = {}
        self.report = {"native": {}, "external": [], "gaps": [], "notes": []}
        self.mdef = {m["id"]: m for m in edit["media"]}
        self.wscale = {}

    # -- helpers -----------------------------------------------------------
    def note(self, cat, ident, **kw):
        self.report["native"].setdefault(cat, []).append({"id": ident, **kw})

    def add(self, o):
        assert o["id"] not in self.clips, o["id"]
        self.clips[o["id"]] = o
        self.order.append(o["id"])
        return o

    def media_entries(self):
        out = []
        for m in self.edit["media"]:
            p = os.path.join(self.media_dir, m["file"]) if self.media_dir else m["file"]
            i = probe(p) if os.path.exists(p) else {}
            self.minfo[m["id"]] = i
            e = {"id": "m_" + m["id"], "name": os.path.basename(m["file"]), "kind": m["kind"], "src": "/media/" + m["file"]}
            if m["kind"] != "image" and i.get("duration"): e["duration"] = round(i["duration"], 3)
            e.update({k: v for k, v in i.items() if k != "duration" and not (m["kind"] == "image" and k in ("fps", "codec"))})
            out.append(e)
        return out

    def disp(self, mid, scale):
        """displayed size (px) of a contain-fitted media at `scale`"""
        i = self.minfo[mid]
        mw, mh = i.get("width", self.W), i.get("height", self.H)
        f = min(self.W / mw, self.H / mh)
        return mw * f * scale, mh * f * scale

    def fit_title(self, t):
        """safe area: a plated title may not exceed 88% of the frame width; shrink its font size (recorded) when it does"""
        if "plate" not in t: return t
        w0 = self.metrics.get(self.variant, {}).get(t["id"]) or est_width(t)
        room = 0.88 * self.W - 2 * t["plate"]["padding_px"]
        if w0 <= room: return t
        f = room / w0
        self.report["notes"].append(f"{t['id']}: font size {t['size']} -> {int(t['size'] * f)} (plate would be {w0 + 2 * t['plate']['padding_px']:.0f}px of a {self.W}px frame)")
        self.wscale[t["id"]] = f
        return {**t, "size": int(t["size"] * f)}

    def plate_size(self, t, text=None):
        pl = t["plate"]
        size = t["size"]
        lines = (text or t["text"]).split("\n")
        w = self.metrics.get(self.variant, {}).get(t["id"])
        w = w * self.wscale.get(t["id"], 1.0) if w is not None else est_width({**t, "text": text or t["text"]})
        return w + 2 * pl["padding_px"], len(lines) * size * 1.15 + 2 * pl["padding_px"] * 0.75

    # -- plain media clips ---------------------------------------------------
    def media_clips(self):
        W, H = self.W, self.H
        trmap = {t["to"]: t for t in self.src["transitions"]}
        for c in self.src["clips"]:
            m = self.mdef[c["media"]]
            i = self.minfo[c["media"]]
            props = {"fit": c.get("fit", "contain")}
            if m["kind"] == "video" and i.get("duration") and c.get("in", 0) + c["duration"] > i["duration"] + 1e-6:
                if "frame" not in c:
                    sys.exit(f"clip {c['id']}: source window exceeds media duration {i['duration']}")
                sp = round((i["duration"] - c.get("in", 0)) / c["duration"], 4)   # card outlives its 5 s source: stretch it
                props["speed"] = sp
                self.report["gaps"].append({"id": c["id"], "reason": f"edit list holds the card {c['duration']}s but the source is {i['duration']}s",
                                            "fallback": f"props.speed {sp} so the whole clip plays across the card"})
            if m["kind"] == "video": props["volume"] = 0 if not c.get("audio", True) else 1
            if c.get("blend") and c["blend"] != "normal": props["blend"] = c["blend"]
            keys = {}
            k = c.get("keyframes", {})
            if "scale" in k: keys["scale"] = kfs(k["scale"])
            if "pan_x" in k: keys["x"] = kfs(k["pan_x"], W)
            if "pan_y" in k: keys["y"] = kfs(k["pan_y"], H)
            o = {"id": c["id"], "mediaId": "m_" + c["media"], "kind": m["kind"], "track": c["track"], "start": c["start"],
                 "in": c.get("in", 0), "duration": c["duration"], "name": c["id"], "props": props}
            ent = c.get("entrance")
            if "frame" in c:                      # polaroid card: frame group
                self.card(c, o, keys)
                continue
            if keys: o["keyframes"] = keys
            if ent: o["transitionIn"] = {"type": ent["type"] if ent["type"] in ("pop", "fade") else "fade", "duration": ent["duration"]}
            if c["media"] == "matte_sun": pass
            self.add(o)
            if "reframe" in c:
                self.note("reframe_follow_subject", c["id"], keyframes=len(k.get("pan_x", [])), track=c["reframe"]["track"],
                          expected_subject_in_crop=c["reframe"]["expected_subject_in_crop"])
            if keys: self.note("clips_with_keyframes", c["id"])

    def card(self, c, o, keys):
        """Polaroid card = shadow + frame (native shape layers) + the photo/clip parented to the frame."""
        W, H = self.W, self.H
        fr = c["frame"]
        s = c["keyframes"]["scale"][0]["v"]
        cx, cy = c["keyframes"]["pan_x"][0]["v"] * W, c["keyframes"]["pan_y"][0]["v"] * H
        rot = c.get("rotation", 0)
        dw, dh = self.disp(c["media"], s)
        if abs(dh - c["layout"]["h"] * H) > 2:
            self.report["gaps"].append({"id": c["id"], "reason": f"displayed height {dh:.0f}px differs from layout.h*H {c['layout']['h']*H:.0f}px"})
        b, bb = fr["border_px"], fr["bottom_border_px"]
        fw, fh = dw + 2 * b, dh + b + bb
        dy = (bb - b) / 2.0                       # frame centre sits below the photo centre (card frame space)
        a = math.radians(rot)
        # rotation is clockwise-positive with y down: local (0,dy) -> (-dy*sin, dy*cos)
        fx, fy = cx - dy * math.sin(a), cy + dy * math.cos(a)
        ent = c.get("entrance", {"duration": 0.3})
        d = ent["duration"]
        fid = c["id"] + "_frame"
        pop = [{"t": 0, "v": 0.85}, {"t": round(d * 0.6, 3), "v": 1.08, "ease": "ease-out"}, {"t": d, "v": 1.0, "ease": "ease-in-out"}]
        opa = lambda top: [{"t": 0, "v": 0}, {"t": 0.12, "v": top, "ease": "linear"}]
        track = o["track"]
        ftrack, ptrack, strack = "V3", "V4", "V2"
        sh = {"id": c["id"] + "_shadow", "mediaId": None, "kind": "shape", "track": strack, "start": c["start"], "in": 0,
              "duration": c["duration"], "name": c["id"] + " shadow", "parent": fid,
              "props": {"x": 7, "y": 11, "blur": 9, "opacity": 0.3, "shapes": [
                  {"type": "rect", "name": "shadow", "w": round(fw, 1), "h": round(fh, 1), "radius": 3, "fill": INK}]},
              "keyframes": {"opacity": opa(0.3)}}
        fl = {"id": fid, "mediaId": None, "kind": "shape", "track": ftrack, "start": c["start"], "in": 0, "duration": c["duration"],
              "name": c["id"] + " polaroid frame", "props": {"x": round(fx, 2), "y": round(fy, 2), "rotation": rot, "shapes": [
                  {"type": "rect", "name": "polaroid", "w": round(fw, 1), "h": round(fh, 1), "radius": 3, "fill": fr["color"],
                   "stroke": INK + "38", "strokeWidth": 1.5}]},
              "keyframes": {"scale": pop, "opacity": opa(1)}}
        o["track"] = ptrack
        o["parent"] = fid
        o["props"].update({"x": 0, "y": round(-dy, 2), "scale": s})
        o["keyframes"] = {"opacity": opa(1)}
        if o["kind"] == "video": o["props"]["volume"] = 0
        self.add(sh); self.add(fl); self.add(o)
        self.note("cards", c["id"], frame=f"{fw:.0f}x{fh:.0f}", rotation=rot)

    # -- titles ----------------------------------------------------------------
    def text_props(self, t, text=None, **extra):
        W, H = self.W, self.H
        p = {"text": text if text is not None else t["text"], "font": t.get("font", "Inter"), "fontSize": t.get("size", 96),
             "color": t.get("color", "#ffffff"), "x": round(t["pos"]["x"] * W, 2), "y": round(t["pos"]["y"] * H, 2),
             "align": "center", "textShadow": 0, "bold": t.get("font_weight") == "bold", "italic": t.get("font_style") == "italic",
             "letterSpacing": t.get("letter_spacing", 0), "bgOpacity": 0, "lineHeight": 1.15}
        p.update(extra)
        return p

    def anim(self, t, drivers, followers, base_y):
        """entrance/hold/exit as native keyframes + transitions. drivers move; followers only fade/pop with them."""
        ent, ex = t.get("entrance"), t.get("exit")
        allc = drivers + followers
        if ent:
            ty, d = ent["type"], ent["duration"]
            if ty in ("slide_up", "slide_down"):
                off = SLIDE if ty == "slide_up" else -SLIDE
                for c in drivers:
                    c.setdefault("keyframes", {})["y"] = [{"t": 0, "v": round(c["props"]["y"] + off, 2)},
                                                           {"t": d, "v": c["props"]["y"], "ease": "ease-out"}]
                for c in allc:
                    top = c["props"].get("opacity", 1)
                    c.setdefault("keyframes", {})["opacity"] = [{"t": 0, "v": 0}, {"t": min(d, 0.2), "v": top, "ease": "linear"}]
            elif ty == "pop":
                for c in allc: c["transitionIn"] = {"type": "pop", "duration": d}
            else:
                for c in allc: c["transitionIn"] = {"type": "fade", "duration": d}
        if ex:
            for c in allc: c["transitionOut"] = {"type": "fade", "duration": ex["duration"]}

    def titles(self):
        W, H = self.W, self.H
        markers = {s["id"]: s["pos"] for s in self.src["shapes"] if s["kind"] == "ellipse"}
        for t in self.src["titles"]:
            t = self.fit_title(t)
            fix = LAYOUT_FIX.get((self.variant, t["id"]))
            if fix:
                t = {**t, "pos": {**t["pos"], **fix}}
                self.report["notes"].append(f"{t['id']}: position moved to {fix} (clears the burned-in attribution)")
            if t["id"].startswith("t_label_"):      # nudge the label plate off its pin
                mk = markers.get("s_marker_" + t["id"][len("t_label_"):])
                if mk:
                    dy = t["pos"]["y"] - mk["y"]
                    t = {**t, "pos": {**t["pos"], "y": t["pos"]["y"] + (14 if dy > 0 else -14) / H}}
            if t.get("counter"): self.counter(t); continue
            parent = "n_map" if t["id"].startswith("t_label_") else None
            if "plate" not in t:
                extra = {"bgColor": CREAM, "bgOpacity": 0.9, "bgShape": "lines"} if t["id"] == "t_credits" else {}
                if extra: self.report["notes"].append("t_credits: cream background pill added (ink text was unreadable on the dark sea)")
                o = {"id": t["id"], "mediaId": None, "kind": "text", "track": PLATE_TRACKS["text"], "start": t["start"], "in": 0,
                     "duration": t["duration"], "name": t["id"], "props": self.text_props(t, **extra)}
                if parent: o["parent"] = parent
                self.anim(t, [o], [], o["props"]["y"])
                self.add(o)
                self.note("titles", t["id"], plate=False, font=t.get("font"), anim=(t.get("entrance") or {}).get("type"))
                continue
            pw, ph = self.plate_size(t)
            pl = t["plate"]
            pid = t["id"] + "_plate"
            x, y = round(t["pos"]["x"] * W, 2), round(t["pos"]["y"] * H, 2)
            plate = {"id": pid, "mediaId": None, "kind": "shape", "track": PLATE_TRACKS["plate"], "start": t["start"], "in": 0,
                     "duration": t["duration"], "name": t["id"] + " paper plate", "props": {"x": x, "y": y, "shapes": [
                         {"type": "rect", "name": "plate", "w": round(pw, 1), "h": round(ph, 1), "radius": pl["radius_px"], "fill": pl["fill"],
                          "stroke": pl["border"], "strokeWidth": pl["border_px"]}]}}
            if parent: plate["parent"] = parent
            shadow = {"id": t["id"] + "_shadow", "mediaId": None, "kind": "shape", "track": PLATE_TRACKS["shadow"], "start": t["start"], "in": 0,
                      "duration": t["duration"], "name": t["id"] + " shadow", "parent": pid,
                      "props": {"x": 6, "y": 10, "blur": 8, "opacity": 0.3, "shapes": [
                          {"type": "rect", "name": "shadow", "w": round(pw, 1), "h": round(ph, 1), "radius": pl["radius_px"], "fill": INK}]}}
            text = {"id": t["id"], "mediaId": None, "kind": "text", "track": PLATE_TRACKS["text"], "start": t["start"], "in": 0,
                    "duration": t["duration"], "name": t["id"], "parent": pid, "props": self.text_props(t, x=0, y=0)}
            self.anim(t, [plate], [shadow, text], y)
            for c in (shadow, plate, text): self.add(c)
            self.note("titles", t["id"], plate=True, plate_px=f"{pw:.0f}x{ph:.0f}", font=t.get("font"), anim=(t.get("entrance") or {}).get("type"))

    def counter(self, t):
        """0..N counter = stepped native text clips (frame-aligned), left-anchored inside a plate sized to the final text."""
        W, H, fps = self.W, self.H, self.edit["fps"]
        c0 = t["counter"]
        final = f"{c0['to']}{c0['suffix']}"
        pw, ph = self.plate_size(t, final)
        pl = t["plate"]
        x, y = round(t["pos"]["x"] * W, 2), round(t["pos"]["y"] * H, 2)
        pid = t["id"] + "_plate"
        plate = {"id": pid, "mediaId": None, "kind": "shape", "track": PLATE_TRACKS["plate"], "start": t["start"], "in": 0, "duration": t["duration"],
                 "name": t["id"] + " paper plate", "props": {"x": x, "y": y, "shapes": [
                     {"type": "rect", "name": "plate", "w": round(pw, 1), "h": round(ph, 1), "radius": pl["radius_px"], "fill": pl["fill"],
                      "stroke": pl["border"], "strokeWidth": pl["border_px"]}]}}
        shadow = {"id": t["id"] + "_shadow", "mediaId": None, "kind": "shape", "track": PLATE_TRACKS["shadow"], "start": t["start"], "in": 0,
                  "duration": t["duration"], "name": t["id"] + " shadow", "parent": pid,
                  "props": {"x": 6, "y": 10, "blur": 8, "opacity": 0.3, "shapes": [
                      {"type": "rect", "name": "shadow", "w": round(pw, 1), "h": round(ph, 1), "radius": pl["radius_px"], "fill": INK}]}}
        self.anim(t, [plate], [shadow], y)
        self.add(shadow); self.add(plate)
        n = c0["to"] - c0["from"] + 1
        f0, f1 = round(c0["start"] * fps), round(c0["end"] * fps)
        end_f = round((t["start"] + t["duration"]) * fps)
        tw = pw - 2 * pl["padding_px"]
        ids = []
        for v in range(c0["from"], c0["to"] + 1):
            a = t["start"] * fps if v == c0["from"] else f0 + round((v - c0["from"]) * (f1 - f0) / (c0["to"] - c0["from"]))
            b = end_f if v == c0["to"] else f0 + round((v + 1 - c0["from"]) * (f1 - f0) / (c0["to"] - c0["from"]))
            a, b = round(a), round(b)
            if b <= a: continue
            cid = f"{t['id']}_{v:02d}"
            p = self.text_props(t, text=f"{v}{c0['suffix']}", x=0, y=0, align="left", boxW=round(tw + 6), boxH=round(t["size"] * 1.3))
            o = {"id": cid, "mediaId": None, "kind": "text", "track": PLATE_TRACKS["text"], "start": round(a / fps, 4), "in": 0,
                 "duration": round((b - a) / fps, 4), "name": f"{t['id']} = {v}", "parent": pid, "props": p}
            if v == c0["from"] and t.get("entrance"): self.anim(t, [], [o], y)
            if b == end_f and t.get("exit"): o["transitionOut"] = {"type": "fade", "duration": t["exit"]["duration"]}
            self.add(o); ids.append(cid)
        self.note("titles", t["id"], plate=True, counter=f"{n} stepped native text clips ({c0['from']}..{c0['to']})", plate_px=f"{pw:.0f}x{ph:.0f}")

    # -- map -------------------------------------------------------------------
    def map(self):
        W, H = self.W, self.H
        if not self.src["maps"]: return
        m = self.src["maps"][0]
        base = self.clips["c_map_base"]
        nid = "n_map"
        sk = base.get("keyframes", {}).pop("scale", None)
        nul = {"id": nid, "mediaId": None, "kind": "null", "track": "V2", "start": m["start"], "in": 0, "duration": m["duration"],
               "name": "map push (parent of basemap, route, markers, labels)", "props": {}}
        if sk: nul["keyframes"] = {"scale": sk}
        base["parent"] = nid
        if not base.get("keyframes"): base.pop("keyframes", None)
        self.clips = {nid: nul, **self.clips}
        self.order.insert(0, nid)
        # shapes -> one layer with route + markers as items
        shapes = self.src["shapes"]
        route = next(s for s in shapes if s["kind"] == "polyline")
        L0 = route["start"]
        pts = [[round(p[0] * W, 1), round(p[1] * H, 1)] for p in route["points"]]
        simp = [pts[0]]
        for i in range(1, len(pts) - 1):  # drop duplicates and collinear points: two straight great-circle legs
            a, b, c = simp[-1], pts[i], pts[i + 1]
            if b == a: continue
            cross = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
            if abs(cross) > 2.0: simp.append(b)
        simp.append(pts[-1])
        items = [{"type": "path", "name": route["id"], "closed": False, "fill": "none", "stroke": route["stroke"],
                  "strokeWidth": route["stroke_px"], "dash": route["dash_px"], "lineCap": "round", "points": simp,
                  "keys": [{"t": round(route["draw"]["start"] - L0, 3), "trimEnd": 0},
                           {"t": round(route["draw"]["end"] - L0, 3), "trimEnd": 100, "ease": "linear"}]}]
        for s in shapes:
            if s["kind"] != "ellipse": continue
            t0 = round(s["start"] - L0, 3)
            items.append({"type": "ellipse", "name": s["id"], "x": round(s["pos"]["x"] * W, 1), "y": round(s["pos"]["y"] * H, 1),
                          "w": s["size_px"][0], "h": s["size_px"][1], "fill": s["fill"], "stroke": s["stroke"], "strokeWidth": s["stroke_px"],
                          "keys": [{"t": 0, "scale": 0}, {"t": t0, "scale": 0},
                                   {"t": round(t0 + 0.15, 3), "scale": 1.15, "ease": "ease-out"}, {"t": round(t0 + s["entrance"]["duration"], 3), "scale": 1}]})
            self.note("shapes", s["id"], kind="ellipse marker", pop_at=s["start"])
        self.note("shapes", route["id"], kind="path route", vertices=len(simp), draw=[route["draw"]["start"], route["draw"]["end"]])
        layer = {"id": "s_map_graphics", "mediaId": None, "kind": "shape", "track": "V3", "start": L0, "in": 0, "duration": route["duration"],
                 "name": "map route + markers", "parent": nid, "props": {"shapes": items}}
        self.add(layer)

    # -- transitions -----------------------------------------------------------
    def transitions(self):
        fps = self.edit["fps"]
        for x in self.src["transitions"]:
            a, b = self.clips[x["from"]], self.clips[x["to"]]
            overlap = a["start"] + a["duration"] - b["start"]
            if a["track"] != b["track"] or abs(overlap - x["duration"]) > 1e-6:
                sys.exit(f"transition {x['id']}: clips must share a track and overlap by {x['duration']}s (got {overlap})")
            d = x["duration"]
            if x["type"] in ("match_cut", "crossfade"):
                for c, k in ((b, "transitionIn"), (a, "transitionOut")): c[k] = {"type": "fade", "duration": d, "curve": "power"}
                self.note("transitions", x["id"], used="fade (+ overlay clip %s)" % x["overlay"] if x.get("overlay") else "fade (crossfade on overlap)", fallback_used=False)
            elif x["type"] == "whip_pan":
                for c, k in ((b, "transitionIn"), (a, "transitionOut")): c[k] = {"type": "whip", "duration": d}
                self.note("transitions", x["id"], used="whip (native, offset + blur)", fallback_used=False)
            elif x["type"] == "mask_reveal":
                mid = x["mask"]
                mk = {"id": "c_matte_sun", "mediaId": "m_" + mid, "kind": "image", "track": "V2", "start": b["start"], "in": 0,
                      "duration": b["duration"], "name": "x_mask sun matte (luma, white reveals incoming)",
                      "props": {"fit": "cover", "blur": x.get("softness_px", 0)},
                      "keyframes": {"scale": kfs(x["mask_keyframes"]["scale"])}}
                self.add(mk)
                b["props"]["matte"] = "luma"
                b["props"]["matteTrack"] = "V2"
                self.note("transitions", x["id"], used="native track matte (luma, V2) with keyframed sun disc, blur %spx" % x.get("softness_px", 0), fallback_used=False)
                self.note("mattes", "c_matte_sun", target=b["id"], source="plates/matte_sun.png")
            else:
                sys.exit("unsupported transition " + x["type"])

    # -- audio -----------------------------------------------------------------
    def audio(self):
        e = self.edit
        mu = e["music"]
        d = mu["duration"]
        vol = []
        if mu.get("fade_in"): vol += [{"t": 0, "v": 0}, {"t": mu["fade_in"], "v": 1, "ease": "linear"}]
        if mu.get("fade_out"): vol += [{"t": d - mu["fade_out"], "v": 1}, {"t": d, "v": 0, "ease": "linear"}]
        keys = {"volume": kf(vol)} if vol else {}
        duck = []
        for dk in mu.get("duck", []):
            s = self.clips[dk["under"]]
            t0, t1 = s["start"] - mu["start"], s["start"] + s["duration"] - mu["start"]
            a0 = max(0.0, t0 - dk["attack"])
            duck += [{"t": a0, "v": 0 if a0 < t0 else dk["amount_db"]}]
            if a0 < t0: duck.append({"t": t0, "v": dk["amount_db"], "ease": "linear"})
            duck += [{"t": t1, "v": dk["amount_db"]}, {"t": t1 + dk["release"], "v": 0, "ease": "linear"}]
        if duck: keys["duck"] = kf(duck)
        o = {"id": mu["id"], "mediaId": "m_" + mu["media"], "kind": "audio", "track": mu["track"], "start": mu["start"], "in": mu.get("in", 0),
             "duration": d, "name": "music (120 BPM, A minor to C major)", "props": {"gain": mu.get("gain_db", 0)}}
        if keys: o["keyframes"] = keys
        self.add(o)
        self.note("audio", mu["id"], kind="music", gain_db=mu.get("gain_db"), duck_spans=len(mu.get("duck", [])))
        for s in e.get("sfx", []):
            dur = s["duration"]
            mi = self.minfo.get(s["media"], {})
            if mi.get("duration"): dur = min(dur, round(mi["duration"] - s.get("in", 0), 3))
            self.add({"id": s["id"], "mediaId": "m_" + s["media"], "kind": "audio", "track": s["track"], "start": s["start"], "in": s.get("in", 0),
                      "duration": dur, "name": f"{s['cue']} {s['anchor_event']}", "props": {"gain": s["gain_db"]}})
            self.note("audio", s["id"], kind="sfx", anchor=s["anchor_event"], anchor_t=s["anchor_t"], offset_ms=s["offset_ms"])


def build_benchmark(edit, variant, media_dir, metrics=None, master_gain=None, text_overrides=None):
    B = Builder(edit, variant, media_dir, metrics)
    if text_overrides:
        for t in B.src["titles"]:
            if t["id"] in text_overrides: t["text"] = text_overrides[t["id"]]
    media = B.media_entries()
    B.media_clips()
    B.titles()
    B.map()
    B.transitions()
    B.audio()
    dv = {"h16x9": {"preset": "youtube", "filename": "benchmark001_h16x9"},
          "v9x16": {"preset": "youtube-shorts", "filename": "benchmark001_v9x16"}}[variant]
    dv["audio"] = {"codec": "aac", "bitrate": 320, "sampleRate": 48000, "channels": 2}
    tracks = [{"id": f"V{i}", "kind": "video"} for i in range(1, 8)] + [{"id": "A1", "kind": "audio"}, {"id": "A2", "kind": "audio"}]
    proj = {"name": edit["name"] + (" (9:16)" if variant == "v9x16" else " (16:9)"), "width": B.W, "height": B.H, "fps": edit["fps"],
            "revision": 1, "panSchema": 1, "background": "#F7E9EE", "tracks": tracks, "media": media,
            "clips": [B.clips[i] for i in B.order],
            "markers": [{"t": m["t"], "label": m["label"], "color": "cyan"} for m in edit.get("markers", [])],
            "delivery": dv}
    if master_gain is not None: proj["master"] = {"gain": master_gain}
    for r in edit.get("reference_overlays", []):
        B.report["notes"].append(f"reference overlay {r['id']} NOT used (native {r['replaces_native']} used instead)")
    B.report["counts"] = {"clips": len(proj["clips"]), "media": len(media),
                          "kinds": {k: sum(1 for c in proj["clips"] if c["kind"] == k) for k in sorted({c["kind"] for c in proj["clips"]})}}
    return proj, B.report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("edit"); ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--media-dir"); ap.add_argument("--revision", type=int, default=1)
    ap.add_argument("--variant", choices=["h16x9", "v9x16"], help="Benchmark 001: build that aspect ratio as its own project")
    ap.add_argument("--metrics", help="text metrics JSON from fablecut_driver.py measure (plate sizes)")
    ap.add_argument("--master-gain", type=float, help="one static master gain, dB (loudness fix)")
    ap.add_argument("--report", help="write the native/external/gap classification JSON here")
    ap.add_argument("--set-text", action="append", default=[], metavar="ID=TEXT", help="override a title text (round-trip test)")
    a = ap.parse_args()
    with open(a.edit) as f: edit = json.load(f)
    if a.variant:
        metrics = json.load(open(a.metrics)) if a.metrics else None
        ov = dict(x.split("=", 1) for x in a.set_text)
        proj, rep = build_benchmark(edit, a.variant, a.media_dir, metrics, a.master_gain, ov)
        proj["revision"] = a.revision
        if a.report:
            with open(a.report, "w") as f: json.dump(rep, f, indent=2)
    else:
        proj = build(edit, a.media_dir, a.revision)
    tmp = a.out + ".tmp"
    with open(tmp, "w") as f: json.dump(proj, f, indent=2)
    os.replace(tmp, a.out)
    print(f"wrote {a.out}: {len(proj['clips'])} clips, {len(proj['media'])} media, revision {a.revision}")


if __name__ == "__main__":
    main()
