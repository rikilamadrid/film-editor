#!/usr/bin/env python3
"""Subject-aware reframing between 16:9 and 9:16, including multi-person selfies. Standard library only.

Plans how one source window is shown in another aspect, from per-frame subject boxes, and writes the result in the
native-builder plan format (scripts/native_build.py): one picture item per treatment segment, each with a static
Motion position, scale and crop. Framing changes only at cuts (by default on beats); there is never a continuous
pan between faces.

  reframe.py plan --detections DETS.jsonl --clip CLIP --src SRC_PATH_OR_NAME --src-size 1920 1080 --target 1080x1920
                  --in S --out S [--seq-start T] [--beats BEATS.json] [--max-exclusion 4] [--min-hold 1.5]
                  [--max-zoom 2.5] [--min-presence 0.2] [--audio] [--json] [--write PLAN.json]
  reframe.py check --detections DETS.jsonl --clip CLIP --plan PLAN.json [--max-exclusion 4]

DETS.jsonl is scripts/vision_dense.swift's output (Apple Vision face and human rectangles, one line per sampled
frame: {"clip", "t", "w", "h", "faces": [[x, y, w, h, q]...], "humans": [[x, y, w, h]...]}, normalised, top-left
origin; frame_track.py --detect runs it). Faces are used when present, else human boxes. Boxes are evidence of
people, never of who they are; subjects get anonymous ids (S1, S2, ...) by frame-to-frame overlap.

BEATS.json: a list of beat times in source seconds, or {"beats": [...], "downbeats": [...]}.

Treatments, chosen in this order:
  hold       every tracked subject fits one static crop (split into several holds, cut on beats, if they move)
  split      two subjects too far apart for one crop: two stacked crops (portrait target only)
  cut        alternate between subjects on beats, so no tracked subject is out of frame longer than
             --max-exclusion seconds, and every exclusion starts at a cut
  punch_in   inside a long single-subject hold, a tighter crop from a downbeat on (a cut, not a zoom)
  letterbox  none of the above is possible: the whole source, fitted, with bars

Exit codes: 0 ok, 2 the plan breaks a rule (check), 1 usage or input error.
"""
import argparse
import json
import sys
from pathlib import Path

from delivery import inside, review_box, review_time, DeliveryError

PAD = 0.25            # padding around a subject box, as a share of its size per side
HEADROOM = 0.35       # extra room above a face box, as a share of its height
PUNCH = 1.35          # punch-in zoom factor
MIN_PUNCH_HOLD = 3.0  # a hold must be this long before a punch-in is offered


class ReframeError(Exception):
    pass


# ---------------------------------------------------------------- detections and tracking

def load_detections(path, clip, t_in, t_out):
    frames = []
    for line in Path(path).read_text().splitlines():
        if not line.strip():
            continue
        d = json.loads(line)
        if d.get("clip") != clip or not t_in <= float(d["t"]) <= t_out:
            continue
        faces = [b[:4] for b in d.get("faces") or []]
        boxes = [("face", b) for b in faces] or [("human", b[:4]) for b in d.get("humans") or []]
        frames.append({"t": float(d["t"]), "boxes": [{"kind": k, "box": [float(v) for v in b]} for k, b in boxes]})
    frames.sort(key=lambda f: f["t"])
    if not frames:
        raise ReframeError(f"no detections for clip {clip!r} between {t_in} and {t_out} s")
    return frames


