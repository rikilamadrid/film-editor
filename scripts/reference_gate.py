#!/usr/bin/env python3
"""Reference conformance gate (SPLICE 87 skill). Standard library only; reads JSON, never media.

Compares the measurements of a finished or rough export with the measurements of a reference film,
metric by metric, so an editor can see where a cut departs from the pace it set out to learn from.
Both inputs are fingerprint JSON written by reference_fingerprint.py (run the export with --review
and, when the real cut list is known, --cuts-file). The reference may instead be a pacing blueprint.

For each metric it reports the reference value, the render value, the tolerance, a result (PASS,
NEAR, MISS, or N/A when one side was not measured) and a plain-language hint about what to adjust.
A result says how closely numbers agree, nothing more: it is not a judgement of quality, and a MISS
can be the right choice for the story. The report keeps measured, to interpret and not available
apart, like the fingerprint report.

Usage:
  reference_gate.py REFERENCE.fingerprint.json RENDER.fingerprint.json OUT_DIR [--label NAME]
                    [--music-json RENDER_TRACK.music.json] [--reference-music-json REF.music.json]
                    [--tolerances FILE.json] [--tol METRIC=PASS,NEAR ...] [--strict]
  reference_gate.py --self-check BLUEPRINT_OR_FINGERPRINT.json RENDER.fingerprint.json OUT_DIR

  --self-check     compare the export with the blueprint it was cut to (the reference fingerprint run
                   with --blueprint SECONDS, or a bare blueprint JSON): duration, shots and pace per
                   section, black per section, intensity shape. A full fingerprint adds the global metrics.
  --music-json     music_analysis.py output for the export's track: cuts-on-beat is measured against it.
                   Without it, the beat figures embedded in the fingerprints are used when present.
  --tolerances     JSON {"metric": {"pass": x, "near": y}}; --tol does the same for one metric.
  --strict         exit 2 when any metric is a MISS (default: always exit 0 once the report is written).

Writes OUT_DIR/<label>.conformance.json and OUT_DIR/<label>.conformance.md. Local files only.
"""
import argparse, json, math, re, statistics, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
SCHEMA = 1
N_CURVE = 24          # sample points of each curve over normalised time
MIN_GRID_CONFIDENCE = 1.5   # music_analysis.py: below about 1.5 the beat grid is unreliable

# kind: "relative" compares |render/reference - 1|; "absolute" compares |render - reference|;
# "min" compares the render value itself against floors (correlations, where higher is closer).
# "floor" (relative only): the smallest absolute difference that still passes / is near, for small counts.
TOLERANCES = {
    "shot_changes_per_minute": {"kind": "relative", "pass": 0.15, "near": 0.30, "unit": ""},
    "median_shot_s":           {"kind": "relative", "pass": 0.15, "near": 0.30, "unit": " s"},
    "relative_spread":         {"kind": "absolute", "pass": 0.25, "near": 0.50, "unit": ""},
    "share_under_1s":          {"kind": "absolute", "pass": 0.10, "near": 0.20, "unit": ""},
    "share_over_4s":           {"kind": "absolute", "pass": 0.10, "near": 0.20, "unit": ""},
    "pacing_curve_correlation": {"kind": "min", "pass": 0.60, "near": 0.30, "unit": ""},
    "black_share":             {"kind": "absolute", "pass": 0.05, "near": 0.10, "unit": ""},
    "on_beat_share":           {"kind": "absolute", "pass": 0.15, "near": 0.30, "unit": ""},
    "integrated_lufs":         {"kind": "absolute", "pass": 2.0, "near": 4.0, "unit": " LUFS"},
    "loudness_range_lu":       {"kind": "absolute", "pass": 3.0, "near": 6.0, "unit": " LU"},
    "quiet_share":             {"kind": "absolute", "pass": 0.05, "near": 0.10, "unit": ""},
    "quiet_moments_per_minute": {"kind": "absolute", "pass": 1.0, "near": 2.0, "unit": ""},
    "loudness_curve_correlation": {"kind": "min", "pass": 0.50, "near": 0.20, "unit": ""},
    "text_frame_share":        {"kind": "absolute", "pass": 0.15, "near": 0.30, "unit": ""},
    # self-check (blueprint) metrics
    "duration_s":              {"kind": "relative", "pass": 0.02, "near": 0.05, "unit": " s"},
    "section_shots":           {"kind": "relative", "pass": 0.25, "near": 0.50, "unit": "", "floor": [1.0, 2.0]},
    "section_mean_shot_s":     {"kind": "relative", "pass": 0.20, "near": 0.40, "unit": " s"},
    "section_black_share":     {"kind": "absolute", "pass": 0.10, "near": 0.20, "unit": ""},
    "intensity_shape_correlation": {"kind": "min", "pass": 0.50, "near": 0.0, "unit": ""},
}
SHARES = {"share_under_1s", "share_over_4s", "black_share", "on_beat_share", "quiet_share",
          "text_frame_share", "section_black_share"}

