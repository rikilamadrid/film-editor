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
import argparse, json, os, subprocess, sys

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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("edit"); ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--media-dir"); ap.add_argument("--revision", type=int, default=1)
    a = ap.parse_args()
    with open(a.edit) as f: edit = json.load(f)
    proj = build(edit, a.media_dir, a.revision)
    tmp = a.out + ".tmp"
    with open(tmp, "w") as f: json.dump(proj, f, indent=2)
    os.replace(tmp, a.out)
    print(f"wrote {a.out}: {len(proj['clips'])} clips, {len(proj['media'])} media, revision {a.revision}")


if __name__ == "__main__":
    main()
