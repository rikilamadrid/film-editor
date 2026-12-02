#!/usr/bin/env python3
"""Cue sheet -> SFX stem. Standard library + ffmpeg only.

  sfx_cues.py --cues CUES.json --duration 6.5 --out stem.wav [--palette paper|digital-minimal|silent|PALETTE.json]
              [--extra-cues HAND.json] [--library DIR] [--seq-in 120.0] [--fps 30] [--seed 0] [--width 1920]
              [--target-lufs -30] [--dialogue-lufs -16] [--report stem.report.json] [--fragment stem.audio.json]

CUES is the renderer's cue sheet (`motion_render.swift --cues`): a JSON list of
  {frame, t (s), id, type, event, x?, sfx?: {event, cue, gain}}.
Events: draw-start, draw-end, marker, land, reveal-start, exit, camera-move-start, camera-move-end. `x` is the layer's
horizontal position (0..1, or pixels with --width). `sfx.cue` is a category name (see sfx_synth.py list) or "none";
`sfx.gain` is dB. Explicit tags win over the palette's mapping (a silent palette still refuses them unless it sets
allow_explicit). A hand-written list (--extra-cues) uses the same shape; the short form {t, cue, gain, duration, x} works too.

Outputs
  stem.wav            stereo, 48 kHz, 24-bit, exactly --duration long (to the sample); events land sample-accurately
  stem.report.json    events placed and dropped (with reasons), loudness, ducking hint
  stem.audio.json     {"audio": [ ... ]} a native_build.py plan fragment (src, t0, t1, sourceIn, sourceOut, gain, fin, fout,
                      role) placing the stem at --seq-in. role "secondary sfx" lands on the SECONDARY audio tier, which the
                      fragment's track_names hint renames SFX.

Rules, all in the palette JSON: event -> category map (draw-start..draw-end -> pen-draw of exactly that duration; marker -> pin;
land -> paper-land or tap; reveal-start -> tick or swell; camera moves -> air-soft, moves >= 1 s, one per 4 s), per-category
minimum spacing, a cap on onsets per second, round-robin variants (never the same twice in a row), +-1.5 dB gain humanisation,
+-3 % pitch (resampling), subtle equal-power pan (+-30 % of the layer's x), and a loudness target for the stem alone.
The stem is a designed-sound layer: SFX sit 12-20 dB under dialogue (references/sfx-vocabulary.md).
"""
import argparse
import json
import math
import random
import re
import subprocess
import sys
import tempfile
import wave
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sfx_synth as syn  # noqa: E402

SR = syn.SR

PALETTES = {
    "paper": {
        "name": "paper",
        "note": "tactile analogue: paper, pen, wood. Every sound has a job a viewer could physically picture.",
        "events": {
            "marker": {"cue": "pin", "gain_db": 0.0},
            "draw-start": {"cue": "pen-draw", "span_end": "draw-end", "default_span_s": 1.0, "gain_db": -2.0},
            "land": {"cue": "paper-land", "by_type": {"text": "tap", "label": "tap", "title": "tap", "caption": "tap",
                                                       "callout": "tap"}, "gain_db": 0.0},
            "reveal-start": {"cue": "tick", "by_type": {"title": "swell", "map": "swell", "chapter": "swell"}, "gain_db": -1.0},
            "camera-move-start": {"cue": "air-soft", "span_end": "camera-move-end", "min_span_s": 1.0, "gain_db": -2.0},
        },
        "min_spacing_ms": {"default": 120, "pen-draw": 0, "air-soft": 4000, "swell": 1500, "paper-land": 250},
        "max_per_second": 4, "gain_jitter_db": 1.5, "pitch_jitter": 0.03, "pan_width": 0.3,
        "target_short_term_lufs": -30.0, "max_peak_dbfs": -6.0, "allow_explicit": True, "variants": 4,
    },
    "digital-minimal": {
        "name": "digital-minimal",
        "note": "dry ticks and soft tones; no paper or pen.",
        "events": {
            "marker": {"cue": "tick", "gain_db": 0.0},
            "draw-start": {"cue": "tick", "gain_db": -3.0},
            "draw-end": {"cue": "tick", "gain_db": -7.0},
            "land": {"cue": "tap", "gain_db": -1.0},
            "reveal-start": {"cue": "tick", "by_type": {"title": "swell", "map": "swell", "chapter": "swell"}, "gain_db": -1.0},
        },
        "min_spacing_ms": {"default": 140, "swell": 1500},
        "max_per_second": 4, "gain_jitter_db": 1.5, "pitch_jitter": 0.03, "pan_width": 0.3,
        "target_short_term_lufs": -30.0, "max_peak_dbfs": -6.0, "allow_explicit": True, "variants": 4,
    },
    "silent": {
        "name": "silent", "note": "no SFX at all (a silent stem of the right length).", "events": {},
        "min_spacing_ms": {"default": 120}, "max_per_second": 4, "gain_jitter_db": 0.0, "pitch_jitter": 0.0,
        "pan_width": 0.3, "target_short_term_lufs": -30.0, "max_peak_dbfs": -6.0, "allow_explicit": False, "variants": 4,
    },
}
EVENTS = ("draw-start", "draw-end", "marker", "land", "reveal-start", "exit", "camera-move-start", "camera-move-end")