QUALITY_NOTE = ("Conformance measures how closely the export's numbers follow the reference's. It is not a judgement "
                "of quality and does not know the story: a MISS can be the right decision, and a full row of PASS "
                "can still be a weak film. Decide by watching and listening.")


class GateError(Exception):
    pass


# ---------------------------------------------------------------- inputs

def load_json(path, what):
    p = Path(path)
    if not p.is_file():
        raise GateError(f"{what}: not a local file: {path}")
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except ValueError as e:
        raise GateError(f"{what}: not valid JSON ({str(e)[:120]})")


def is_fingerprint(d):
    return isinstance(d, dict) and isinstance(d.get("shots"), list) and isinstance(d.get("pacing"), dict) \
        and isinstance(d.get("source"), dict) and d["shots"]


def is_blueprint(d):
    return isinstance(d, dict) and isinstance(d.get("sections"), list) and "target_duration_s" in d


def tolerances(file=None, overrides=()):
    tol = {k: dict(v) for k, v in TOLERANCES.items()}
    extra = {}
    if file:
        extra = load_json(file, "tolerances")
        if not isinstance(extra, dict):
            raise GateError("tolerances: expected a JSON object of metric -> {pass, near}")
    for item in overrides:
        m = re.fullmatch(r"([a-z0-9_]+)=([-\d.]+),([-\d.]+)", item.strip())
        if not m:
            raise GateError(f"--tol {item!r}: expected METRIC=PASS,NEAR")
        extra[m.group(1)] = {"pass": float(m.group(2)), "near": float(m.group(3))}
    for k, v in extra.items():
        if k not in tol:
            raise GateError(f"unknown metric in tolerances: {k} (known: {', '.join(sorted(tol))})")
        if not isinstance(v, dict) or not all(isinstance(v.get(x), (int, float)) for x in ("pass", "near")):
            raise GateError(f"tolerance for {k}: needs numeric pass and near")
        tol[k]["pass"], tol[k]["near"] = float(v["pass"]), float(v["near"])
    return tol


# ---------------------------------------------------------------- measurements from a fingerprint

def quantile(xs, q):
    s = sorted(xs)
    if not s:
        return None
    pos = q * (len(s) - 1)
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def duration(fp):
    return float(fp["source"]["duration_s"])


def lengths(fp):
    return [float(s["duration"]) for s in fp["shots"] if s.get("duration")]


def shape(fp):
    """Shot-length distribution: median, relative spread (interquartile range over the median), shares."""
    ls = lengths(fp)
    med = statistics.median(ls)
    return {"median_shot_s": round(med, 2),
            "relative_spread": round((quantile(ls, 0.75) - quantile(ls, 0.25)) / med, 2) if med > 0 else None,
            "share_under_1s": round(sum(1 for x in ls if x < 1.0) / len(ls), 2),
            "share_over_4s": round(sum(1 for x in ls if x > 4.0) / len(ls), 2)}


def pacing_curve(fp, n=N_CURVE):
    """Log length of the shot on screen at n evenly spaced moments of normalised time (black counts as no shot)."""
    dur, out = duration(fp), []
    for k in range(n):
        t = (k + 0.5) / n * dur
        shot = next((s for s in fp["shots"] if s["start"] <= t < s["end"]), None)
        out.append(math.log(max(0.05, shot["duration"])) if shot else None)
    return out


