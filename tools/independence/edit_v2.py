#!/usr/bin/env python3
"""Backend-neutral helpers for the Benchmark 001 v2 fields (see docs/independence/benchmark-001-spec.md, "v2 fields").

Both generators (fablecut_project.py, kdenlive_bench001.py) import this module so a v2 field means exactly the same thing in
both backends: beat anchoring, title/card `motion` sampling, route-synchronised counters, label placement next to markers,
silence regions and music automation, and the two generated helper plates (riso overlay, alpha sun matte).
stdlib only (ffmpeg is used once to build the helper plates).
"""
import json, math, os, subprocess
from pathlib import Path

EASE = {"linear": lambda u: u, "outSine": lambda u: math.sin(u * math.pi / 2),
        "inSine": lambda u: 1 - math.cos(u * math.pi / 2),
        "inOutSine": lambda u: -(math.cos(math.pi * u) - 1) / 2}
# channel -> rest value (an omitted channel in a motion key means "unchanged"; before the first key the channel holds its first value)
REST = {"dx": 0.0, "dy": 0.0, "rot": 0.0, "scale": 1.0, "opacity": 1.0, "lift": 0.0}


# ---------------------------------------------------------------------------------------------- beats
def load_grid(media_dir, rel="audio/beat_grid.json"):
    return json.loads((Path(media_dir) / rel).read_text())


def beat_time(grid, spec):
    """spec {"i": grid index, "off": beats}  ->  seconds on the 120 BPM grid."""
    beats = grid["beats_s"]
    step = 60.0 / grid["bpm"]
    return round(beats[spec["i"]] + spec.get("off", 0) * step, 4)


def resolve_beats(edit, media_dir, report=None):
    """Replace `start` of every object carrying `beat` by its grid time (and `duration` by `end_beat`). Returns the list of
    corrections (object id, written start, grid start) so a mismatch between the two is never silent."""
    grid = load_grid(media_dir)
    fixes = []

    def walk(o):
        if isinstance(o, dict):
            if "beat" in o and "start" in o:
                t = beat_time(grid, o["beat"])
                if abs(t - o["start"]) > 1e-3: fixes.append((o.get("id"), o["start"], t))
                o["start"] = t
                if "end_beat" in o: o["duration"] = round(beat_time(grid, o["end_beat"]) - t, 4)
            for v in o.values(): walk(v)
        elif isinstance(o, list):
            for v in o: walk(v)
    walk(edit)
    if report is not None: report["beat_corrections"] = fixes
    return fixes


# ---------------------------------------------------------------------------------------------- motion
def channel_value(keys, ch, t):
    """value of channel `ch` at t from the motion keys that set it (the ease on a key shapes the segment arriving at it)."""
    pts = [k for k in keys if ch in k]
    if not pts: return REST[ch]
    if t <= pts[0]["t"]: return pts[0][ch]
    for a, b in zip(pts, pts[1:]):
        if t <= b["t"]:
            u = 1.0 if b["t"] == a["t"] else (t - a["t"]) / (b["t"] - a["t"])
            return a[ch] + (b[ch] - a[ch]) * EASE[b.get("ease", "linear")](u)
    return pts[-1][ch]


def motion_state(motion, t, duration):
    """State of an object at clip-local time t: dict dx, dy, rot, scale, opacity, lift (rot is relative to motion.rest_rot).
    `in` keys run from t=0; `out` keys run from t = duration - out.d. With no motion the object rests."""
    s = dict(REST)
    s["rot"] = 0.0
    if not motion: return s
    inn, out = motion.get("in"), motion.get("out")
    for ch in REST:
        # the entrance defines the channel up to its end; after that the channel rests unless the exit sets it
        v = REST[ch] if (inn is None or not any(ch in k for k in inn["keys"])) else channel_value(inn["keys"], ch, min(t, inn["d"]))
        if inn and t >= inn["d"] and any(ch in k for k in inn["keys"]):
            v = channel_value(inn["keys"], ch, inn["d"])
        if out:
            t0 = duration - out["d"]
            if t >= t0 and any(ch in k for k in out["keys"]):
                v = channel_value(out["keys"], ch, t - t0)
        s[ch] = v
    return s


