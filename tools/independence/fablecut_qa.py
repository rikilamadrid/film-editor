#!/usr/bin/env python3
"""Self-QA helpers for the FableCut Benchmark 001 builds (stdlib + ffmpeg/ffprobe).

  fablecut_qa.py subject  PROJECT.json SOURCES_DIR     V: subject-in-crop per follow_subject clip, from the project keyframes and the ground-truth tracks
  fablecut_qa.py collage  PROJECT.json                 no card covers an earlier card's centre (geometry from the project)
  fablecut_qa.py audio    VIDEO                        integrated loudness, LRA, true peak (ffmpeg ebur128)
  fablecut_qa.py cuts     VIDEO                        hard cuts found by scene detection vs the expected cut times
  fablecut_qa.py scarf    VIDEO PROJECT.json           rendered check: the runner's red scarf (#C2452D) is on screen in every sampled frame of each follow_subject shot
  fablecut_qa.py markers  VIDEO PROJECT.json FACTS.json VARIANT   map pin positions: project vs facts.json (4 px) and in rendered frames
"""
import json, math, os, re, subprocess, sys


def interp(keys, t):
    if t <= keys[0]["t"]: return keys[0]["v"]
    for a, b in zip(keys, keys[1:]):
        if t <= b["t"]:
            u = (t - a["t"]) / max(1e-9, b["t"] - a["t"])
            return a["v"] + (b["v"] - a["v"]) * u        # follow_subject keys are all linear
    return keys[-1]["v"]


def subject(proj, src):
    W, H = proj["width"], proj["height"]
    media = {m["id"]: m for m in proj["media"]}
    rows, allok = [], True
    for c in proj["clips"]:
        m = media.get(c.get("mediaId") or "")
        if not m or "footage/" not in m["src"] or "x" not in c.get("keyframes", {}): continue
        tr = json.load(open(os.path.join(src, "footage/tracks", os.path.basename(m["src"]).replace(".mp4", ".track.json"))))
        kx = c["keyframes"]["x"]
        mw, mh = m["width"], m["height"]
        s = max(W / mw, H / mh)                       # cover
        n = inside = 0
        fr_ok = 0
        for f in range(round(c["duration"] * proj["fps"])):
            t = f / proj["fps"]
            idx = min(len(tr["track"]) - 1, round((c["in"] + t) * tr["fps"]))
            b = tr["track"][idx]
            off = interp(kx, t)                       # px, positive moves the media right
            x0 = (b["x"] - mw / 2) * s + off
            x1 = x0 + b["w"] * s
            vis = max(0.0, min(x1, W / 2) - max(x0, -W / 2)) / max(1e-9, x1 - x0)
            n += 1; inside += vis; fr_ok += vis >= 0.999
        rows.append({"clip": c["id"], "keyframes": len(kx), "frames": n, "mean_subject_in_crop": round(inside / n, 4), "frames_fully_inside": f"{fr_ok}/{n}"})
        allok &= fr_ok == n
    print(json.dumps({"subject_in_crop": rows, "all_frames_fully_inside": allok}, indent=1))


def rect_corners(cx, cy, w, h, rot):
    a = math.radians(rot)
    out = []
    for dx, dy in ((-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)):
        out.append((cx + dx * math.cos(a) - dy * math.sin(a), cy + dx * math.sin(a) + dy * math.cos(a)))
    return out


def inside(pt, poly):
    s = None
    for i in range(4):
        a, b = poly[i], poly[(i + 1) % 4]
        cr = (b[0] - a[0]) * (pt[1] - a[1]) - (b[1] - a[1]) * (pt[0] - a[0])
        if cr == 0: continue
        if s is None: s = cr > 0
        elif s != (cr > 0): return False
    return True


def collage(proj):
    cards = []
    for c in proj["clips"]:
        if c["id"].endswith("_frame") and c["kind"] == "shape":
            r = c["props"]["shapes"][0]
            cards.append((c["start"], c["id"], (c["props"]["x"], c["props"]["y"]), rect_corners(c["props"]["x"], c["props"]["y"], r["w"], r["h"], c["props"].get("rotation", 0))))
    cards.sort()
    bad = []
    for i, (t, cid, ctr, poly) in enumerate(cards):
        for t2, cid2, ctr2, poly2 in cards[:i]:
            if inside(ctr2, poly): bad.append(f"{cid} (t={t}) covers centre of {cid2}")
    print(json.dumps({"cards": len(cards), "centre_covered_by_later_card": bad}, indent=1))


def audio(video):
    r = subprocess.run(["ffmpeg", "-nostats", "-i", video, "-af", "ebur128=peak=true", "-f", "null", "-"], capture_output=True, text=True).stderr
    tail = r[r.rfind("Summary:"):]
    g = lambda k: float(re.search(k + r":\s+(-?[\d.]+)", tail).group(1))
    out = {"integrated_lufs": g("I"), "lra_lu": g("LRA"), "true_peak_dbtp": g("Peak")}
    pr = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,sample_rate,channels,bit_rate,duration,width,height,r_frame_rate,pix_fmt,profile,color_space,color_range", "-of", "json", video], capture_output=True, text=True).stdout)
    out["streams"] = pr["streams"]
    print(json.dumps(out, indent=1))