def resample(values, n=N_CURVE):
    v = [x for x in (values or [])]
    if not v:
        return []
    out = []
    for k in range(n):
        a, b = int(k * len(v) / n), max(int(k * len(v) / n) + 1, int((k + 1) * len(v) / n))
        seg = [x for x in v[a:b] if x is not None]
        out.append(statistics.fmean(seg) if seg else None)
    return out


def pearson(a, b):
    pairs = [(x, y) for x, y in zip(a, b) if x is not None and y is not None]
    if len(pairs) < 3:
        return None
    xs, ys = [p[0] for p in pairs], [p[1] for p in pairs]
    mx, my = statistics.fmean(xs), statistics.fmean(ys)
    sx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    sy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if sx < 1e-9 or sy < 1e-9:
        return None
    return round(sum((x - mx) * (y - my) for x, y in pairs) / (sx * sy), 2)


def fifth_means(fp):
    """Overlap-weighted mean shot length in each fifth of normalised time."""
    dur, out = duration(fp), []
    for k in range(5):
        s, e = dur * k / 5, dur * (k + 1) / 5
        over = [(x["duration"], min(e, x["end"]) - max(s, x["start"])) for x in fp["shots"]]
        over = [(d, w) for d, w in over if w > 0]
        out.append(sum(d * w for d, w in over) / sum(w for _, w in over) if over else None)
    return out


def change_times(fp):
    return [s["start"] for s in fp["shots"][1:] if s.get("enters") in ("cut", "from black")]


def black_share(fp):
    return round(float(fp.get("black_total_s") or 0.0) / duration(fp), 3)


def on_beat(fp, music):
    """On-beat share of the fingerprint's picture changes against a beat grid, or the figure it already holds."""
    if music:
        from reference_fingerprint import beat_alignment   # same rule and tolerance as the fingerprint
        return beat_alignment(change_times(fp), music, float(fp["source"].get("fps") or 30.0))
    return ((fp.get("audio") or {}).get("cut_to_beat")) or None


def grid_confidence(fp, music):
    """Tempo confidence of the grid used for the beat figures; infinity when the source does not say."""
    m = music or ((fp.get("audio") or {}).get("music")) or {}
    c = m.get("tempo_confidence")
    return float(c) if isinstance(c, (int, float)) else float("inf")


def quiet_profile(fp):
    a = fp.get("audio")
    if not a:
        return None
    dur = duration(fp)
    q = a.get("quiet_moments") or []
    return {"quiet_share": round(sum(min(x["end"], dur) - x["start"] for x in q) / dur, 3),
            "quiet_moments_per_minute": round(60 * len(q) / dur, 2)}


def text_share(fp):
    t = fp.get("on_screen_text")
    if not t:
        return None
    return round(sum(1 for x in t if x.get("text")) / len(t), 2)


# ---------------------------------------------------------------- grading

def grade(metric, ref, val, tol):
    t = tol[metric]
    if val is None or (ref is None and t["kind"] != "min"):
        return "N/A", None
    if t["kind"] == "min":
        return ("PASS" if val >= t["pass"] else "NEAR" if val >= t["near"] else "MISS"), None
    if t["kind"] == "relative":
        if not ref:
            return "N/A", None
        d = abs(val / ref - 1)
        if t.get("floor"):
            gap = abs(val - ref)
            res = "PASS" if gap <= max(t["floor"][0], t["pass"] * abs(ref)) + 1e-9 else \
                "NEAR" if gap <= max(t["floor"][1], t["near"] * abs(ref)) + 1e-9 else "MISS"
            return res, round(d, 3)
    else:
        d = abs(val - ref)
    return ("PASS" if d <= t["pass"] + 1e-9 else "NEAR" if d <= t["near"] + 1e-9 else "MISS"), round(d, 3)


def tol_text(metric, tol):
    t = tol[metric]
    if t["kind"] == "min":
        return f"PASS at {t['pass']} or more, NEAR at {t['near']} or more"
    if t["kind"] == "relative":
        fl = t.get("floor")
        return (f"within {round(t['pass'] * 100)}% PASS, {round(t['near'] * 100)}% NEAR"
                + (f" (at least {fl[0]:g} PASS, {fl[1]:g} NEAR)" if fl else ""))
    if metric in SHARES:
        return f"within {round(t['pass'] * 100)} points PASS, {round(t['near'] * 100)} NEAR"
    return f"within {t['pass']}{t['unit']} PASS, {t['near']}{t['unit']} NEAR"


