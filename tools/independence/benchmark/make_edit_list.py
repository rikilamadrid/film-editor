#!/usr/bin/env python3
"""Builds tools/independence/fixtures/benchmark001_edit.json (backend-neutral edit list) and sound_plan.json.

  make_edit_list.py --sources DIR [--out FIXTURE] [--plan SOUND_PLAN]

Reads the built source pack (picture sizes, runner tracks, map facts, music grid) and writes the whole film for BOTH
deliveries. The top-level arrays are the 16:9 edit exactly in the Wave 02 format, so a Wave 02 generator renders the
16:9 film unchanged; `variants.v9x16` holds the independently composed vertical edit (see the spec for new fields).
Deterministic: same sources, same bytes out.
"""
import argparse
import json
import math
import subprocess
import wave
from pathlib import Path

FPS = 30
INK, GROUND, CREAM = "#3A2330", "#F7E9EE", "#FBF6EC"
RED, PLUM, GREEN = "#C2452D", "#B04A86", "#2E8C77"
DISPLAY = {"font": "Chalkboard SE", "font_weight": "bold", "font_fallback": ["Marker Felt", "Avenir Next", "Helvetica"]}
EDITORIAL = {"font": "Charter", "font_style": "italic", "font_fallback": ["Georgia", "Times New Roman"]}
LABEL = {"font": "Avenir Next", "font_weight": "bold", "letter_spacing": 4, "font_fallback": ["Helvetica Neue", "Helvetica"]}
PLATE = {"fill": CREAM, "border": INK, "border_px": 4, "padding_px": 26, "radius_px": 22, "shadow": True}

PEOPLE = [("ana", "Ana", "the navigator"), ("beto", "Beto", "the driver"), ("chen", "Chen", "the photographer"), ("dara", "Dara", "the musician")]
PHOTOS = ["photo_pena", "photo_monserrate", "photo_regaleira", "photo_cabo", "photo_vale_roca", "photo_sunset_a", "photo_sunset_b", "photo_lisbon"]
CLIPS = ["street_run", "coast_dash", "stairs_climb", "waves", "tram", "kite"]
FORMATS = {"h16x9": (1920, 1080), "v9x16": (1080, 1920)}


def probe(p):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(p)], capture_output=True, text=True, check=True)
    w, h = map(int, r.stdout.strip().split(",")[:2])
    return w, h


def wav_dur(p):
    with wave.open(str(p)) as w:
        return w.getnframes() / w.getframerate()


def fr(t):
    f = round(t * FPS)
    assert abs(f - t * FPS) < 1e-6, f"time {t} is not frame aligned at {FPS} fps"
    return round(f / FPS, 6)


def r4(v): return round(v, 4)


# ---------------------------------------------------------------- reframe
def follow(track, t_in, dur, scale=1.0, step=0.25):
    """9:16 'cover' crop keyframes that keep the runner centred. Media fitted to the 1080x1920 frame by height is
    mw = 3.1605 frame widths wide; pan_x moves the media in frame widths (+ right)."""
    mw = (1920 * 1920 / 1080) / 1080 * scale
    pts = track["track"]
    def at(t):
        f = min(len(pts) - 1, max(0, round(t * FPS)))
        b = pts[f]
        return (b["x"] + b["w"] / 2) / 1920, (b["y"] + b["h"] / 2) / 1080
    n = max(1, round(dur / step))
    raw = [at(t_in + i * dur / n)[0] for i in range(n + 1)]
    sm = [sum(raw[max(0, i - 1):i + 2]) / len(raw[max(0, i - 1):i + 2]) for i in range(n + 1)]
    lim = (mw - 1) / 2
    kx = [{"t": r4(i * dur / n), "v": r4(max(-lim, min(lim, (0.5 - sm[i]) * mw))), "ease": "linear"} for i in range(n + 1)]
    # expected subject-in-crop ratio at every frame (linear interpolation of the keyframes)
    ok = 0; frames = int(dur * FPS)
    for k in range(frames):
        t = k / FPS; j = min(n - 1, int(t / (dur / n))); a, b = kx[j], kx[j + 1]
        u = (t - a["t"]) / (b["t"] - a["t"]); pan = a["v"] + (b["v"] - a["v"]) * u
        bb = pts[min(len(pts) - 1, round((t_in + t) * FPS))]
        left = (bb["x"] / 1920 - 0.5) * mw + 0.5 + pan; right = ((bb["x"] + bb["w"]) / 1920 - 0.5) * mw + 0.5 + pan
        ok += (left >= 0 and right <= 1)
    return {"scale": scale, "keyframes": {"scale": [{"t": 0, "v": scale}], "pan_x": kx}, "expected_subject_in_crop": r4(ok / frames)}