def cuts(video):
    """frame-difference profile at every hard cut (expected frame vs the frame with the biggest jump within +-4 frames)"""
    pr = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "json", video], capture_output=True, text=True).stdout)["streams"][0]
    w, h = 96, int(96 * pr["height"] / pr["width"]) // 2 * 2
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", video, "-an", "-vf", f"scale={w}:{h},format=gray", "-f", "rawvideo", "-"], capture_output=True).stdout
    fsz = w * h
    n = len(raw) // fsz
    d = [0.0] + [sum(abs(raw[k * fsz + i] - raw[(k - 1) * fsz + i]) for i in range(0, fsz, 3)) / (fsz / 3) for k in range(1, n)]
    res = []
    for e in (8.0, 15.0, 17.5, 20.5, 23.0, 31.0):
        f = round(e * 30)
        k = max(range(f - 4, f + 5), key=lambda x: d[x])
        res.append({"expected_t": e, "expected_frame": f, "peak_diff_frame": k, "delta_frames": k - f, "jump": round(d[k], 1), "median_jump": round(sorted(d)[n // 2], 2)})
    joins = {t: [round(d[round(t * 30) + o], 1) for o in range(-4, 5)] for t in (33.0, 35.0, 37.0, 39.0)}
    print(json.dumps({"frames": n, "hard_cuts": res, "join_diff_profile_-4..+4_frames": joins}, indent=1))


def scarf(video, proj):
    P = json.load(open(proj)); W, H = P["width"], P["height"]
    out = []
    for c in P["clips"]:
        if c["id"] not in ("c_act_street", "c_act_coast", "c_act_stairs", "c_tr_b", "c_tr_c"): continue
        ok = tot = 0
        for k in range(0, round(c["duration"] * 30) - 2, 5):             # every 5th frame, skip the last 2 (transitions)
            t = c["start"] + k / 30 + 0.001
            raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.4f}", "-i", video, "-frames:v", "1", "-vf", "scale=%d:%d" % (W // 4, H // 4), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
            n = sum(1 for i in range(0, len(raw) - 2, 3) if abs(raw[i] - 0xC2) + abs(raw[i + 1] - 0x45) + abs(raw[i + 2] - 0x2D) < 40)
            tot += 1; ok += n >= 20
        out.append({"clip": c["id"], "sampled_frames": tot, "scarf_visible": ok})
    print(json.dumps(out, indent=1))


def markers(video, proj, facts, variant):
    P = json.load(open(proj)); F = json.load(open(facts))["basemaps"]["16x9" if variant == "h16x9" else "9x16"]
    W, H = P["width"], P["height"]
    layer = next(c for c in P["clips"] if c["id"] == "s_map_graphics")
    nul = next(c for c in P["clips"] if c["id"] == "n_map")
    pk = nul["keyframes"]["scale"]
    out = {"project_vs_facts_unscaled_px": {}, "rendered_frames": []}
    names = {"s_marker_lisbon": "Lisbon", "s_marker_sintra": "Sintra", "s_marker_cabo_da_roca": "Cabo da Roca"}
    pos = {}
    for it in layer["props"]["shapes"]:
        if it["name"] in names:
            px = (it["x"] + W / 2, it["y"] + H / 2)
            fx = F["places_px"][names[it["name"]]]
            pos[it["name"]] = (it["x"], it["y"], it["fill"])
            out["project_vs_facts_unscaled_px"][names[it["name"]]] = {"project": [round(px[0], 1), round(px[1], 1)], "facts": fx,
                                                                      "error_px": round(math.hypot(px[0] - fx[0], px[1] - fx[1]), 2)}
    for t in (10.0, 12.0, 14.5):
        s = interp(pk, t - nul["start"])
        raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t), "-i", video, "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
        for nm, (x, y, fill) in pos.items():
            if t < 9.0 or (nm == "s_marker_sintra" and t < 11.9) or (nm == "s_marker_cabo_da_roca" and t < 12.8): continue
            ex, ey = x * s + W / 2, y * s + H / 2
            rgb = tuple(int(fill[i:i + 2], 16) for i in (1, 3, 5))
            sx = sy = n = 0
            for yy in range(int(ey) - 40, int(ey) + 40):
                for xx in range(int(ex) - 40, int(ex) + 40):
                    if not (0 <= xx < W and 0 <= yy < H): continue
                    o = (yy * W + xx) * 3
                    if abs(raw[o] - rgb[0]) + abs(raw[o + 1] - rgb[1]) + abs(raw[o + 2] - rgb[2]) < 36: sx += xx; sy += yy; n += 1
            if n < 20: out["rendered_frames"].append({"t": t, "pin": names[nm], "found": False}); continue
            mx, my = sx / n, sy / n
            out["rendered_frames"].append({"t": t, "pin": names[nm], "push_scale": round(s, 4), "expected_px": [round(ex, 1), round(ey, 1)],
                                           "measured_centroid_px": [round(mx, 1), round(my, 1)], "pin_pixels": n, "error_px": round(math.hypot(mx - ex, my - ey), 1)})
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    c = sys.argv[1]
    if c == "subject": subject(json.load(open(sys.argv[2])), sys.argv[3])
    elif c == "collage": collage(json.load(open(sys.argv[2])))
    elif c == "audio": audio(sys.argv[2])
    elif c == "cuts": cuts(sys.argv[2])
    elif c == "scarf": scarf(sys.argv[2], sys.argv[3])
    elif c == "markers": markers(*sys.argv[2:6])
    else: sys.exit(__doc__)