def row(metric, label, ref, val, tol, hint_fn, group, reason=None):
    result, diff = grade(metric, ref, val, tol)
    hint = ""
    if result in ("NEAR", "MISS"):
        hint = hint_fn(ref, val)
    elif result == "PASS":
        hint = "Close to the reference; nothing to adjust for this number."
    return {"metric": metric, "label": label, "group": group, "reference": ref, "render": val,
            "tolerance": {k: tol[metric][k] for k in ("kind", "pass", "near", "floor") if k in tol[metric]}, "tolerance_text": tol_text(metric, tol),
            "difference": diff, "result": result, "what_to_adjust": hint,
            **({"not_available": reason} if result == "N/A" else {})}


def more_less(ref, val, more, less):
    return more if val > ref else less


# ---------------------------------------------------------------- the two comparisons

def compare_fingerprints(ref, ren, tol, music=None, ref_music=None):
    rows = []
    rcpm, vcpm = ref["pacing"].get("shot_changes_per_minute"), ren["pacing"].get("shot_changes_per_minute")
    rows.append(row("shot_changes_per_minute", "Cut rate (shot changes per minute)", rcpm, vcpm, tol, lambda r, v: more_less(
        r, v, f"The export changes shot more often ({v} against {r} a minute): let some shots play longer, or combine "
              "neighbouring beats of action into one shot.",
              f"The export changes shot less often ({v} against {r} a minute): look for long holds that could be "
              "split with a cutaway or a detail, or tightened."), "pacing"))
    rs, vs = shape(ref), shape(ren)
    rows.append(row("median_shot_s", "Median shot length", rs["median_shot_s"], vs["median_shot_s"], tol, lambda r, v: more_less(
        r, v, f"The typical shot runs longer ({v} s against {r} s): trim heads and tails, cutting on the action.",
              f"The typical shot is shorter ({v} s against {r} s): give shots more air, especially where nothing new "
              "arrives after the cut."), "pacing"))
    rows.append(row("relative_spread", "Shot-length spread (interquartile range / median)", rs["relative_spread"],
                    vs["relative_spread"], tol, lambda r, v: more_less(
        r, v, "Shot lengths vary more than in the reference: the rhythm is more uneven. Even out the extremes if the "
              "steadiness of the reference is what you are after.",
              "Shot lengths are more uniform than the reference's: the rhythm may feel metronomic. Contrast a few long "
              "holds with short details."), "pacing"))
    rows.append(row("share_under_1s", "Share of shots under 1 s", rs["share_under_1s"], vs["share_under_1s"], tol, lambda r, v: more_less(
        r, v, f"More very short shots ({round(v * 100)}% against {round(r * 100)}%): extend or remove flash cuts that do "
              "not carry a beat of meaning.",
              f"Fewer very short shots ({round(v * 100)}% against {round(r * 100)}%): the reference punctuates with "
              "flashes; consider brief details where energy should rise."), "pacing"))
    rows.append(row("share_over_4s", "Share of shots over 4 s", rs["share_over_4s"], vs["share_over_4s"], tol, lambda r, v: more_less(
        r, v, f"More long holds ({round(v * 100)}% against {round(r * 100)}%): shorten holds that are not earning their time.",
              f"Fewer long holds ({round(v * 100)}% against {round(r * 100)}%): the reference lets some moments breathe; "
              "pick the strongest shots and hold them."), "pacing"))

    corr = pearson(pacing_curve(ref), pacing_curve(ren))
    rf, vf = fifth_means(ref), fifth_means(ren)

    def pacing_hint(r, v):
        gaps = [(abs(math.log(b / a)), k, a, b) for k, (a, b) in enumerate(zip(rf, vf)) if a and b]
        if not gaps:
            return "The pace rises and falls in different places from the reference; compare the fifths."
        _, k, a, b = max(gaps)
        return (f"The pace rises and falls in different places. It departs most in fifth {k + 1} ({k * 20}–{(k + 1) * 20}% "
                f"of the running time): shots there average {round(b, 1)} s against the reference's {round(a, 1)} s.")
    rows.append(row("pacing_curve_correlation", "Pacing curve over normalised time (correlation of shot length)", 1.0 if corr is not None else None,
                    corr, tol, pacing_hint, "pacing",
                    None if corr is not None else "one of the films has a constant pace (one shot, or equal shot lengths), so the curve has no shape to correlate"))
    rows[-1]["fifths_mean_shot_s"] = {"reference": [None if x is None else round(x, 2) for x in rf],
                                     "render": [None if x is None else round(x, 2) for x in vf]}

    rows.append(row("black_share", "Share of running time on black", black_share(ref), black_share(ren), tol, lambda r, v: more_less(
        r, v, "More time on black than the reference: shorten fades or title cards on black.",
              "Less time on black than the reference: the reference uses black as breathing space or for titles."), "pacing"))

    rb, vb = on_beat(ref, ref_music), on_beat(ren, music)
    rc, vc = grid_confidence(ref, ref_music), grid_confidence(ren, music)
    reason = None
    if not vb:
        reason = "the export has no beat grid: pass --music-json with music_analysis.py output for its track"
    elif not rb:
        reason = "the reference has no beat grid (no audio or no clear pulse in its fingerprint)"
    elif min(rc, vc) < MIN_GRID_CONFIDENCE:
        reason = (f"the beat grid is unreliable (tempo confidence {min(rc, vc)}, under {MIN_GRID_CONFIDENCE}): "
                  "no clear pulse, so on-beat shares would be noise")
        rb = vb = None
    r_on = rb["on_beat_share"] if rb else None
    v_on = vb["on_beat_share"] if vb else None
    rows.append(row("on_beat_share", "Cuts on the beat (share of picture changes)", r_on, v_on, tol, lambda r, v: more_less(
        r, v, f"More cuts land on the beat than in the reference ({round(v * 100)}% against {round(r * 100)}%): move some "
              "cuts to where the action or a phrase motivates them rather than every beat.",
              f"Fewer cuts land on the beat ({round(v * 100)}% against {round(r * 100)}%): where a cut is close to a beat "
              "and the action allows, let it land on it."), "music", reason if (r_on is None or v_on is None) else None))
    if vb and rb:
        rows[-1]["expected_by_chance"] = {"reference": rb.get("expected_by_chance") if rb else None,
                                          "render": vb.get("expected_by_chance")}
        rows[-1]["caveat"] = vb.get("caveat")

    ra, va = ref.get("audio") or {}, ren.get("audio") or {}
    no_audio = None if (ra and va) else ("the reference has no audio" if not ra else "the export has no audio")
    rows.append(row("integrated_lufs", "Integrated loudness", ra.get("integrated_lufs"), va.get("integrated_lufs"), tol, lambda r, v: more_less(
        r, v, f"The export is louder ({v} against {r} LUFS). Loudness is set by the delivery target first; use this only "
              "if matching the reference's level is the goal.",
              f"The export is quieter ({v} against {r} LUFS). Check the delivery target before raising it."), "sound", no_audio))
    rows.append(row("loudness_range_lu", "Loudness range", ra.get("lra_lu"), va.get("lra_lu"), tol, lambda r, v: more_less(
        r, v, "The export's dynamics swing wider than the reference's: compress gently or lift the quiet passages.",
              "The export is flatter than the reference: leave more contrast between quiet and loud passages."), "sound", no_audio))
    rq, vq = quiet_profile(ref), quiet_profile(ren)
    rows.append(row("quiet_share", "Share of running time that is quiet", rq and rq["quiet_share"], vq and vq["quiet_share"], tol, lambda r, v: more_less(
        r, v, "More of the export sits in quiet than the reference: check that each quiet stretch is a choice, not a gap.",
              "The export has less quiet than the reference: consider a held breath of silence or room tone before a key moment."), "sound", no_audio))
    rows.append(row("quiet_moments_per_minute", "Quiet moments per minute", rq and rq["quiet_moments_per_minute"],
                    vq and vq["quiet_moments_per_minute"], tol, lambda r, v: more_less(
        r, v, "Quiet moments come more often than in the reference: some may read as dropouts.",
              "Quiet moments come less often than in the reference: the reference pauses more."), "sound", no_audio))
    rl = (ref["pacing"].get("curves_per_second") or {}).get("loudness")
    vl = (ren["pacing"].get("curves_per_second") or {}).get("loudness")
    lc = pearson(resample(rl), resample(vl)) if rl and vl else None
    rows.append(row("loudness_curve_correlation", "Loudness shape over normalised time (correlation)", 1.0 if lc is not None else None, lc, tol,
                    lambda r, v: "Loud and quiet passages fall in different places from the reference: compare where the "
                                 "reference builds and where it drops.", "sound",
                    no_audio or (None if lc is not None else "a loudness curve is flat or missing, so it has no shape to correlate")))

    rt, vt = text_share(ref), text_share(ren)
    rows.append(row("text_frame_share", "On-screen text (share of sampled frames with text)", rt, vt, tol, lambda r, v: more_less(
        r, v, "More frames carry text than in the reference: consider fewer or shorter titles.",
              "Fewer frames carry text than in the reference: the reference leans on type; see if a title, label or "
              "caption would help."), "text",
        None if (rt is not None and vt is not None) else "OCR was not run on both films: re-run reference_fingerprint.py with --ocr (macOS)"))
    return rows