# ---------------------------------------------------------------- builders
class Edit:
    def __init__(self, key, src):
        self.key = key; self.W, self.H = FORMATS[key]; self.v = key == "v9x16"; self.src = src
        self.clips = []; self.titles = []; self.shapes = []; self.transitions = []; self.maps = []; self.media_extra = []

    def clip(self, **k):
        k["start"] = fr(k["start"]); k["duration"] = fr(k["duration"])
        self.clips.append(k); return k

    def title(self, id, text, start, dur, size, x, y, kind="display", color=INK, plate=False, entrance="pop", exit="fade", ent_d=0.3, **kw):
        f = {"display": DISPLAY, "editorial": EDITORIAL, "label": LABEL}[kind]
        t = {"id": id, "text": text, "track": "V3", "start": fr(start), "duration": fr(dur), **f, "size": size, "color": color, "pos": {"x": r4(x), "y": r4(y)},
             "entrance": {"type": entrance, "duration": ent_d}, "exit": {"type": exit, "duration": 0.3} if exit else None}
        if not exit: del t["exit"]
        if plate: t["plate"] = PLATE
        t.update(kw); self.titles.append(t); return t


def card_layout(e, media_ar, x, y, h):
    """pan/scale equivalent of layout for a 'contain'-fitted media (so a generator that ignores `layout` still places it)."""
    fitted_h = min(e.H, e.W / media_ar)
    return {"x": x, "y": y, "h": h}, r4(h * e.H / fitted_h)