def load_palette(spec):
    if spec in PALETTES:
        return json.loads(json.dumps(PALETTES[spec]))
    p = json.loads(Path(spec).read_text())
    base = json.loads(json.dumps(PALETTES.get(p.get("extends", "paper"), PALETTES["paper"])))
    for k, v in p.items():
        if k in ("events", "min_spacing_ms") and isinstance(v, dict):
            base[k] = dict(base[k], **v) if p.get("merge", False) else v
        else:
            base[k] = v
    return base


# ---------------------------------------------------------------- cue normalisation
def norm_cues(items, fps=30.0, source="cues"):
    out = []
    for i, c in enumerate(items):
        c = dict(c)
        if "t" not in c or c["t"] is None:
            if "frame" in c:
                c["t"] = float(c["frame"]) / fps
            else:
                raise ValueError(f"{source}[{i}]: needs t or frame")
        c["t"] = float(c["t"])
        if "sfx" not in c and "cue" in c:
            c["sfx"] = {"cue": c["cue"], **({"gain": c["gain"]} if "gain" in c else {}),
                        **({"gain": c["gain_db"]} if "gain_db" in c else {})}
        c.setdefault("event", "manual")
        c["_src"] = f"{source}[{i}]"
        out.append(c)
    return out


def pan_of(c, width_px):
    if c.get("pan") is not None:
        return max(-1.0, min(1.0, float(c["pan"])))
    x = c.get("x")
    if x is None:
        return 0.0
    x = float(x)
    if x > 1.0:
        x = x / float(width_px)
    return max(-1.0, min(1.0, (x - 0.5) * 2.0))


def find_end(cues, i, end_event):
    s = cues[i]
    for j in range(i + 1, len(cues)):
        c = cues[j]
        if c["event"] == end_event and c["t"] >= s["t"] and (c.get("id") == s.get("id") or c.get("id") is None or s.get("id") is None):
            return c
    return None


def pick_cat(rule, ctype, rng):
    cat = rule.get("cue")
    for key, v in (rule.get("by_type") or {}).items():
        if ctype and key in str(ctype).lower():
            cat = v
            break
    if isinstance(cat, list):
        cat = cat[rng.randrange(len(cat))]
    return cat


# ---------------------------------------------------------------- planning
def plan_events(cues, pal, rng, width_px=1920):
    """Cues -> (events, dropped). Events: dict(t, cat, gain_db, span, explicit, id, event, pan)."""
    cues = sorted(cues, key=lambda c: c["t"])
    ev, dropped = [], []
    rules = pal.get("events", {})

    def drop(c, why):
        dropped.append({"t": c["t"], "id": c.get("id"), "event": c["event"], "reason": why})

    for i, c in enumerate(cues):
        tag = c.get("sfx") or {}
        explicit = bool(tag.get("cue") or tag.get("event"))
        if explicit and not pal.get("allow_explicit", True):
            drop(c, "palette refuses explicit tags")
            continue
        rule = None
        if tag.get("cue"):
            rule = {"cue": tag["cue"]}
            base_rule = rules.get(tag.get("event") or c["event"]) or {}
            for k in ("span_end", "default_span_s"):
                if k in base_rule:
                    rule[k] = base_rule[k]
            rule.setdefault("span_end", {"draw-start": "draw-end", "camera-move-start": "camera-move-end"}.get(c["event"]))
            rule["gain_db"] = 0.0
        else:
            rule = rules.get(tag.get("event") or c["event"])
        if not rule:
            if c["event"] not in ("draw-end", "camera-move-end", "manual"):
                drop(c, "no mapping in palette")
            continue
        cat = pick_cat(rule, c.get("type"), rng)
        if cat in (None, "none"):
            drop(c, "explicit none" if explicit else "palette maps to none")
            continue
        if cat not in syn.CATEGORIES:
            drop(c, f"unknown category {cat!r}")
            continue
        gain = float(rule.get("gain_db", 0.0)) + float(tag.get("gain", 0.0) or 0.0)
        span = None
        if cat in syn.ANY_LENGTH or (rule.get("span_end") and cat == "air-soft"):
            end_event = rule.get("span_end") or "draw-end"
            end = find_end(cues, i, end_event) if end_event else None
            if cat in syn.ANY_LENGTH:
                if end is not None:
                    span = end["t"] - c["t"]
                elif c.get("duration"):
                    span = float(c["duration"])
                else:
                    span = float(rule.get("default_span_s", 1.0))
                if span <= 0.02:
                    drop(c, "draw shorter than 20 ms")
                    continue
            else:                                                   # camera move: needs a real duration
                mv = (end["t"] - c["t"]) if end is not None else None
                if mv is None or (mv < float(rule.get("min_span_s", 1.0)) and not explicit):
                    drop(c, "camera move shorter than %.1f s or unterminated" % float(rule.get("min_span_s", 1.0)))
                    continue
        ev.append({"t": c["t"], "cat": cat, "gain_db": gain, "span": span, "explicit": explicit, "id": c.get("id"),
                   "event": c["event"], "pan": pan_of(c, width_px), "src": c["_src"]})
    return ev, dropped