def motion_breakpoints(motion, duration):
    """Times (clip-local) where the motion is not smooth: every key of in/out."""
    bp = set()
    if not motion: return bp
    if motion.get("in"): bp |= {k["t"] for k in motion["in"]["keys"]} | {motion["in"]["d"]}
    if motion.get("out"):
        t0 = duration - motion["out"]["d"]
        bp |= {t0 + k["t"] for k in motion["out"]["keys"]} | {duration}
    return {round(b, 4) for b in bp if 0 <= b <= duration}


def motion_windows(motion, duration):
    w = []
    if not motion: return w
    if motion.get("in"): w.append((0.0, motion["in"]["d"]))
    if motion.get("out"): w.append((duration - motion["out"]["d"], duration))
    return w


def sample_times(motion, duration, fps, step=1):
    """frame-aligned sample times (clip-local) covering both motion windows, plus the end points."""
    ts = {0.0, round(duration, 4)}
    for a, b in motion_windows(motion, duration):
        f = round(a * fps)
        while f <= round(b * fps):
            ts.add(round(f / fps, 4)); f += step
    return sorted(t for t in ts if 0 <= t <= duration + 1e-9)


def shadow_params(lift, base_dx=6.0, base_dy=10.0, base_alpha=0.30):
    """paper shadow for an object `lift` (0 on the paper .. 1 high up): offset grows 3x, alpha falls to 60 %."""
    k = 1.0 + 2.0 * lift
    return base_dx * k, base_dy * k, base_alpha * (1.0 - 0.4 * lift)


# ---------------------------------------------------------------------------------------------- route / counter
def route_progress(route, t):
    """0..1 fraction of the route drawn at timeline second t (the single definition both backends use)."""
    d = route["draw"]
    u = min(max((t - d["start"]) / (d["end"] - d["start"]), 0.0), 1.0)
    return EASE[d.get("ease", "linear")](u)


def counter_schedule(counter, route, fps, t_start, t_end):
    """[(t0, t1, value)] frame-aligned: the counter shows round(from + (to-from) * route_progress(t)); the last value holds."""
    c0, c1 = counter["from"], counter["to"]
    F = lambda s: int(round(s * fps))
    f_a, f_b = F(t_start), F(t_end)
    rows = []
    for f in range(f_a, f_b):
        t = (f + 0.5) / fps
        v = c0 if t < counter["start"] else round(c0 + (c1 - c0) * route_progress(route, t))
        if rows and rows[-1][2] == v: rows[-1][1] = f + 1
        else: rows.append([f, f + 1, v])
    return [(a / fps, b / fps, v) for a, b, v in rows]


# ---------------------------------------------------------------------------------------------- labels
def place_label(anchor, marker, W, H, pw, ph, margin_frac=0.04):
    """Plate centre (frame fractions from the frame centre) for a label anchored to a marker: the plate sits beside the marker
    with `gap_px` clear of the marker's radius and flips to the other side when it would leave the safe margin."""
    r = marker["size_px"][0] / 2 + marker.get("stroke_px", 0) / 2
    gap = anchor.get("gap_px", 22)
    mx, my = marker["pos"]["x"] * W, marker["pos"]["y"] * H
    side = anchor["side"]
    opp = {"right": "left", "left": "right", "above": "below", "below": "above"}

    def pos(sd):
        if sd == "right": return mx + r + gap + pw / 2, my
        if sd == "left": return mx - r - gap - pw / 2, my
        if sd == "above": return mx, my - r - gap - ph / 2
        return mx, my + r + gap + ph / 2

    def ok(p):
        return abs(p[0]) + pw / 2 <= W / 2 * (1 - margin_frac) and abs(p[1]) + ph / 2 <= H / 2 * (1 - margin_frac)
    p = pos(side)
    if not ok(p) and ok(pos(opp[side])): p, side = pos(opp[side]), opp[side]
    return {"x": round(p[0] / W, 4), "y": round(p[1] / H, 4)}, side


def attribution_fit(t, W, pw, max_frac):
    """font-size factor so that a plate of width pw stays within max_frac of the frame width (1.0 when it already does)."""
    return min(1.0, max_frac * W / pw)


# ---------------------------------------------------------------------------------------------- silence / automation
def silence_for(edit, kind):
    """silence regions that target `kind`, each with start/end (end = start + duration when not written)."""
    return [{**s, "end": s.get("end", round(s["start"] + s.get("duration", 0.0), 4))}
            for s in edit.get("silence", []) if kind in s.get("targets", ["music", "sfx"])]