def build(key, src, tracks, dims, facts, grid):
    e = Edit(key, src); W, H, V = e.W, e.H, e.v
    # --- background, 0-8 intros -------------------------------------------------
    e.clip(id="c_bg_a", media="bg_ground", track="V1", start=0, duration=8, fit="cover")
    for i, (pid, name, role) in enumerate(PEOPLE):
        t0 = 2 * i
        ar = dims["portrait_" + pid][0] / dims["portrait_" + pid][1]
        kf = ({"scale": [{"t": 0, "v": 1.0}, {"t": 2, "v": 1.06, "ease": "linear"}], "pan_x": [{"t": 0, "v": 0.0}], "pan_y": [{"t": 0, "v": -0.1}]} if V else
              {"scale": [{"t": 0, "v": 0.9}, {"t": 2, "v": 0.96, "ease": "linear"}], "pan_x": [{"t": 0, "v": 0.2}], "pan_y": [{"t": 0, "v": 0.0}]})
        e.clip(id=f"c_intro_{pid}", media="portrait_" + pid, track="V2", start=t0, duration=2, fit="contain", keyframes=kf,
               entrance={"type": "pop", "duration": 0.3}, anchor_event=f"intro_hit_{pid}")
        e.title(f"t_name_{pid}", name, t0, 2, 170 if V else 190, 0 if V else -0.2, 0.28 if V else -0.06, plate=False,
                entrance="slide_up", anchor_event=f"intro_hit_{pid}", role="character name (lower third)")
        e.title(f"t_role_{pid}", role.upper(), t0 + 0.2, 1.8, 54 if V else 52, 0 if V else -0.2, 0.37 if V else 0.08, kind="label", color=PLUM,
                entrance="fade", ent_d=0.25, exit=None, role="character role")
    # --- 8-15 map ---------------------------------------------------------------
    bm = "basemap_" + ("9x16" if V else "16x9")
    fb = facts["basemaps"]["9x16" if V else "16x9"]
    pl = facts["places"]; px = fb["places_px"]
    e.clip(id="c_map_base", media=bm, track="V1", start=8, duration=7, fit="contain",
           keyframes={"scale": [{"t": 0, "v": 1.0}, {"t": 7, "v": 1.08, "ease": "linear"}]})
    t_draw0, t_draw1 = 9.6, 12.6
    leg1, leg2 = facts["route"]["legs"][0]["great_circle_km"], facts["route"]["legs"][1]["great_circle_km"]
    t_sintra = fr(round((t_draw0 + (t_draw1 - t_draw0) * leg1 / (leg1 + leg2)) * FPS) / FPS)
    reach = {"Lisbon": 9.0, "Sintra": t_sintra, "Cabo da Roca": t_draw1}
    off = {"Lisbon": (0.0, 0.05), "Sintra": (0.0, -0.05), "Cabo da Roca": (-0.0, 0.05)} if not V else {"Lisbon": (0.0, 0.03), "Sintra": (0.0, -0.03), "Cabo da Roca": (0.0, 0.03)}
    poly = []
    for lon, lat in facts["route"]["polyline_lonlat"]:
        b = fb["bbox_lon0_lon1_lat0_lat1"]
        poly.append([r4((lon - b[0]) / (b[1] - b[0]) - 0.5), r4((b[3] - lat) / (b[3] - b[2]) - 0.5)])
    e.shapes.append({"id": "s_route", "kind": "polyline", "track": "V2", "start": 9.0, "duration": 6.0, "points": poly, "stroke": RED, "stroke_px": 10,
                     "dash_px": [26, 16], "draw": {"start": t_draw0, "end": t_draw1, "ease": "inOutSine"}, "label": "illustrative route (great-circle legs)"})
    for n, (cx, cy) in px.items():
        x, y = r4(cx / W - 0.5), r4(cy / H - 0.5)
        sid = n.lower().replace(" ", "_")
        e.shapes.append({"id": f"s_marker_{sid}", "kind": "ellipse", "track": "V2", "start": fr(reach[n] if n == "Lisbon" else round(reach[n] * FPS) / FPS), "duration": fr(15 - (reach[n] if n == "Lisbon" else round(reach[n] * FPS) / FPS)),
                         "pos": {"x": x, "y": y}, "size_px": [44, 44], "fill": PLUM if n != "Cabo da Roca" else GREEN, "stroke": CREAM, "stroke_px": 6,
                         "entrance": {"type": "pop", "duration": 0.25}, "anchor_event": f"map_reach_{sid}"})
        e.title(f"t_label_{sid}", n.upper(), (reach[n] if n == "Lisbon" else round(reach[n] * FPS) / FPS) + 0.1, 15 - ((reach[n] if n == "Lisbon" else round(reach[n] * FPS) / FPS)) - 0.1, 50 if V else 46,
                x + off[n][0], y + off[n][1], kind="label", plate=True, entrance="pop", exit=None, ent_d=0.25, role="map place label")
    e.title("t_map_head", "Lisbon to Cabo da Roca", 8.2, 6.6, 92 if V else 96, 0, -0.42 if V else -0.4, plate=True, entrance="slide_down", role="map heading")
    e.title("t_map_dist", f"{round(facts['route']['total_great_circle_km'])} km as the crow flies", t_draw0, 15 - t_draw0 - 0.2, 56, 0, 0.40 if V else 0.34, kind="editorial", plate=True,
            entrance="fade", exit=None, counter={"from": 0, "to": round(facts["route"]["total_great_circle_km"]), "suffix": " km as the crow flies", "start": t_draw0, "end": t_draw1},
            role="distance counter (animated number; static text is the fallback)")
    e.title("t_map_illus", "ILLUSTRATIVE ROUTE", 8.4, 6.4, 34, 0, 0.455 if not V else 0.455, kind="label", color=INK, entrance="fade", exit=None, ent_d=0.3, role="honesty label")
    e.maps.append({"id": "m_route", "start": 8, "duration": 7, "basemap": bm, "facts": "map/facts.json", "route_kind": "symbolic-illustrative",
                   "native_elements": ["s_route", "s_marker_lisbon", "s_marker_sintra", "s_marker_cabo_da_roca", "t_label_lisbon", "t_label_sintra", "t_label_cabo_da_roca", "t_map_dist"],
                   "attribution": {"text": "Made with Natural Earth (naturalearthdata.com), public domain.", "burned_into": bm, "visible": [8, 15]}})
    # --- 15-23 action with reframing -------------------------------------------
    shots = [("c_act_street", "street_run", 15.0, 2.5, 1.0), ("c_act_coast", "coast_dash", 17.5, 3.0, 1.5), ("c_act_stairs", "stairs_climb", 20.5, 2.5, 1.0)]
    for cid, m, st, du, tin in shots:
        c = e.clip(id=cid, media="clip_" + m, track="V1", start=st, **{"in": tin}, duration=du, audio=False, subject_track=f"footage/tracks/{m}.track.json")
        if V:
            rf = follow(tracks[m], tin, du)
            c["reframe"] = {"mode": "follow_subject", "track": f"footage/tracks/{m}.track.json", "in": tin, "sample_step": 0.25, "smoothing": "3-sample moving average",
                            "expected_subject_in_crop": rf["expected_subject_in_crop"], "crop_aspect": "9:16 from 16:9 by height (media 3.16 frame widths wide)"}
            c["fit"] = "cover"; c["keyframes"] = rf["keyframes"]
        else:
            c["fit"] = "cover"
    e.title("t_act_1", "Leave the city", 15.2, 2.1, 100 if V else 96, 0, -0.38 if V else -0.4, plate=True, entrance="slide_up", role="action caption 1")
    e.title("t_act_2", "Chase the sunset", 18.0, 2.4, 100 if V else 96, 0, -0.38 if V else -0.4, plate=True, entrance="slide_up", role="action caption 2")
    # --- 23-31 collage ----------------------------------------------------------
    e.clip(id="c_bg_b", media="bg_ground", track="V1", start=23, duration=8, fit="cover")
    cards = [("photo_pena", "photo", 0), ("clip_tram", "clip", 1), ("photo_cabo", "photo", 2), ("clip_waves", "clip", 3),
             ("photo_regaleira", "photo", 4), ("photo_vale_roca", "photo", 5), ("photo_monserrate", "photo", 6), ("photo_lisbon", "photo", 7)]
    rots = [-4, 3, 5, -3, 4, -5, 3, -2]
    for i, (m, kind, slot) in enumerate(cards):
        w_, h_ = dims[m]; ar = w_ / h_
        col, row = slot % 4, slot // 4
        if V:
            colv, rowv = slot % 2, slot // 2
            x = (-0.22, 0.22)[colv]; y = (-0.36, -0.12, 0.12, 0.36)[rowv]; hh = 0.22 if ar < 1 else 0.16
        else:
            x = (-0.33, -0.11, 0.11, 0.33)[col]; y = (-0.22, 0.22)[row] + (0.02 if ar > 1 else 0.0); hh = 0.40 if ar < 1 else 0.27
        lay, sc = card_layout(e, ar, x, y, hh); lay["rot"] = rots[i]
        t0 = 23 + i
        e.clip(id=f"c_card_{m}", media=m, track=f"V{2 + i % 2}", start=t0, duration=31 - t0, fit="contain", layout=lay,
               frame={"style": "polaroid", "border_px": 16, "bottom_border_px": 48 if kind == "photo" else 16, "color": CREAM, "shadow": True}, rotation=rots[i],
               keyframes={"scale": [{"t": 0, "v": sc}], "pan_x": [{"t": 0, "v": x}], "pan_y": [{"t": 0, "v": y}]},
               entrance={"type": "pop", "duration": 0.3}, anchor_event=f"card_{i + 1}", **({"in": 0, "audio": False} if kind == "clip" else {}))
    # --- 31-39 transitions, masks, match cuts -----------------------------------
    a = e.clip(id="c_tr_a", media="photo_sunset_a", track="V1", start=31.0, duration=2.2, fit="cover",
               keyframes={"scale": [{"t": 0, "v": 1.0}, {"t": 2.2, "v": 1.12, "ease": "linear"}], "pan_x": [{"t": 0, "v": 0.0}, {"t": 2.2, "v": -0.03 if not V else -0.25, "ease": "linear"}]})
    for cid, m, st, du, tin in [("c_tr_b", "street_run", 32.8, 2.3, 3.2), ("c_tr_c", "coast_dash", 34.9, 2.5, 2.0), ("c_tr_d", "waves", 36.6, 2.7, 1.8)]:
        c = e.clip(id=cid, media="clip_" + m, track="V1", start=st, **{"in": tin}, duration=du, audio=False, fit="cover")
        if m != "waves":
            c["subject_track"] = f"footage/tracks/{m}.track.json"
            if V:
                rf = follow(tracks[m], tin, du); c["keyframes"] = rf["keyframes"]
                c["reframe"] = {"mode": "follow_subject", "track": c["subject_track"], "in": tin, "expected_subject_in_crop": rf["expected_subject_in_crop"]}
    # sun-anchored push-out: sun disc of the plate lands on the waves clip's sun at the cut (see spec)
    sun_y = 0.0
    plate_media = "plate_sunset_tall" if V else "plate_sunset_wide"
    if V:
        kf = {"scale": [{"t": 0, "v": 1.0}, {"t": 6.3, "v": 1.06, "ease": "linear"}], "pan_y": [{"t": 0, "v": 0.0}]}
    else:
        kf = {"scale": [{"t": 0, "v": 1.25}, {"t": 1.5, "v": 1.0, "ease": "outSine"}, {"t": 6.3, "v": 1.05, "ease": "linear"}],
              "pan_y": [{"t": 0, "v": -0.082}, {"t": 1.5, "v": 0.0, "ease": "outSine"}]}
    e.clip(id="c_close_plate", media=plate_media, track="V1", start=38.7, duration=6.3, fit="cover", keyframes=kf, anchor_event="payoff")
    e.clip(id="c_scarf_match", media="scarf_swoosh", track="V3", start=32.6, duration=0.8, fit="cover", blend="normal",
           keyframes={"pan_x": [{"t": 0, "v": -0.7}, {"t": 0.4, "v": 0.0, "ease": "outSine"}, {"t": 0.8, "v": 0.7, "ease": "inSine"}]}, anchor_event="join_scarf")
    e.transitions += [
        {"id": "x_scarf", "from": "c_tr_a", "to": "c_tr_b", "type": "match_cut", "match": "scarf_graphic", "duration": 0.4, "overlay": "c_scarf_match",
         "fallback": "crossfade", "note": "the red scarf swoosh sweeps across the join; the runner's scarf in the next shot is the same red"},
        {"id": "x_whip", "from": "c_tr_b", "to": "c_tr_c", "type": "whip_pan", "direction": "left", "duration": 0.2, "motion_blur": True, "fallback": "slide_left",
         "note": "art direction avoids whip; implemented as a short paper-slide pan because the brief requires a whip-pan join"},
        {"id": "x_mask", "from": "c_tr_c", "to": "c_tr_d", "type": "mask_reveal", "mask": "matte_sun", "duration": 0.8, "softness_px": 24,
         "mask_keyframes": {"scale": [{"t": 0, "v": 0.05}, {"t": 0.8, "v": 3.2, "ease": "inOutSine"}]}, "fallback": "iris",
         "note": "the incoming shot is revealed through an expanding sun disc (luma matte, white reveals incoming)"},
        {"id": "x_sun", "from": "c_tr_d", "to": "c_close_plate", "type": "match_cut", "match": "sun_disc", "duration": 0.6, "fallback": "crossfade",
         "note": "sun disc of the waves clip (~y 443 px at the cut) lines up with the plate's sun, then the plate pushes out"},
    ]
    # --- 39-45 closing ----------------------------------------------------------
    e.title("t_end_title", "Eight Minutes\nto the Coast" if V else "Eight Minutes to the Coast", 41.0, 3.6, 150 if V else 120, 0, -0.30 if V else -0.30, plate=True, entrance="pop", ent_d=0.4,
            anchor_event="end_card", role="end card title")
    e.title("t_end_sub", "ANA · BETO · CHEN · DARA", 41.8, 2.8, 50 if V else 52, 0, -0.14 if V else -0.17, kind="label", color=INK, plate=True, entrance="slide_up", role="end card cast line")
    e.title("t_credits", "Photos: Wikimedia Commons (CC0) · Map: Natural Earth · Everything else original", 43.4, 1.6, 24 if V else 28, 0, 0.45, kind="editorial", entrance="fade", exit=None, role="source credits")
    return e