def apply_density(ev, pal, dropped):
    """Greedy, explicit tags first then time order: per-category spacing and an onsets-per-second ceiling."""
    spacing = pal.get("min_spacing_ms", {})
    mps = int(pal.get("max_per_second", 4))
    kept = []
    for e in sorted(ev, key=lambda e: (not e["explicit"], e["t"])):
        gap = float(spacing.get(e["cat"], spacing.get("default", 120))) / 1000.0
        if any(k["cat"] == e["cat"] and abs(k["t"] - e["t"]) < gap - 1e-9 for k in kept):
            dropped.append({"t": e["t"], "id": e["id"], "event": e["event"], "reason": f"spacing < {gap * 1000:.0f} ms for {e['cat']}"})
            continue
        trial = sorted(k["t"] for k in kept) + [e["t"]]
        if any(sum(1 for t in trial if s <= t < s + 1.0 - 1e-9) > mps for s in trial):
            dropped.append({"t": e["t"], "id": e["id"], "event": e["event"], "reason": f"density > {mps} onsets/s"})
            continue
        kept.append(e)
    return sorted(kept, key=lambda e: e["t"])


# ---------------------------------------------------------------- library
class Library:
    def __init__(self, directory=None, base_seed=0, variants=4):
        self.base_seed, self.nvar, self.cache = base_seed, variants, {}
        self.files = {}
        self.dir = Path(directory) if directory else None
        if self.dir and (self.dir / "sfx-library.json").exists():
            for s in json.loads((self.dir / "sfx-library.json").read_text())["sounds"]:
                self.files.setdefault(s["category"], []).append(s)

    def count(self, cat):
        if cat in syn.ANY_LENGTH:
            return self.nvar
        if cat in self.files:
            return len(self.files[cat])
        return min(self.nvar, syn.BED_VARIANT_CAP) if cat in syn.LOOPS else self.nvar

    def get(self, cat, variant, duration=None, uid=0):
        if cat in syn.ANY_LENGTH:
            key = (cat, variant, round(duration * SR), uid)
            if key not in self.cache:
                seed = syn.category_seed(cat, variant, self.base_seed) ^ (uid & 0xFFFF)
                self.cache[key] = syn.render(cat, seed, duration)
            return self.cache[key]
        key = (cat, variant)
        if key not in self.cache:
            if cat in self.files:
                self.cache[key] = syn.read_wav(self.dir / self.files[cat][variant]["file"])[0][0]
            else:
                self.cache[key] = syn.render(cat, syn.category_seed(cat, variant, self.base_seed))
        return self.cache[key]


def resample(xs, ratio):
    """Playback-rate change by `ratio` (>1 = higher pitch, shorter) with 4-point Hermite interpolation."""
    n = len(xs)
    m = int(n / ratio)
    out = []
    for i in range(m):
        p = i * ratio
        k = int(p)
        f = p - k
        y0, y1, y2, y3 = xs[k - 1] if k > 0 else 0.0, xs[k], xs[k + 1] if k + 1 < n else 0.0, xs[k + 2] if k + 2 < n else 0.0
        c0, c1 = y1, 0.5 * (y2 - y0)
        c2 = y0 - 2.5 * y1 + 2 * y2 - 0.5 * y3
        c3 = 0.5 * (y3 - y0) + 1.5 * (y1 - y2)
        out.append(((c3 * f + c2) * f + c1) * f + c0)
    return out