def music_db_curve(edit):
    """[(t, dB)] relative music level (all <= 0): music.automation with every silence region cut in as a true dip.
    A region ramps down in `attack` seconds, holds `dip_db` until its end and returns to the automation level after `release`
    (default: a hard return within 2 frames' worth of 1/600 s). Automation points inside a region are replaced by the dip."""
    mu = edit["music"]
    auto = sorted((a["t"], a["db"]) for a in mu.get("automation", []))

    def auto_at(t):
        if not auto: return 0.0
        if t <= auto[0][0]: return auto[0][1]
        for (t0, v0), (t1, v1) in zip(auto, auto[1:]):
            if t <= t1: return v0 + (v1 - v0) * (t - t0) / (t1 - t0 or 1)
        return auto[-1][1]
    regions = silence_for(edit, "music")
    pts = []
    for t, v in auto:
        if any(r["start"] - r.get("attack", 0.04) < t < r["end"] + max(r.get("release", 0.0), 1 / 600.0) for r in regions): continue
        pts.append((t, v))
    for r in regions:
        a, rel = r.get("attack", 0.04), max(r.get("release", 0.0), 1 / 600.0)
        pts += [(r["start"] - a, auto_at(r["start"] - a)), (r["start"], r["dip_db"]), (r["end"], r["dip_db"]), (r["end"] + rel, auto_at(r["end"] + rel))]
    pts.sort(key=lambda p: p[0])
    return [(round(t, 4), round(v, 3)) for t, v in pts]


def sfx_trim(edit, sfx):
    """(start, duration) of an SFX one-shot after silence regions: a cue that would sound inside a region is cut at its start."""
    s0, d0 = sfx["start"], sfx["duration"]
    for r in silence_for(edit, "sfx"):
        if s0 < r["start"] < s0 + d0: return s0, round(r["start"] - s0, 4)
        if r["start"] <= s0 < r["end"]: return None
    return s0, d0


# ---------------------------------------------------------------------------------------------- generated helper plates
def build_assets(edit, media_dir):
    """Build the v2 helper plates that are declared in media[].generate and missing on disk (written next to the sources
    they derive from, in the media dir the backend reads, never into the original sources folder)."""
    made = []
    for m in edit["media"]:
        g = m.get("generate")
        if not g: continue
        out = Path(media_dir) / m["file"]
        if out.exists(): continue
        out.parent.mkdir(parents=True, exist_ok=True)
        if g["kind"] == "alpha_from_luma":       # white plate whose alpha is the luma of an existing matte (no colour key needed)
            src = Path(media_dir) / g["from"]
            cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(src), "-f", "lavfi", "-i", f"color=white:s={g['size']}",
                   "-filter_complex", "[0]scale=%s,format=gray[g];[1][g]alphamerge,format=rgba" % g["size"], "-frames:v", "1", str(out)]
        elif g["kind"] == "riso_overlay":        # halftone dots at 45 deg + fine grain + paper fibre, ink-coloured, low alpha
            w, h = g["size"].split("x")
            a = g.get("alpha", 0.10)
            ink = g.get("ink", "3A2330")
            # luminance field -> alpha. dots: cos(u)+cos(v) lattice rotated 45 deg, thresholded by a slow noise field; grain: noise
            geq = ("lum='clip(255*( %.3f*gt(0.5*(cos(2*PI*(X+Y)/%d)+cos(2*PI*(X-Y)/%d))+0.35*sin(X/97)*sin(Y/131), 0.55)"
                   " + %.3f*(random(1)) ),0,255)'" % (a, g.get("dot_px", 11) * 1.4142, g.get("dot_px", 11) * 1.4142, a * 0.7))
            cmd = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=black:s={w}x{h}:d=1",
                   "-f", "lavfi", "-i", f"color=0x{ink}:s={w}x{h}:d=1",
                   "-filter_complex", f"[0]format=gray,geq={geq},format=gray[g];[1]format=rgb24[c];[c][g]alphamerge,format=rgba",
                   "-frames:v", "1", str(out)]
        else:
            raise SystemExit("unknown generated asset kind " + g["kind"])
        subprocess.run(cmd, check=True)
        made.append(str(out))
    return made