def sections():
    return [{"id": "intros", "start": 0, "end": 8}, {"id": "map", "start": 8, "end": 15}, {"id": "action", "start": 15, "end": 23},
            {"id": "collage", "start": 23, "end": 31}, {"id": "transitions", "start": 31, "end": 39}, {"id": "closing", "start": 39, "end": 45}]


def sound_plan(facts, tsintra):
    ev = [("intro_hit_ana", 0.0), ("intro_hit_beto", 2.0), ("intro_hit_chen", 4.0), ("intro_hit_dara", 6.0), ("cut_to_map", 8.0), ("map_reach_lisbon", 9.0),
          ("route_draw", 9.6), ("map_reach_sintra", tsintra), ("map_reach_cabo_da_roca", 12.6), ("cut_to_action", 15.0), ("cut_action_2", 17.5), ("cut_action_3", 20.5),
          ("cut_to_collage", 23.0), ("card_1", 23.0), ("card_3", 25.0), ("card_5", 27.0), ("card_7", 29.0), ("cut_to_transitions", 31.0), ("join_scarf", 33.0), ("join_whip", 35.0),
          ("join_mask", 37.0), ("payoff", 39.0), ("end_card", 41.0), ("end_card_cast", 41.8)]
    events = [{"id": i, "type": "cut" if i.startswith(("cut", "join", "intro")) else "reveal", "t": t, "label": i.replace("_", " ")} for i, t in ev]
    def cue(id, event, t, purpose, why, cat, rel="sync", off=0, gain=-6, **kw):
        c = {"id": id, "anchor": {"event": event, "t": t}, "purpose": purpose, "why": why, "relation": rel, "offset_ms": off, "gain_db": gain, "source": {"kind": "synth", "category": cat}}
        c.update(kw); return c
    cues = [
        cue("c01", "Ana graphic lands", 0.0, "impact", "first portrait card pops on the first downbeat", "paper-land", gain=-8),
        cue("c02", "Beto graphic lands", 2.0, "impact", "second card on the next downbeat", "paper-land", gain=-8),
        cue("c03", "Chen graphic lands", 4.0, "impact", "third card on the downbeat", "paper-land", gain=-8),
        cue("c04", "Dara graphic lands", 6.0, "impact", "fourth card on the downbeat", "paper-land", gain=-8),
        cue("c05", "cut to the map", 8.0, "transition", "page turn into the map section, leads the cut", "page-turn", "lead", 200, -9),
        cue("c06", "Lisbon marker drops", 9.0, "impact", "marker lands on the map", "pin", gain=-8),
        cue("c07", "route draws", 9.6, "texture", "felt-marker scratch follows the route line while it draws", "pen-draw", duration=3.0, gain=-14),
        cue("c08", "Sintra marker drops", tsintra, "texture", "route reaches Sintra (a lighter tap than the arrival)", "pin", gain=-8),
        cue("c09", "Cabo da Roca marker drops", 12.6, "impact", "route arrives at the westernmost point", "pin", gain=-7),
        cue("c10", "cut to the chase", 15.0, "transition", "air movement into the moving footage", "air-soft", "lead", 120, -12),
        cue("c11", "cut on motion 2", 17.5, "transition", "air movement under the second cut on motion", "air-soft", "lead", 100, -13),
        cue("c12", "cut on motion 3", 20.5, "transition", "air movement under the third cut on motion", "air-soft", "lead", 100, -13),
        cue("c13", "cut to the collage", 23.0, "transition", "page turn into the scrapbook", "page-turn", "lead", 200, -9),
        cue("c14", "first card pops", 24.0, "texture", "paper tap as the second card lands", "tap", gain=-12),
        cue("c15", "third card pops", 26.0, "texture", "paper tap as a card lands", "tap", gain=-12),
        cue("c16", "fifth card pops", 28.0, "texture", "paper tap as a card lands", "tap", gain=-12),
        cue("c17", "last card pops", 30.0, "texture", "paper tap as the last card lands", "tap", gain=-11),
        cue("c18", "scarf match cut", 33.0, "transition", "slide under the scarf swoosh join", "paper-slide", "lead", 250, -11),
        cue("c19", "whip pan", 35.0, "transition", "air movement on the whip pan", "air-soft", "lead", 80, -9),
        cue("c20", "mask reveal", 37.0, "reveal", "rising swell as the sun disc opens the next shot", "swell", "lead", 1400, -11),
        cue("c21", "music drops out", 38.5, "silence", "half a second of air before the payoff", None, duration=0.5, source={"kind": "silence"}),
        cue("c22", "payoff lands", 39.0, "impact", "soft low hit on the sunset payoff downbeat", "soft-impact", gain=-7),
        cue("c23", "end card stands up", 41.0, "impact", "title card stands up", "paper-land", gain=-9),
        cue("c24", "cast line", 41.8, "texture", "tap for the cast line", "tap", gain=-13),
    ]
    cues[20]["anchor"] = {"event": "drum drop-out before payoff", "t": 38.5}
    return {"fps": FPS, "rules": {"density_per_s": 1.0}, "events": events, "cues": cues,
            "_comment": "Benchmark 001 sound plan. Every cue is anchored to a picture event time (seconds on the 45 s timeline, both aspect ratios share one audio master). "
                        "Rule override density_per_s 1.0 (default 1.5) is deliberate: the collage section lands a card every second."}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sources", required=True)
    here = Path(__file__).resolve().parent
    ap.add_argument("--out", default=str(here.parent / "fixtures" / "benchmark001_edit.json"))
    ap.add_argument("--plan", default=str(here / "sound_plan.json"))
    a = ap.parse_args(); S = Path(a.sources)
    facts = json.loads((S / "map" / "facts.json").read_text())
    grid = json.loads((S / "audio" / "beat_grid.json").read_text())
    tracks = {m: json.loads((S / "footage" / "tracks" / f"{m}.track.json").read_text()) for m in ("street_run", "coast_dash", "stairs_climb")}
    dims = {}; media = [{"id": "bg_ground", "kind": "image", "file": "plates/paper_ground.png", "color_hint": GROUND}]
    for pid, _, _ in PEOPLE:
        f = S / "portraits" / f"portrait_{pid}.png"; dims["portrait_" + pid] = probe(f)
        media.append({"id": "portrait_" + pid, "file": f"portraits/portrait_{pid}.png", "kind": "image"})
    for m in CLIPS:
        sub = "footage" if m in ("street_run", "coast_dash", "stairs_climb") else "collage/clips"
        f = S / sub / f"{m}.mp4"; dims[m] = probe(f)
        media.append({"id": "clip_" + m, "file": f"{sub}/{m}.mp4", "kind": "video"})
        dims["clip_" + m] = dims[m]
    for p in PHOTOS:
        f = S / "collage" / "photos" / f"{p}.jpg"; dims[p] = probe(f)
        media.append({"id": p, "file": f"collage/photos/{p}.jpg", "kind": "image"})
    for n in ("sunset_wide", "sunset_tall", "scarf_swoosh", "matte_sun", "matte_diag"):
        media.append({"id": ("plate_" if n.startswith("sunset") else "") + n, "file": f"plates/{n}.png", "kind": "image", **({"alpha": True} if n == "scarf_swoosh" else {}), **({"role": "luma matte"} if n.startswith("matte") else {})})
    for k in ("16x9", "9x16"):
        media.append({"id": "basemap_" + k, "file": f"map/basemap_{k}.png", "kind": "image"})
    media.append({"id": "music", "file": "audio/music.wav", "kind": "audio"})
    plan = sound_plan(facts, round((9.6 + 3.0 * facts["route"]["legs"][0]["great_circle_km"] / facts["route"]["total_great_circle_km"]) * FPS) / FPS)
    sfx = []
    for c in plan["cues"]:
        s = c["source"]
        if s["kind"] != "synth": continue
        mid = f"sfx_{s['category']}"
        f = f"audio/sfx/{s['category']}/{s['category']}-01.wav"
        if not any(m["id"] == mid for m in media): media.append({"id": mid, "file": f, "kind": "audio"})
        d = wav_dur(S / f)
        d = min(d, c.get("duration", d))
        lead = c["offset_ms"] / 1000 if c["relation"] == "lead" else 0.0
        start = max(0.0, round((c["anchor"]["t"] - lead) * FPS) / FPS)
        sfx.append({"id": "sfx_" + c["id"], "media": mid, "track": "A2", "start": r4(start), "in": 0, "duration": r4(d), "gain_db": c["gain_db"], "cue": c["id"],
                    "anchor_event": c["anchor"]["event"], "anchor_t": c["anchor"]["t"], "relation": c["relation"], "offset_ms": c["offset_ms"]})
    h = build("h16x9", S, tracks, dims, facts, grid); v = build("v9x16", S, tracks, dims, facts, grid)
    music = {"id": "m_music", "media": "music", "track": "A1", "start": 0, "in": 0, "duration": 45, "gain_db": 0, "fade_in": 0.0, "fade_out": 0.3,
             "beat_grid": "audio/beat_grid.json", "duck": []}
    def pack(e):
        d = {"clips": e.clips, "titles": e.titles, "shapes": e.shapes, "maps": e.maps, "transitions": e.transitions}
        return d
    fx = {"_comment": "Benchmark 001 backend-neutral edit list (extends the Wave 02 format compatibly; new fields documented in docs/independence/benchmark-001-spec.md). "
                      "Times in seconds on the timeline, all frame-aligned at 30 fps. The top-level clips/titles/shapes/maps/transitions are the 16:9 edit; "
                      "variants.v9x16 replaces them for the independently composed 9:16 edit. media[].file paths are relative to the sources/ directory. "
                      "Generated by tools/independence/benchmark/make_edit_list.py.",
          "name": "Benchmark 001 - Eight Minutes to the Coast", "width": 1920, "height": 1080, "fps": FPS, "duration": 45,
          "sections": sections(), "media": media,
          "tracks": [{"id": "V1", "kind": "video"}, {"id": "V2", "kind": "video"}, {"id": "V3", "kind": "video"}, {"id": "A1", "kind": "audio"}, {"id": "A2", "kind": "audio"}],
          **pack(h), "music": music, "sfx": sfx, "sound_plan": "tools/independence/benchmark/sound_plan.json",
          "variants": {"v9x16": {"width": 1080, "height": 1920, "fps": FPS, "note": "independent composition: own crops (follow_subject keyframes), own type sizes, own map framing (basemap_9x16), own collage grid, own closing plate", **pack(v)}},
          "deliveries": [
              {"id": "h16x9", "width": 1920, "height": 1080, "fps": FPS, "variant": None, "file": "benchmark001_h16x9.mp4"},
              {"id": "v9x16", "width": 1080, "height": 1920, "fps": FPS, "variant": "v9x16", "file": "benchmark001_v9x16.mp4"}],
          "delivery_spec": {"container": "mp4", "video": {"codec": "h264", "profile": "high", "pix_fmt": "yuv420p", "fps": 30, "cfr": True, "color": "bt709 tv", "crf_or_bitrate": "CRF 18 or >= 12 Mbps (16:9), >= 10 Mbps (9:16)"},
                            "audio": {"codec": "aac", "bitrate_kbps": 320, "sample_rate": 48000, "channels": 2},
                            "loudness": {"preset": "youtube", "integrated_lufs_target": -16.5, "accepted": [-17.5, -16.0], "true_peak_dbtp_max": -2.0, "tool": "scripts/verify_export.py"},
                            "duration_s": 45.0, "duration_tolerance_s": 0.1, "black_frames": "none beyond 0.5 s anywhere", "master_optional": "ProRes 422 (not required)"},
          "reference_overlays": [{"id": "ref_endcard_16x9", "file": "reference-overlays/endcard_16x9.webm", "class": "externally-rendered", "replaces_native": "t_end_title+t_end_sub"},
                                 {"id": "ref_endcard_9x16", "file": "reference-overlays/endcard_9x16.webm", "class": "externally-rendered", "replaces_native": "t_end_title+t_end_sub (9:16)"},
                                 {"id": "ref_lower_third_ana", "file": "reference-overlays/lower_third_ana_16x9.webm", "class": "externally-rendered", "replaces_native": "t_name_ana+t_role_ana"}],
          "markers": [{"id": e["id"], "t": e["t"], "label": e["label"]} for e in plan["events"]]}
    # drop the None exit placeholders and null file
    Path(a.out).write_text(json.dumps(fx, indent=1, ensure_ascii=False) + "\n")
    Path(a.plan).write_text(json.dumps(plan, indent=1, ensure_ascii=False) + "\n")
    print(f"wrote {a.out} ({Path(a.out).stat().st_size} bytes), {a.plan}")


if __name__ == "__main__":
    main()
