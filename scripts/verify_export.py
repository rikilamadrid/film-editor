#!/usr/bin/env python3
"""Independent delivery QA of a rendered file (SPLICE 87 skill). Standard library + ffmpeg/ffprobe.

Checks what can be measured from the file itself, independently of Premiere's own report.
Hard FAILs exit 1. WARN needs a human look. INFO is context. Nothing leaves this machine; the QA
JPEGs are for the director, or for an agent session (any harness) only when cloud visual review is permitted for the project.

Usage:
  verify_export.py FILE OUT_DIR [--platform youtube|reel|square|none] [--width W --height H]
                   [--fps F] [--duration S --duration-tol 0.1] [--color bt709]
                   [--black-ok START-END] [--lufs-target LUFS] [--lufs-range LO HI] [--tp-limit -2]

Platform presets (overridable): youtube 1920x1080, reel 1080x1920, square 1080x1080; 30 fps; bt709.
Audio defaults (revised 2026-11-27, audio-aware brief): true peak FAIL above -2 dBTP (--tp-limit -1
restores the old limit); loudness target youtube -16.5 LUFS (accepted -17.5 to -16), reel/square -16
(accepted -17 to -15), none -16 (-17 to -15). Loudness outside the accepted range is a WARN (a
balance check, never a reason to push a limiter). --lufs-target T alone keeps the old T±1 range;
--lufs-range LO HI sets the range explicitly. For a timestamped audio problem list and the
pre-delivery audio gate run audio_qa.py.
--black-ok takes one range per flag; repeat it for several ranges (no comma lists).
Writes OUT_DIR/<stem>.qa.json, OUT_DIR/<stem>.qa.md and OUT_DIR/<stem>_qa_NN.jpg.
"""
import argparse, json, re, statistics, subprocess, sys, tempfile
from pathlib import Path

PLATFORMS = {"youtube": (1920, 1080), "reel": (1080, 1920), "square": (1080, 1080)}
LOUDNESS = {"youtube": (-16.5, -17.5, -16.0), "reel": (-16.0, -17.0, -15.0),   # target, low, high
            "square": (-16.0, -17.0, -15.0), "none": (-16.0, -17.0, -15.0)}


def sh(cmd, binary=False):
    p = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True)
    return p.returncode, (p.stdout if binary else p.stdout.decode(errors="replace")), p.stderr.decode(errors="replace")