# ---------------------------------------------------------------- render
def pick_variants(events, lib, rng):
    last = {}
    for e in events:
        n = lib.count(e["cat"])
        choices = [v for v in range(n) if v != last.get(e["cat"])] or [0]
        e["variant"] = choices[rng.randrange(len(choices))]
        last[e["cat"]] = e["variant"]


def write_stereo(path, left, right):
    buf = bytearray()
    for a, b in zip(left, right):
        for v in (a, b):
            i = int(round(max(-1.0, min(1.0, v)) * 8388607))
            buf += i.to_bytes(4, "little", signed=True)[:3]
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(3)
        w.setframerate(SR)
        w.writeframes(bytes(buf))


def render_stem(events, n, pal, lib, rng):
    L, R = [0.0] * n, [0.0] * n
    jit_db, pj = float(pal.get("gain_jitter_db", 1.5)), float(pal.get("pitch_jitter", 0.03))
    width = float(pal.get("pan_width", 0.3))
    for e in events:
        uid = zlib.crc32(f"{e['id']}|{e['t']:.4f}".encode())
        xs = lib.get(e["cat"], e["variant"], e["span"], uid)
        e["pitch"] = 1.0
        if e["cat"] not in syn.ANY_LENGTH and e["cat"] not in syn.LOOPS and pj > 0:
            e["pitch"] = 1.0 + pj * (2 * rng.random() - 1)
            xs = resample(xs, e["pitch"])
        e["gain_applied_db"] = e["gain_db"] + jit_db * (2 * rng.random() - 1)
        g = 10 ** (e["gain_applied_db"] / 20)
        theta = (max(-1.0, min(1.0, e["pan"] * width)) + 1.0) * math.pi / 4
        gl, gr = math.cos(theta) * math.sqrt(2) * g, math.sin(theta) * math.sqrt(2) * g
        start = int(round(e["t"] * SR))
        e["sample"] = start
        if start >= n:
            e["clipped"] = "starts after the end"
            continue
        e["samples"] = len(xs)
        fade = int(0.006 * SR)
        for i, v in enumerate(xs):
            j = start + i
            if j >= n:
                e["clipped"] = "cut at the graphic's end"
                break
            if j >= n - fade:                                       # never leave a click at the stem's end
                v *= max(0.0, (n - 1 - j) / fade)
            L[j] += v * gl
            R[j] += v * gr
    return L, R


def measure(path):
    return syn.ebur128(path)