def blueprint_of(d):
    if is_blueprint(d):
        return d
    if is_fingerprint(d) and is_blueprint(d.get("blueprint")):
        return d["blueprint"]
    return None


def compare_blueprint(bp, ren, tol):
    rows = []
    target, dur = float(bp["target_duration_s"]), duration(ren)
    rows.append(row("duration_s", "Running time against the blueprint", target, round(dur, 2), tol, lambda r, v: more_less(
        r, v, f"The export runs {round(v - r, 1)} s long: tighten, or re-run the blueprint for the new length.",
              f"The export runs {round(r - v, 1)} s short: extend, or re-run the blueprint for the new length."), "blueprint"))
    scale = dur / target if target else 1.0
    intensity = (ren["pacing"].get("curves_per_second") or {}).get("intensity") or []
    r_int, v_int = [], []
    for k, sec in enumerate(bp["sections"]):
        s, e = sec["start_s"] * scale, sec["end_s"] * scale
        if k == len(bp["sections"]) - 1:
            e = dur
        over = [(x, min(e, x["end"]) - max(s, x["start"])) for x in ren["shots"]]
        over = [(x, w) for x, w in over if w > 0]
        count = round(sum(w / x["duration"] for x, w in over), 1) if over else 0.0
        mean = round(sum(x["duration"] * w for x, w in over) / sum(w for _, w in over), 2) if over else None
        blk = sum(max(0.0, min(e, b["end"]) - max(s, b["start"])) for b in ren.get("black_segments") or [])
        name = f"section {k + 1} ({round(s, 1)}–{round(e, 1)} s)"
        ref_mean = sec.get("reference_mean_shot_s")
        rows.append(row("section_shots", f"Shots in {name}", sec.get("suggested_shots"), count, tol, lambda r, v, n=name: more_less(
            r, v, f"{n.capitalize()} has more shots than the blueprint suggests ({v} against {r}): this part runs faster than planned.",
                  f"{n.capitalize()} has fewer shots than the blueprint suggests ({v} against {r}): this part runs slower than planned."),
            "blueprint"))
        rows.append(row("section_mean_shot_s", f"Mean shot length in {name}", ref_mean, mean, tol, lambda r, v, n=name: more_less(
            r, v, f"Shots in {n} average {v} s against the reference pace of {r} s: tighten them.",
                  f"Shots in {n} average {v} s against the reference pace of {r} s: let them play longer."), "blueprint",
            None if ref_mean else "the reference has no shot in this part"))
        rows.append(row("section_black_share", f"Black in {name}", sec.get("reference_black_share"), round(blk / max(1e-6, e - s), 2), tol,
                        lambda r, v, n=name: more_less(r, v, f"More black in {n} than the reference had: shorten the fade or card.",
                                                       f"Less black in {n} than the reference had there."), "blueprint"))
        r_int.append(sec.get("relative_intensity"))
        seg = intensity[int(s):max(int(s) + 1, int(e))]
        v_int.append(statistics.fmean(seg) if seg else None)
    c = pearson(r_int, v_int)
    rows.append(row("intensity_shape_correlation", "Intensity shape across the sections (correlation, 5 points)", 1.0 if c is not None else None,
                    c, tol, lambda r, v: "Intensity rises and falls in different sections from the blueprint. Five points make this "
                                         "a rough guide only.", "blueprint",
                    None if c is not None else "intensity is flat in the blueprint or the export, so it has no shape to correlate"))
    return rows