def iou(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ix = max(0.0, min(ax + aw, bx + bw) - max(ax, bx))
    iy = max(0.0, min(ay + ah, by + bh) - max(ay, by))
    inter = ix * iy
    union = aw * ah + bw * bh - inter
    return inter / union if union > 0 else 0.0


def centre(b):
    return (b[0] + b[2] / 2, b[1] + b[3] / 2)


def assign_ids(frames, max_gap=1.0):
    """Anonymous ids by greedy frame-to-frame matching: overlap first, then nearness (within one box width)."""
    last = {}          # id -> (t, box)
    n = 0
    for f in frames:
        pairs = []
        for i, b in enumerate(f["boxes"]):
            for sid, (t, prev) in last.items():
                if f["t"] - t > max_gap:
                    continue
                o = iou(b["box"], prev)
                (cx, cy), (px, py) = centre(b["box"]), centre(prev)
                dist = ((cx - px) ** 2 + (cy - py) ** 2) ** 0.5
                if o > 0.1 or dist < max(prev[2], b["box"][2]):
                    pairs.append((-o, dist, i, sid))
        used_b, used_s = set(), set()
        for _, _, i, sid in sorted(pairs):
            if i in used_b or sid in used_s:
                continue
            f["boxes"][i]["id"] = sid
            used_b.add(i)
            used_s.add(sid)
        for b in f["boxes"]:
            if "id" not in b:
                n += 1
                b["id"] = f"S{n}"
            last[b["id"]] = (f["t"], b["box"])
    return frames


def tracked(frames, min_presence=0.2):
    """Subjects present in at least min_presence of the sampled frames (passers-by are ignored)."""
    count = {}
    for f in frames:
        for b in f["boxes"]:
            count[b["id"]] = count.get(b["id"], 0) + 1
    return sorted(s for s, c in count.items() if c / len(frames) >= min_presence)


# ---------------------------------------------------------------- geometry (source pixels)

def padded(b, sw, sh):
    x, y, w, h = b["box"]
    x, y, w, h = x * sw, y * sh, w * sw, h * sh
    up = HEADROOM * h if b["kind"] == "face" else 0
    return [x - PAD * w, y - PAD * h - up, w * (1 + 2 * PAD), h * (1 + 2 * PAD) + up]


def union(rects):
    x0 = min(r[0] for r in rects)
    y0 = min(r[1] for r in rects)
    x1 = max(r[0] + r[2] for r in rects)
    y1 = max(r[1] + r[3] for r in rects)
    return [x0, y0, x1 - x0, y1 - y0]


class Geometry:
    def __init__(self, sw, sh, tw, th, max_zoom):
        self.sw, self.sh, self.tw, self.th, self.max_zoom = float(sw), float(sh), float(tw), float(th), max_zoom

    def max_window(self, aspect):
        if self.sw / self.sh > aspect:
            return self.sh * aspect, self.sh
        return self.sw, self.sw / aspect

    def window(self, need, aspect, tight=False):
        """The static crop of `aspect` covering rect `need`, or None when it cannot fit. A hold is never tighter
        than max_window / (max_zoom / PUNCH), a punch-in (tight) never tighter than max_window / max_zoom, so a
        punch-in always has room. Centred on the need, kept inside the source."""
        mw, mh = self.max_window(aspect)
        floor = mw / (self.max_zoom if tight else max(1.0, self.max_zoom / PUNCH))
        w = min(max(need[2], need[3] * aspect, floor), mw)
        h = w / aspect
        if need[2] > w + 1e-6 or need[3] > h + 1e-6:
            return None
        cx, cy = need[0] + need[2] / 2, need[1] + need[3] / 2
        x = min(max(cx - w / 2, 0.0), self.sw - w)
        y = min(max(cy - h / 2, 0.0), self.sh - h)
        if need[0] < x - 1e-6 or need[0] + need[2] > x + w + 1e-6 or need[1] < y - 1e-6 or need[1] + need[3] > y + h + 1e-6:
            return None
        return [round(x, 2), round(y, 2), round(w, 2), round(h, 2)]

    def transform(self, win, box):
        """native-builder x, y, scale (%) and crop (% of source) showing window `win` in sequence box `box`."""
        wx, wy, ww, wh = win
        bx, by, bw, bh = box
        s = bw / ww
        x = bx + bw / 2 - ((wx + ww / 2) - self.sw / 2) * s
        y = by + bh / 2 - ((wy + wh / 2) - self.sh / 2) * s
        crop = {"l": wx / self.sw * 100, "r": (self.sw - wx - ww) / self.sw * 100,
                "t": wy / self.sh * 100, "b": (self.sh - wy - wh) / self.sh * 100}
        return round(x, 2), round(y, 2), round(s * 100, 3), {k: round(max(v, 0.0), 3) for k, v in crop.items()}


# ---------------------------------------------------------------- planning

def load_beats(path):
    if not path:
        return [], []
    d = json.loads(Path(path).read_text())
    if isinstance(d, list):
        return sorted(float(t) for t in d), []
    return sorted(float(t) for t in d.get("beats", [])), sorted(float(t) for t in d.get("downbeats", []))


def need_for(frames, ids, sw, sh, t0, t1):
    rects = [padded(b, sw, sh) for f in frames if t0 <= f["t"] < t1 for b in f["boxes"] if b["id"] in ids]
    return union(rects) if rects else None


def boundaries(t0, t1, beats, step):
    """Cut candidates: beats inside the window, else a regular grid."""
    inside = [b for b in beats if t0 < b < t1]
    if inside:
        return inside
    out, t = [], t0 + step
    while t < t1 - 1e-6:
        out.append(round(t, 3))
        t += step
    return out


def holds(frames, ids, geo, aspect, t0, t1, cuts, min_hold):
    """Static holds covering every listed subject, cut only where needed and only at a cut candidate. None when a
    single segment between two candidates already cannot hold them all."""
    segs, start = [], t0
    while start < t1 - 1e-6:
        best = None
        for end in [c for c in cuts if c >= start + min_hold - 1e-6] + [t1]:
            n = need_for(frames, ids, geo.sw, geo.sh, start, end)
            w = geo.window(n, aspect) if n else None
            if w is None:
                break
            best = (end, w)
        if best is None:
            nxt = next((c for c in cuts if c > start + 1e-6), t1)
            n = need_for(frames, ids, geo.sw, geo.sh, start, nxt)
            w = geo.window(n, aspect) if n else None
            if w is None:
                return None
            best = (nxt, w)
        segs.append({"t0": start, "t1": best[0], "window": best[1]})
        start = best[0]
    return segs


def plan_treatments(frames, ids, geo, beats=(), downbeats=(), max_exclusion=4.0, min_hold=1.5):
    t0, t1 = frames[0]["t"], frames[-1]["t"] + 1e-3
    aspect = geo.tw / geo.th
    cuts = boundaries(t0, t1, beats, min_hold)
    out = []
    # 1. everyone in one frame (possibly several static holds)
    hs = holds(frames, set(ids), geo, aspect, t0, t1, cuts, min_hold)
    if hs is not None:
        for h in hs:
            out.append(dict(h, treatment="hold", subjects=list(ids), why="every tracked subject fits one static crop"))
        return punch_ins(out, frames, geo, aspect, downbeats)
    # 2. two subjects, portrait target: two stacked crops
    if len(ids) == 2 and aspect < 1:
        half = geo.tw / (geo.th / 2)
        wins = [geo.window(need_for(frames, {s}, geo.sw, geo.sh, t0, t1), half) for s in ids]
        if all(wins):
            ordered = sorted(zip(ids, wins), key=lambda p: p[1][0])          # left subject on top
            return [{"t0": t0, "t1": t1, "treatment": "split", "subjects": [s for s, _ in ordered],
                     "windows": [w for _, w in ordered], "why": "two subjects too far apart for one crop"}]
    # 3. cut between subjects on beats, round robin, each exclusion bounded
    if len(ids) >= 2:
        seg_max = max_exclusion / (len(ids) - 1)
        if seg_max >= min_hold:
            segs, start, ok = [], t0, True
            order = sorted(ids, key=lambda x: need_for(frames, {x}, geo.sw, geo.sh, t0, t1)[0])   # left to right
            last_shown = {x: t0 for x in order}
            while start < t1 - 1e-6:
                s = min(order, key=lambda x: (last_shown[x], order.index(x)))      # the one unseen longest
                limit = start + seg_max
                choices = [c for c in cuts if start + min_hold - 1e-6 <= c <= limit + 1e-6]
                end = min(t1, choices[-1] if choices else limit)
                on_beat = bool(choices) or end >= t1
                n = need_for(frames, {s}, geo.sw, geo.sh, start, end)
                w = geo.window(n, aspect) if n else None
                if w is None:
                    ok = False
                    break
                segs.append({"t0": start, "t1": end, "window": w, "treatment": "cut", "subjects": [s],
                             "why": "subjects too far apart for one crop: cut between them" + ("" if on_beat else " (off the beat: no beat inside the exclusion limit)")})
                last_shown[s] = end
                start = end
            if ok:
                return segs
    # 4. letterbox
    return [{"t0": t0, "t1": t1, "treatment": "letterbox", "subjects": list(ids), "window": [0, 0, geo.sw, geo.sh],
             "why": "no crop keeps the tracked subjects within the exclusion limit"}]


def punch_ins(segs, frames, geo, aspect, downbeats):
    """A tighter crop from a downbeat inside a long hold of one subject: a motivated punch-in, as a cut."""
    out = []
    for s in segs:
        db = [d for d in downbeats if s["t0"] + MIN_PUNCH_HOLD / 2 <= d <= s["t1"] - MIN_PUNCH_HOLD / 2]
        if len(s["subjects"]) != 1 or s["t1"] - s["t0"] < MIN_PUNCH_HOLD or not db:
            out.append(s)
            continue
        n = need_for(frames, set(s["subjects"]), geo.sw, geo.sh, db[0], s["t1"])
        if n:                                          # at most PUNCH times tighter than the hold, still covering
            w = max(n[2], n[3] * aspect, s["window"][2] / PUNCH)
            n = [n[0] + n[2] / 2 - w / 2, n[1] + n[3] / 2 - w / aspect / 2, w, w / aspect]
        tight = geo.window(n, aspect, tight=True) if n else None
        if not tight or tight[2] >= s["window"][2] - 1:
            out.append(s)
            continue
        out.append(dict(s, t1=db[0]))
        out.append(dict(s, t0=db[0], window=tight, treatment="punch_in", why=f"tighter on the downbeat at {db[0]:.2f} s"))
    return out


def to_plan(segs, geo, src, t_in, seq_start=0.0, fps=30.0, audio=False, path=None):
    """Native-builder plan: one picture item per segment (two for a split), static transforms only."""
    vids = []
    full = [0.0, 0.0, geo.tw, geo.th]
    for n, s in enumerate(segs, 1):
        a, b = round(seq_start + s["t0"] - t_in, 3), round(seq_start + s["t1"] - t_in, 3)
        base = {"kind": "clip", "src": src, "t0": a, "t1": b, "sourceIn": round(s["t0"], 3), "sourceOut": round(s["t1"], 3),
                "src_size": [geo.sw, geo.sh], **({"path": path} if path else {})}
        if s["treatment"] == "split":
            for k, (sid, w) in enumerate(zip(s["subjects"], s["windows"])):
                box = [0.0, k * geo.th / 2, geo.tw, geo.th / 2]
                x, y, sc, crop = geo.transform(w, box)
                vids.append(dict(base, id=f"reframe-{n}-{k + 1}", role="picture" if k == 0 else "panel", x=x, y=y,
                                 scale=sc, crop=crop, reframe={"treatment": "split", "subjects": [sid], "why": s["why"]}))
            continue
        if s["treatment"] == "letterbox":
            sc = min(geo.tw / geo.sw, geo.th / geo.sh)
            item = dict(base, x=geo.tw / 2, y=geo.th / 2, scale=round(sc * 100, 3))
        else:
            x, y, sc, crop = geo.transform(s["window"], full)
            item = dict(base, x=x, y=y, scale=sc)
        vids.append(dict(item, id=f"reframe-{n}", role="picture",
                         reframe={"treatment": s["treatment"], "subjects": s["subjects"], "why": s["why"]}))
    plan = {"size": [int(geo.tw), int(geo.th)], "fps": fps, "video": vids, "audio": []}
    if audio and segs:
        plan["audio"].append({"src": src, "t0": round(seq_start, 3), "t1": round(seq_start + segs[-1]["t1"] - t_in, 3),
                              "sourceIn": round(segs[0]["t0"], 3), "sourceOut": round(segs[-1]["t1"], 3), "role": "spine",
                              **({"path": path} if path else {})})
    return plan


# ---------------------------------------------------------------- verification

def windows_at(segs, t):
    for s in segs:
        if s["t0"] <= t < s["t1"]:
            return s, (s["windows"] if s["treatment"] == "split" else [s["window"]])
    return None, []


def check(frames, segs, ids, geo, max_exclusion=4.0, details=()):
    """Per tracked subject: the longest time out of frame, and whether every exclusion starts at a cut. A subject
    is in frame when its box centre is inside a visible window. Also: no pans (each segment is static)."""
    problems, report = [], {}
    cut_times = {round(s["t0"], 3) for s in segs}
    for sid in ids:
        runs, start, longest, drift = [], None, 0.0, []
        prev_t = None
        for f in frames:
            b = next((x for x in f["boxes"] if x["id"] == sid), None)
            seg, wins = windows_at(segs, f["t"])
            if b is None:
                subject_inside = True             # not detected in this frame: cannot be judged out of frame
            else:
                cx, cy = centre(b["box"])
                cx, cy = cx * geo.sw, cy * geo.sh
                subject_inside = any(w[0] <= cx <= w[0] + w[2] and w[1] <= cy <= w[1] + w[3] for w in wins)
            if not subject_inside and start is None:
                start = f["t"]
                if seg is not None and not any(abs(f["t"] - c) < 1e-6 or (prev_t is not None and prev_t < c <= f["t"]) for c in cut_times):
                    drift.append(round(f["t"], 3))
            if subject_inside and start is not None:
                runs.append((start, f["t"]))
                start = None
            prev_t = f["t"]
        if start is not None:
            runs.append((start, frames[-1]["t"]))
        longest = max((b - a for a, b in runs), default=0.0)
        report[sid] = {"longest_exclusion": round(longest, 3), "exclusions": len(runs), "drift": drift}
        if longest > max_exclusion + 1e-6:
            problems.append(f"{sid} is out of frame for {longest:.2f} s (limit {max_exclusion:g} s)")
        if drift:
            problems.append(f"{sid} leaves the frame without a cut at {drift[0]:.2f} s")
    pans = sum(1 for s in segs if s.get("pan"))
    for detail in details:
        if (not isinstance(detail, dict) or not review_time(detail.get("time"))
                or not isinstance(detail.get("name"), str) or not detail["name"].strip()):
            raise ReframeError("a protected detail needs a name, source time and source-pixel box")
        t = detail["time"]
        box = review_box(detail.get("box"))
        segment, windows = windows_at(segs, t)
        if segment is None:
            problems.append(f"{detail['name']} at source {t:g} s has no visible plan window")
        elif not any(inside(box, window) for window in windows):
            problems.append(f"{detail['name']} is cropped at source {t:g} s")
    return {"ok": not problems, "problems": problems, "subjects": report, "pans": pans}


def segments_from_plan(plan, geo, src):
    """Reconstruct static source windows from plan items (for `check`)."""
    by_time = {}
    for v in plan.get("video", []):
        if v.get("src") != src:
            continue
        s = v["scale"] / 100
        ww, wh = (geo.tw / s, geo.th / s)
        c = v.get("crop")
        if c:                                        # a split half: the crop is the window
            win = [c["l"] / 100 * geo.sw, c["t"] / 100 * geo.sh, geo.sw * (1 - (c["l"] + c["r"]) / 100),
                   geo.sh * (1 - (c["t"] + c["b"]) / 100)]
        else:
            cx = geo.sw / 2 - (v["x"] - geo.tw / 2) / s
            cy = geo.sh / 2 - (v["y"] - geo.th / 2) / s
            win = [cx - ww / 2, cy - wh / 2, ww, wh]
        key = (v["sourceIn"], v["sourceOut"])
        seg = by_time.setdefault(key, {"t0": v["sourceIn"], "t1": v["sourceOut"], "treatment": "split" if c else "hold", "windows": []})
        seg["windows"].append(win)
        seg["window"] = win
    return sorted(by_time.values(), key=lambda s: s["t0"])


# ---------------------------------------------------------------- CLI

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("plan", "check"):
        s = sub.add_parser(name)
        s.add_argument("--detections", required=True)
        s.add_argument("--clip", required=True)
        s.add_argument("--src-size", type=float, nargs=2, required=True, metavar=("W", "H"))
        s.add_argument("--target", required=True, help="e.g. 1080x1920 or 1920x1080")
        s.add_argument("--max-exclusion", type=float, default=4.0)
        s.add_argument("--min-presence", type=float, default=0.2)
        s.add_argument("--max-zoom", type=float, default=2.5)
        s.add_argument("--json", action="store_true")
    p = sub.choices["plan"]
    p.add_argument("--src", required=True, help="the plan's src for this clip")
    p.add_argument("--path")
    p.add_argument("--in", dest="t_in", type=float, required=True)
    p.add_argument("--out", dest="t_out", type=float, required=True)
    p.add_argument("--seq-start", type=float, default=0.0)
    p.add_argument("--beats")
    p.add_argument("--min-hold", type=float, default=1.5)
    p.add_argument("--fps", type=float, default=30.0)
    p.add_argument("--audio", action="store_true", help="add the clip's own audio as one continuous spine item")
    p.add_argument("--write", help="write the plan JSON here")
    c = sub.choices["check"]
    c.add_argument("--plan", required=True)
    c.add_argument("--protected-details", help="JSON list of {name, time, box} in source seconds and pixels")
    a = ap.parse_args(argv)
    try:
        tw, th = (float(x) for x in a.target.lower().split("x"))
        geo = Geometry(*a.src_size, tw, th, a.max_zoom)
        if a.cmd == "plan":
            frames = assign_ids(load_detections(a.detections, a.clip, a.t_in, a.t_out))
            ids = tracked(frames, a.min_presence)
            if not ids:
                raise ReframeError("no subject is tracked through enough of the window")
            beats, downbeats = load_beats(a.beats)
            segs = plan_treatments(frames, ids, geo, beats, downbeats, a.max_exclusion, a.min_hold)
            res = check(frames, segs, ids, geo, a.max_exclusion)
            plan = to_plan(segs, geo, a.src, frames[0]["t"], a.seq_start, a.fps, a.audio, a.path)
            out = {"subjects": ids, "treatments": segs, "check": res, "plan": plan}
            if a.write:
                Path(a.write).write_text(json.dumps(plan, indent=1) + "\n")
            if a.json:
                print(json.dumps(out, indent=1))
            else:
                for s in segs:
                    print(f"{s['t0']:7.2f}-{s['t1']:7.2f}  {s['treatment']:<9} {','.join(s['subjects']):<10} {s['why']}")
                for pr in res["problems"]:
                    print(f"PROBLEM: {pr}")
                print("reframe     : " + ("OK" if res["ok"] else "BREAKS A RULE"))
            return 0 if res["ok"] else 2
        plan = json.loads(Path(a.plan).read_text())
        items = [v for v in plan.get("video", []) if v.get("reframe")]
        if not items:
            raise ReframeError("the plan has no reframe items")
        src = items[0]["src"]
        lo, hi = min(v["sourceIn"] for v in items), max(v["sourceOut"] for v in items)
        frames = assign_ids(load_detections(a.detections, a.clip, lo, hi))
        ids = tracked(frames, a.min_presence)
        details = json.loads(Path(a.protected_details).read_text()) if a.protected_details else []
        if not isinstance(details, list):
            raise ReframeError("protected details must be a JSON list")
        res = check(frames, segments_from_plan(plan, geo, src), ids, geo, a.max_exclusion, details)
        print(json.dumps(res, indent=1) if a.json else "\n".join(res["problems"] + ["reframe     : " + ("OK" if res["ok"] else "BREAKS A RULE")]))
        return 0 if res["ok"] else 2
    except (ReframeError, DeliveryError, OSError, ValueError, KeyError) as e:
        print(f"reframe: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