def run(a, cues, extra=None, log=print):
    pal = load_palette(a["palette"])
    rng = random.Random(a.get("seed", 0) * 7919 + 17)
    fps = float(a.get("fps", 30))
    items = norm_cues(cues, fps, "cues") + (norm_cues(extra, fps, "extra") if extra else [])
    duration = a.get("duration")
    derived = duration is None
    if derived:
        duration = (max((c["t"] for c in items), default=0.0) + 1.0)
    n = int(round(duration * SR))
    lib = Library(a.get("library"), a.get("seed", 0), int(pal.get("variants", 4)))
    ev, dropped = plan_events(items, pal, rng, a.get("width", 1920))
    ev = apply_density(ev, pal, dropped)
    pick_variants(ev, lib, rng)
    L, R = render_stem(ev, n, pal, lib, rng)
    out = Path(a["out"])
    out.parent.mkdir(parents=True, exist_ok=True)
    target = float(a.get("target_lufs", pal.get("target_short_term_lufs", -30.0)))
    ceiling = float(pal.get("max_peak_dbfs", -6.0))
    loud = {"target_short_term_lufs": target, "applied_gain_db": 0.0, "capped_by_peak": False}
    pk = max(max((abs(v) for v in L), default=0.0), max((abs(v) for v in R), default=0.0))
    if ev and pk > 0 and syn.have_ffmpeg() and not a.get("no_normalise"):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td) / "pre.wav"
            write_stereo(tmp, L, R)
            _, smax, _ = measure(tmp)
        if smax is not None and smax > -70:
            gdb = target - smax
            peak_db = syn.db(pk) + gdb
            if peak_db > ceiling:
                gdb -= peak_db - ceiling
                loud["capped_by_peak"] = True
            g = 10 ** (gdb / 20)
            L, R = [v * g for v in L], [v * g for v in R]
            loud["applied_gain_db"] = round(gdb, 2)
    write_stereo(out, L, R)
    if syn.have_ffmpeg():
        integ, smax, tp = measure(out)
        loud.update({"integrated_lufs": integ, "short_term_max_lufs": smax, "true_peak_dbtp": tp})
    peak = max(max((abs(v) for v in L), default=0.0), max((abs(v) for v in R), default=0.0))
    loud["peak_dbfs"] = round(syn.db(peak), 2) if peak > 0 else None
    dl = a.get("dialogue_lufs")
    hint = {"note": "Stem is meant to sit 12-20 dB under dialogue and under music; dialogue overlap is not analysed here.",
            "loudest_events": [{"t": round(e["t"], 3), "category": e["cat"], "gain_db": round(e["gain_applied_db"], 2)}
                               for e in sorted((e for e in ev if "gain_applied_db" in e), key=lambda e: -e["gain_applied_db"])[:3]]}
    if dl is not None and loud.get("short_term_max_lufs") is not None:
        hint["dialogue_lufs"] = dl
        hint["stem_below_dialogue_lu"] = round(float(dl) - loud["short_term_max_lufs"], 1)
    report = {"palette": pal["name"], "duration_s": n / SR, "duration_derived_from_cues": derived, "samples": n,
              "sample_rate": SR, "events": [{k: (round(v, 4) if isinstance(v, float) else v) for k, v in e.items()
                                             if k in ("t", "sample", "cat", "variant", "event", "id", "explicit", "span",
                                                      "gain_applied_db", "pan", "pitch", "samples", "clipped", "src")}
                                            for e in ev],
              "dropped": dropped, "counts": {c: sum(1 for e in ev if e["cat"] == c) for c in sorted({e["cat"] for e in ev})},
              "loudness": loud, "ducking_hint": hint, "licence": syn.LICENCE,
              "honesty": "generated, designed sound; never present as a location recording"}
    rp = Path(a.get("report") or out.with_suffix(".report.json"))
    rp.write_text(json.dumps(report, indent=2) + "\n")
    seq_in = a.get("seq_in")
    frag = None
    if seq_in is not None:
        t0 = round(round(float(seq_in) * fps) / fps, 4)
        frames = round(n / SR * fps)
        if frames / fps > n / SR + 1e-6:
            frames -= 1
        t1 = round(t0 + frames / fps, 4)
        frag = {"audio": [{"src": str(out.resolve()), "t0": t0, "t1": t1, "sourceIn": 0, "sourceOut": round(t1 - t0, 4),
                           "gain": 0, "fin": 0, "fout": 0, "role": "secondary sfx"}],
                "track_names": {"secondary": "SFX"}}
        fp = Path(a.get("fragment") or out.with_suffix(".audio.json"))
        fp.write_text(json.dumps(frag, indent=2) + "\n")
    return report, frag


def main(argv=None):
    ap = argparse.ArgumentParser(description="Cue sheet -> stereo SFX stem + report + native_build audio[] fragment")
    ap.add_argument("--cues", required=True)
    ap.add_argument("--extra-cues")
    ap.add_argument("--duration", type=float, help="graphic length in seconds (default: last cue + 1 s)")
    ap.add_argument("--out", required=True, help="stem WAV")
    ap.add_argument("--palette", default="paper")
    ap.add_argument("--library", help="sfx-library.json directory (default: synthesise in memory, same sounds)")
    ap.add_argument("--seq-in", type=float, help="sequence time of the graphic's start; writes the audio[] fragment")
    ap.add_argument("--fps", type=float, default=30.0)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--width", type=float, default=1920, help="frame width when cue x is in pixels")
    ap.add_argument("--target-lufs", type=float, help="stem short-term max (default from palette, -30)")
    ap.add_argument("--dialogue-lufs", type=float)
    ap.add_argument("--no-normalise", action="store_true")
    ap.add_argument("--report")
    ap.add_argument("--fragment")
    a = ap.parse_args(argv)
    cues = json.loads(Path(a.cues).read_text())
    if isinstance(cues, dict):      # motion_render --cues writes {"version", "fps", "frames", "size", "events": [...]}
        cues = cues.get("events", cues.get("cues", []))
    extra = json.loads(Path(a.extra_cues).read_text()) if a.extra_cues else None
    if isinstance(extra, dict):
        extra = extra.get("events", extra.get("cues", []))
    args = {k: v for k, v in vars(a).items() if v is not None}
    try:
        rep, _ = run(args, cues, extra)
    except (ValueError, KeyError, OSError) as e:
        print(f"sfx_cues: {e}", file=sys.stderr)
        return 1
    ld = rep["loudness"]
    print(f"{len(rep['events'])} events, {len(rep['dropped'])} dropped; stem {rep['duration_s']:.3f} s, "
          f"short-term max {ld.get('short_term_max_lufs')} LUFS, peak {ld.get('peak_dbfs')} dBFS -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