# ---------------------------------------------------------------- report

def limits(ref, ren, self_check):
    L = ["Every number inherits the limits of reference_fingerprint.py: cut detection is approximate in both directions, "
         "slow dissolves are not found, and bars and phrases are assumed."]
    for fp, who in ((ref, "reference"), (ren, "export")):
        if fp is not None and is_fingerprint(fp) and not (fp["pacing"].get("cuts") or {}).get("given"):
            L.append(f"The {who}'s shots were detected, not read from a cut list: its pacing figures are approximate"
                     + (" (pass --cuts-file with the timeline's cut list when fingerprinting your export)." if who == "export" else "."))
    L.append("Shot scale, composition, subject, cut motivation, continuity, sound quality and whether a choice serves the "
             "story are not measured. Those need eyes and ears.")
    if self_check:
        L.append("The blueprint is five equal parts of the reference scaled to the film; it has no real structure, so a "
                 "section MISS may only mean the story's turns fall elsewhere.")
    return L


def build(reference, render, tol, self_check=False, music=None, ref_music=None, label=None):
    if not is_fingerprint(render):
        raise GateError("render: not a fingerprint JSON from reference_fingerprint.py (no shots)")
    bp = blueprint_of(reference)
    if self_check and not bp:
        raise GateError("--self-check needs a blueprint: run reference_fingerprint.py on the reference with --blueprint SECONDS")
    if not self_check and not is_fingerprint(reference):
        if bp:
            self_check = True
        else:
            raise GateError("reference: neither a fingerprint nor a blueprint JSON")
    rows = []
    if self_check:
        rows += compare_blueprint(bp, render, tol)
    if is_fingerprint(reference):
        rows += compare_fingerprints(reference, render, tol, music, ref_music)
    counts = {k: sum(1 for r in rows if r["result"] == k) for k in ("PASS", "NEAR", "MISS", "N/A")}
    return {"schema": SCHEMA, "mode": "self-check" if self_check else "reference",
            "label": label or render.get("label") or "render",
            "reference": {"label": reference.get("label") if isinstance(reference, dict) else None,
                          "file": ((reference.get("source") or {}).get("file") if is_fingerprint(reference) else None),
                          "duration_s": duration(reference) if is_fingerprint(reference) else None,
                          "blueprint_target_s": bp["target_duration_s"] if bp and self_check else None},
            "render": {"label": render.get("label"), "file": render["source"].get("file"), "duration_s": duration(render)},
            "counts": counts, "metrics": rows,
            "interpret": [
                "Decide for each NEAR and MISS whether the departure serves this film. A number is a prompt to look, not an instruction.",
                "Look at the export's contact sheet and the timeline around any section the pacing rows point to before re-cutting.",
                "Sound rows describe level and quiet, not how the mix sounds: listen, or ask the director to.",
                "Record which differences you keep on purpose in editing/decisions.md, so the next gate run is read in that light."],
            "not_available": [{"metric": r["metric"], "label": r["label"], "reason": r.get("not_available") or "not measured"}
                              for r in rows if r["result"] == "N/A"],
            "limits": limits(reference if is_fingerprint(reference) else None, render, self_check),
            "quality_note": QUALITY_NOTE}