def frac(s):
    try:
        n, d = str(s).split("/")
        return float(n) / float(d) if float(d) else 0.0
    except Exception:
        return 0.0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file"); ap.add_argument("out")
    ap.add_argument("--platform", default="none", choices=["youtube", "reel", "square", "none"])
    ap.add_argument("--width", type=int); ap.add_argument("--height", type=int)
    ap.add_argument("--fps", type=float); ap.add_argument("--duration", type=float)
    ap.add_argument("--duration-tol", type=float, default=0.1)
    ap.add_argument("--color", default="bt709")
    ap.add_argument("--black-ok", action="append", default=[], help="intentional black range START-END in seconds")
    ap.add_argument("--lufs-target", type=float, default=None, help="default by platform: youtube -16.5, reel/square -16")
    ap.add_argument("--lufs-range", type=float, nargs=2, metavar=("LO", "HI"), default=None,
                    help="accepted integrated range (default by platform; with only --lufs-target, target±1)")
    ap.add_argument("--tp-limit", type=float, default=-2.0, help="true-peak FAIL limit in dBTP (default -2; old default -1)")
    ap.add_argument("--edition-format", help="retention family for this export, such as YouTube 16:9")
    ap.add_argument("--edition-version", type=int, help="positive edit version within the retention family")
    a = ap.parse_args()
    if a.edition_format is not None or a.edition_version is not None:
        if not (a.edition_format and a.edition_format.strip() and a.edition_version and a.edition_version > 0):
            ap.error("give --edition-format and a positive --edition-version together")
    tgt, lo, hi = LOUDNESS[a.platform]
    if a.lufs_target is not None:
        tgt, lo, hi = a.lufs_target, a.lufs_target - 1.0, a.lufs_target + 1.0
    if a.lufs_range:
        lo, hi = sorted(a.lufs_range)
        if a.lufs_target is None:
            tgt = (lo + hi) / 2
    a.lufs_target, a.lufs_lo, a.lufs_hi = tgt, lo, hi
    f, out = Path(a.file), Path(a.out)
    if not f.is_file():
        sys.exit(f"no such file: {f}")
    edition = None
    if a.edition_format:
        from storage import sha256_file

        edition = {"format": a.edition_format.strip(), "version": f"v{a.edition_version:02d}", "sha256": sha256_file(f)}
    out.mkdir(parents=True, exist_ok=True)
    W, H = (a.width, a.height)
    if a.platform in PLATFORMS:
        pw, ph = PLATFORMS[a.platform]
        W, H = W or pw, H or ph
    fps_t = a.fps or (30.0 if a.platform != "none" else None)
    ok_ranges = []
    for r in a.black_ok:
        s, _, e = r.partition("-")
        ok_ranges.append((float(s), float(e)))

    res = []  # (level, check, detail)
    add = lambda lvl, chk, det: res.append({"level": lvl, "check": chk, "detail": det})

    # ---- container / stream spec
    rc, o, e = sh(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(f)])
    if rc:
        add("FAIL", "probe", e.strip()[-300:]); return finish(f, out, res, {})
    pj = json.loads(o)
    v = next((s for s in pj["streams"] if s.get("codec_type") == "video"), None)
    au = next((s for s in pj["streams"] if s.get("codec_type") == "audio"), None)
    dur = float(pj["format"].get("duration") or 0)
    spec = {"duration": dur, "size": None}
    if not v:
        add("FAIL", "video stream", "none"); return finish(f, out, res, spec)
    w, h = int(v["width"]), int(v["height"])
    rot = 0
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            rot = int(round(float(sd["rotation"])))
    spec.update({"size": [w, h], "rotation": rot, "codec": v.get("codec_name"), "profile": v.get("profile"),
                 "pix_fmt": v.get("pix_fmt"), "r_frame_rate": v.get("r_frame_rate"), "avg_frame_rate": v.get("avg_frame_rate"),
                 "nb_frames": v.get("nb_frames"), "sar": v.get("sample_aspect_ratio"),
                 "color": {k: v.get(k) for k in ("color_range", "color_space", "color_transfer", "color_primaries")},
                 "audio": None if not au else {"codec": au.get("codec_name"), "sample_rate": int(au.get("sample_rate") or 0), "channels": au.get("channels")}})
    if W and H:
        add("PASS" if (w, h) == (W, H) else "FAIL", "resolution", f"{w}x{h} (expected {W}x{H})")
    else:
        add("INFO", "resolution", f"{w}x{h}")
    if rot:
        add("FAIL", "rotation metadata", f"{rot}° display matrix on a delivery file; players may rotate it")
    sar = v.get("sample_aspect_ratio")
    add("PASS" if sar in (None, "1:1", "0:1", "N/A") else "FAIL", "pixel aspect", f"SAR {sar or 'unset'}")
    r, avg = frac(v.get("r_frame_rate")), frac(v.get("avg_frame_rate"))
    if fps_t:
        good = abs(r - fps_t) < 0.01 and abs(avg - fps_t) < 0.01
        add("PASS" if good else "FAIL", "frame rate", f"r={v.get('r_frame_rate')} avg={v.get('avg_frame_rate')} (expected {fps_t:g})")
    else:
        add("INFO" if abs(r - avg) < 0.01 else "WARN", "frame rate", f"r={v.get('r_frame_rate')} avg={v.get('avg_frame_rate')}")
    if a.duration is not None:
        add("PASS" if abs(dur - a.duration) <= a.duration_tol else "FAIL", "duration", f"{dur:.3f}s (expected {a.duration}±{a.duration_tol})")
    else:
        add("INFO", "duration", f"{dur:.3f}s, {v.get('nb_frames')} frames")
    col = spec["color"]
    tags = [col.get("color_space"), col.get("color_transfer"), col.get("color_primaries")]
    if all(t == a.color for t in tags):
        add("PASS", "colour tags", f"{a.color}/{a.color}/{a.color}, range {col.get('color_range')}")
    elif any(t in (None, "unknown") for t in tags):
        add("WARN", "colour tags", f"untagged or partly tagged: {col}")
    else:
        add("FAIL", "colour tags", f"{col} (expected {a.color})")
    add("PASS" if v.get("pix_fmt") == "yuv420p" else "WARN", "pixel format", f"{v.get('pix_fmt')} (delivery norm yuv420p)")
    add("INFO", "codec", f"{v.get('codec_name')} {v.get('profile')}, {int(pj['format'].get('bit_rate') or 0) / 1e6:.1f} Mb/s")
    if not au:
        add("WARN", "audio stream", "none (intended silent deliverable?)")
    else:
        sa = spec["audio"]
        add("PASS" if sa["sample_rate"] == 48000 and sa["channels"] == 2 else "WARN", "audio format",
            f"{sa['codec']} {sa['sample_rate']} Hz, {sa['channels']} ch (expected 48000 Hz stereo)")

    # ---- full decode
    rc, _, e = sh(["ffmpeg", "-nostdin", "-v", "error", "-i", str(f), "-f", "null", "-"])
    errs = [l for l in e.splitlines() if l.strip()]
    add("PASS" if rc == 0 and not errs else "FAIL", "decode", f"{len(errs)} error line(s)" + (f": {errs[0][:120]}" if errs else ""))

    # ---- black / freeze
    rc, _, e = sh(["ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-v", "info", "-i", str(f), "-an",
                   "-vf", "blackdetect=d=0.1:pix_th=0.10,freezedetect=n=-60dB:d=1", "-f", "null", "-"])
    blacks = [(float(s), float(x)) for s, x in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", e)]
    inside = lambda s, x: any(s >= lo - 0.1 and x <= hi + 0.1 for lo, hi in ok_ranges)
    if not blacks:
        add("PASS", "black frames", "none ≥ 0.1 s")
    for s, x in blacks:
        if inside(s, x):
            add("INFO", "black frames", f"{s:.2f}–{x:.2f}s inside an intentional range")
        elif s < 0.05 or x > dur - 0.05:
            add("WARN", "black frames", f"{s:.2f}–{x:.2f}s at the {'head' if s < 0.05 else 'tail'}: intended fade? pass --black-ok if so")
        else:
            add("FAIL", "black frames", f"{s:.2f}–{x:.2f}s ({x - s:.2f}s) inside the programme: unintended gap?")
    fs = [float(x) for x in re.findall(r"freeze_start: ([\d.]+)", e)]
    fe = [float(x) for x in re.findall(r"freeze_end: ([\d.]+)", e)]
    for i, s in enumerate(fs):
        x = fe[i] if i < len(fe) else dur
        if not any(s >= bs - 0.1 and x <= be + 0.1 for bs, be in blacks):
            add("INFO", "frozen picture", f"{s:.2f}–{x:.2f}s (still image, freeze-frame or stalled render?)")

    # ---- audio: loudness, true peak, silence, abrupt jumps
    if au:
        with tempfile.TemporaryDirectory() as td:
            mf = Path(td) / "m.txt"
            rc, _, e = sh(["ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-v", "info", "-i", str(f), "-vn",
                           "-af", f"ebur128=peak=true:metadata=1,ametadata=mode=print:key=lavfi.r128.M:file='{mf}',silencedetect=n=-50dB:d=0.3",
                           "-f", "null", "-"])
            mtxt = mf.read_text() if mf.exists() else ""
        I = re.findall(r"I:\s+(-?[\d.]+) LUFS", e)
        tp = re.findall(r"True peak:\s*\n\s*Peak:\s+(-?[\d.]+|-inf) dBFS", e)
        I = float(I[-1]) if I else None
        tpv = float(tp[-1]) if tp and tp[-1] != "-inf" else None
        spec["integrated_lufs"], spec["true_peak_dbtp"] = I, tpv
        if tpv is None:
            add("WARN", "true peak", "not measured (silent?)")
        else:
            add("PASS" if tpv <= a.tp_limit else "FAIL", "true peak", f"{tpv:.1f} dBTP (limit {a.tp_limit:g})")
        if I is not None:
            d = I - a.lufs_target
            inside = a.lufs_lo - 0.05 <= I <= a.lufs_hi + 0.05
            add("INFO" if inside else "WARN", "loudness",
                f"{I:.1f} LUFS integrated ({d:+.1f} LU vs {a.lufs_target:g} target, accepted {a.lufs_lo:g} to {a.lufs_hi:g}; "
                "fix with a gain change after the mix, not a limiter push)")
        sil = list(zip([float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", e)],
                       [float(x) for x in re.findall(r"silence_end: ([\d.]+)", e)]))
        for s, x in sil:
            if s > 0.5 and x < dur - 0.5:
                add("WARN", "audio silence", f"{max(s, 0):.2f}–{x:.2f}s below -50 dBFS inside the programme: dropout or intended?")
        # momentary loudness series -> abrupt changes
        pts, ser = None, []
        for line in mtxt.splitlines():
            m = re.search(r"pts_time:(\S+)", line)
            if m:
                pts = float(m.group(1))
            m = re.search(r"lavfi\.r128\.M=(\S+)", line)
            if m and pts is not None:
                try:
                    ser.append((pts, max(-70.0, float(m.group(1)))))
                except ValueError:
                    pass
        buckets = {}
        for t, mv in ser:
            buckets.setdefault(round(t, 1), mv)
        ts = sorted(buckets)
        jumps, last = [], -9
        for t in ts:
            if t < 0.8 or t > dur - 0.5:  # momentary window (0.4 s) is still filling at the head
                continue
            prev = buckets.get(round(t - 0.4, 1))
            if prev is None:
                continue
            dlt = buckets[t] - prev
            if abs(dlt) >= 12 and max(buckets[t], prev) > -45 and t - last > 1.0:
                jumps.append((t, dlt)); last = t
        for t, dlt in jumps[:12]:
            add("INFO", "abrupt audio change", f"{t:.1f}s: {dlt:+.0f} LU within 0.4 s (hard cut, intended accent, or missing fade?)")
        if not jumps:
            add("PASS", "abrupt audio change", "none ≥ 12 LU within 0.4 s")

    # ---- colour consistency (mean colour every ~2 s)
    step = 2.0 if dur > 8 else max(dur / 4, 0.5)
    rc, raw, e = sh(["ffmpeg", "-nostdin", "-v", "error", "-i", str(f), "-an",
                     "-vf", f"fps=1/{step},scale=1:1:flags=area,format=rgb24", "-f", "rawvideo", "-"], binary=True)
    samples = []
    for i in range(len(raw) // 3):
        R, G, B = raw[3 * i:3 * i + 3]
        samples.append({"t": round(i * step, 1), "luma": round(0.2126 * R + 0.7152 * G + 0.0722 * B, 1),
                        "rb": R - B, "chroma": max(R, G, B) - min(R, G, B)})
    spec["colour_samples"] = samples
    lit = [s for s in samples if s["luma"] > 20]
    if len(lit) >= 3:
        ml, mrb = statistics.median(s["luma"] for s in lit), statistics.median(s["rb"] for s in lit)
        outl = [s for s in lit if abs(s["luma"] - ml) > 30 or abs(s["rb"] - mrb) > 25]
        if outl:
            for s in outl[:8]:
                add("INFO", "colour consistency", f"{s['t']}s differs from the programme median (luma {s['luma']} vs {ml:.0f}, R−B {s['rb']} vs {mrb:.0f}): intended look change or a mismatch?")
        else:
            add("PASS", "colour consistency", f"{len(lit)} samples within luma ±30 / R−B ±25 of median (luma {ml:.0f}, R−B {mrb:.0f})")
    else:
        add("INFO", "colour consistency", "too few lit samples to compare")

    # ---- QA frames (local only)
    shots = []
    for i in range(6):
        t = dur * (i + 0.5) / 6
        jp = out / f"{f.stem}_qa_{i + 1:02d}.jpg"
        rc, _, _ = sh(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{t:.3f}", "-i", str(f), "-frames:v", "1",
                       "-vf", "scale=480:480:force_original_aspect_ratio=decrease", "-q:v", "5", str(jp)])
        if rc == 0:
            shots.append({"t": round(t, 2), "file": jp.name})
    spec["qa_frames"] = shots
    return finish(f, out, res, spec, edition)


def finish(f, out, res, spec, edition=None):
    identity = {}
    if edition is not None:
        from storage import sha256_file

        digest = sha256_file(f)
        if edition["sha256"] != digest:
            res.append({"level": "FAIL", "check": "export identity", "detail": "file changed during QA"})
        else:
            identity = {"sha256": digest, "edition": {k: edition[k] for k in ("format", "version")}}
    fails = [r for r in res if r["level"] == "FAIL"]
    warns = [r for r in res if r["level"] == "WARN"]
    verdict = "FAIL" if fails else ("PASS with warnings" if warns else "PASS")
    (out / f"{f.stem}.qa.json").write_text(json.dumps({"file": str(f), "verdict": verdict, "results": res, "spec": spec,
                                                       **identity}, indent=1))
    lines = [f"# QA: {f.name}", "", f"Verdict: **{verdict}** ({len(fails)} fail, {len(warns)} warn)", ""]
    lines += [f"- {r['level']}: {r['check']} — {r['detail']}" for r in res]
    lines += ["", "QA frames (local; view in an agent session only with cloud visual review permission): " +
              ", ".join(s["file"] for s in spec.get("qa_frames", []))]
    (out / f"{f.stem}.qa.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines[2:-2]))
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    import shutil as _shutil
    _missing = [t for t in ("ffmpeg", "ffprobe") if not _shutil.which(t)]
    if _missing and not {"-h", "--help"} & set(sys.argv[1:]):
        sys.exit(f"missing dependency: {', '.join(_missing)} not found on PATH. Install ffmpeg (macOS: brew install ffmpeg) and retry.")
    main()