def fmt(v, metric):
    if v is None:
        return "–"
    if metric in SHARES:
        return f"{round(v * 100)}%"
    return f"{v}{TOLERANCES[metric]['unit']}"


def markdown(rep):
    c = rep["counts"]
    ref = rep["reference"]
    title = "Self-check against the blueprint" if rep["mode"] == "self-check" else "Conformance to a reference"
    L = [f"# {title}: {rep['label']}", "",
         f"Export: `{rep['render']['file']}` ({rep['render']['duration_s']} s). Reference: {ref['label'] or 'blueprint'}"
         + (f" ({ref['duration_s']} s)" if ref["duration_s"] else "")
         + (f"; blueprint for {ref['blueprint_target_s']} s" if ref["blueprint_target_s"] else "") + ".", "",
         f"{c['PASS']} PASS, {c['NEAR']} NEAR, {c['MISS']} MISS, {c['N/A']} not available.", "",
         f"> {rep['quality_note']}", "", "## Measured", "",
         "| Metric | Reference | Export | Tolerance | Result | What to adjust |", "|---|---|---|---|---|---|"]
    for r in rep["metrics"]:
        if r["result"] == "N/A":
            continue
        L.append(f"| {r['label']} | {fmt(r['reference'], r['metric'])} | {fmt(r['render'], r['metric'])} | {r['tolerance_text']} | "
                 f"**{r['result']}** | {r['what_to_adjust']} |")
    extra = [r for r in rep["metrics"] if r.get("fifths_mean_shot_s")]
    for r in extra:
        f = r["fifths_mean_shot_s"]
        L += ["", "Mean shot length by fifth of the running time (reference / export): "
              + "; ".join(f"{k + 1}: {a if a is not None else '–'} / {b if b is not None else '–'} s"
                          for k, (a, b) in enumerate(zip(f["reference"], f["render"]))) + "."]
    beat = next((r for r in rep["metrics"] if r["metric"] == "on_beat_share" and r.get("expected_by_chance")), None)
    if beat:
        ch = beat["expected_by_chance"]
        L += ["", f"Cuts on the beat by chance alone: about {fmt(ch['render'], 'on_beat_share')} for the export"
              + (f", {fmt(ch['reference'], 'on_beat_share')} for the reference" if ch["reference"] is not None else "") + ". "
              + (beat.get("caveat") or "")]
    L += ["", "## To interpret", ""] + [f"- {x}" for x in rep["interpret"]]
    L += ["", "## Not available", ""]
    L += [f"- {x['label']}: {x['reason']}." for x in rep["not_available"]] or ["- Every metric was measured on both sides."]
    L += [f"- {x}" for x in rep["limits"]] + [""]
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("reference"); ap.add_argument("render"); ap.add_argument("out")
    ap.add_argument("--self-check", action="store_true")
    ap.add_argument("--label"); ap.add_argument("--music-json"); ap.add_argument("--reference-music-json")
    ap.add_argument("--tolerances"); ap.add_argument("--tol", action="append", default=[])
    ap.add_argument("--strict", action="store_true")
    a = ap.parse_args(argv)
    try:
        tol = tolerances(a.tolerances, a.tol)
        reference = load_json(a.reference, "reference")
        render = load_json(a.render, "render")
        music = load_json(a.music_json, "music-json") if a.music_json else None
        ref_music = load_json(a.reference_music_json, "reference-music-json") if a.reference_music_json else None
        for m, what in ((music, "music-json"), (ref_music, "reference-music-json")):
            if m is not None and not (isinstance(m, dict) and isinstance(m.get("beats"), list) and "beat_period_s" in m):
                raise GateError(f"{what}: not music_analysis.py output (no beats)")
        rep = build(reference, render, tol, a.self_check, music, ref_music, a.label)
    except GateError as e:
        sys.exit(f"reference_gate: {e}")
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    label = re.sub(r"[^A-Za-z0-9._ -]+", "_", rep["label"]).strip(". ") or "render"
    (out / f"{label}.conformance.json").write_text(json.dumps(rep, indent=1))
    (out / f"{label}.conformance.md").write_text(markdown(rep))
    c = rep["counts"]
    print(f"{label} ({rep['mode']}): {c['PASS']} PASS, {c['NEAR']} NEAR, {c['MISS']} MISS, {c['N/A']} N/A "
          f"-> {out / (label + '.conformance.md')}")
    return 2 if a.strict and c["MISS"] else 0


if __name__ == "__main__":
    sys.exit(main())
