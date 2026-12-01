#!/usr/bin/env python3
"""Native finish: export a sequence from Premiere, measure loudness, apply a gain-only correction in Premiere,
re-export and verify. Standard library plus ffmpeg/ffprobe.

Run only by the single Premiere operator holding the Premiere lease, after `session.py preflight` said ready.

  native_finish.py --project ROOT --expect-project "My Film.prproj" --sequence "Film v07" --out /abs/Film_v07.mp4
                   --target -16.5 [--tp -2.0] [--tol 0.5] [--preset "H264 Match Source - High bitrate"] [--rounds 3]
                   [--max-track-gain 6] [--save]

Loudness is the last step and gain-only: the same dB offset goes on every audio track's volume (set_track_volume,
relative to its current value), so the mix balance is unchanged. If true peak would exceed --tp, the offset is
reduced and the shortfall reported; no limiter is added. If a track would pass --max-track-gain, the offset is
reduced for every track alike. Every correction is re-exported and measured: the reported numbers are always
those of the file delivered.

Exports never overwrite: each round writes a new file (<out>.r1.mp4, <out>.r2.mp4 ...) and an existing --out or
round file stops the run. The last round becomes --out. Writes <out>.qa.json. Measured only: listening stays
with the director.

Exit codes: 0 delivered within target, 1 usage, 2 refused or tool failed, 3 connector not configured, 4 timeout,
5 server/panel failure, 6 exported but loudness or true peak outside target, 7 lease or project check failed.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import premiere_client as prc  # noqa: E402
import storage  # noqa: E402
from native_build import BuildError, check_lease, check_open_project  # noqa: E402


def measure(path):
    """Integrated loudness (LUFS), loudness range (LU) and true peak (dBTP) with ffmpeg's ebur128."""
    try:
        err = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-af", "ebur128=peak=true",
                              "-f", "null", "-"], capture_output=True, text=True).stderr
    except FileNotFoundError:
        raise BuildError("ffmpeg is not installed: the export exists but cannot be measured", 2)
    summary = err[err.rfind("Summary:"):]
    try:
        i = float(re.search(r"I:\s+(-?[\d.]+|-inf) LUFS", summary).group(1))
        lra = float(re.search(r"LRA:\s+(-?[\d.]+) LU", summary).group(1))
        tp = float(re.search(r"Peak:\s+(-?[\d.]+|-inf) dBFS", summary).group(1))
    except AttributeError:
        raise BuildError(f"could not measure {path}: {err.strip()[-300:]}", 2)
    return {"I": i, "LRA": lra, "TP": tp}


def probe(path):
    if not shutil.which("ffprobe"):
        return {"duration": None, "streams": [], "note": "ffprobe not installed"}
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                          "stream=codec_type,codec_name,width,height,r_frame_rate,sample_rate,channels:format=duration",
                          "-of", "json", str(path)], capture_output=True, text=True).stdout
    j = json.loads(out or "{}")
    return {"duration": float(j.get("format", {}).get("duration", 0)), "streams": j.get("streams", [])}


def correction(measured, target, tp_max, tol):
    """The gain offset (dB) to apply next, and why it was limited. 0.0 means done."""
    off = target - measured["I"]
    if abs(off) <= tol and measured["TP"] <= tp_max:
        return 0.0, None
    note = None
    if measured["TP"] + off > tp_max:
        limited = tp_max - measured["TP"]
        note = f"true peak limits the offset to {limited:+.2f} dB of the {off:+.2f} dB needed"
        off = limited
    return (0.0 if abs(off) < 0.05 else round(off, 2)), note


def deliver(src, out):
    """Move our own round file to --out without ever replacing a file there: a hard link where the filesystem
    has them, else an exclusive-create copy (exFAT and many external drives have no hard links)."""
    try:
        os.link(src, out)
    except FileExistsError:
        raise BuildError(f"{out} appeared during the run; the result stays at {src}", 1)
    except OSError:
        try:
            with open(src, "rb") as fin, open(out, "xb") as fout:
                shutil.copyfileobj(fin, fout, 1024 * 1024)
        except FileExistsError:
            raise BuildError(f"{out} appeared during the run; the result stays at {src}", 1)
    os.unlink(src)


def round_path(out, n):
    return out.with_name(f"{out.stem}.r{n}{out.suffix}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", required=True)
    ap.add_argument("--expect-project", required=True, help="the open Premiere project's name; anything else stops")
    ap.add_argument("--sequence", required=True)
    ap.add_argument("--out", required=True, help="absolute path of the delivered file (must not exist)")
    ap.add_argument("--target", type=float, required=True, help="integrated loudness target, LUFS")
    ap.add_argument("--tp", type=float, default=-2.0, help="true-peak ceiling, dBTP")
    ap.add_argument("--tol", type=float, default=0.5)
    ap.add_argument("--preset", default="H264 Match Source - High bitrate")
    ap.add_argument("--rounds", type=int, default=3, help="maximum exports")
    ap.add_argument("--max-track-gain", type=float, default=6.0, help="no track volume above this, dB")
    ap.add_argument("--save", action="store_true", help="save_project at the end (ask the director first)")
    ap.add_argument("--timeout", type=float, default=1800.0, help="seconds per call (exports block)")
    ap.add_argument("--assume-lease", action="store_true", help=argparse.SUPPRESS)   # tests against a fake server only
    storage.add_override(ap)
    a = ap.parse_args(argv)
    out = Path(a.out)
    try:
        if not out.is_absolute():
            raise BuildError("--out must be an absolute path")
        if a.rounds < 1:
            raise BuildError("--rounds must be at least 1")
        clash = [str(p) for p in [out, *(round_path(out, n) for n in range(1, a.rounds + 1))] if p.exists()]
        if clash:
            raise BuildError(f"would overwrite {', '.join(clash)}: exports are never overwritten; bump the version")
        storage.gate_or_exit(out.parent, "export", override=a.storage_override)
        out.parent.mkdir(parents=True, exist_ok=True)
        if not a.assume_lease:
            check_lease(a.project)
        with prc.open_client(a.project, a.timeout) as s:
            connected, _ = s.status(wait=15)
            if not connected:
                raise prc.ClientError(prc.NOT_CONNECTED, 5)
            check_open_project(s.call_json, a.expect_project, a.project)
            seqs = [q for q in s.call_json("get_sequences") if q["name"] == a.sequence]
            if len(seqs) != 1:
                raise BuildError(f"{len(seqs)} sequences named {a.sequence!r}", 1)
            sq = seqs[0]
            if not sq.get("audioTracks"):
                raise BuildError(f"{a.sequence!r} has no audio tracks: nothing to measure or correct", 1)
            s.call_json("set_active_sequence", sequence=sq["id"])
            rounds, notes, applied = [], [], 0.0
            for n in range(1, a.rounds + 1):
                path = round_path(out, n)
                s.call_json("export_sequence", outputPath=str(path), preset=a.preset, sequence=sq["id"])
                if not path.is_file():
                    raise BuildError(f"export_sequence reported success but {path} does not exist", 2)
                m = dict(measure(path), file=str(path))
                rounds.append(m)
                print(f"round {n}: I {m['I']} LUFS · LRA {m['LRA']} LU · TP {m['TP']} dBTP")
                off, note = correction(m, a.target, a.tp, a.tol)
                if note:
                    notes.append(note)
                if off == 0.0 or n == a.rounds:
                    break
                current = [float(s.call_json("get_track_volume", trackIndex=i).get("volumeDb") or 0.0)
                           for i in range(sq["audioTracks"])]
                room = max(0.0, a.max_track_gain - max(current))
                if off > room:                    # only a boost can hit the ceiling; a cut is never limited
                    notes.append(f"track gain ceiling {a.max_track_gain:+g} dB limits the offset to {room:+.2f} dB")
                    off = round(room, 2)
                if abs(off) < 0.05:
                    break
                for i, cur in enumerate(current):
                    s.call_json("set_track_volume", trackIndex=i, volumeDb=round(cur + off, 2))
                applied += off
            if a.save:
                s.call_json("save_project")
        final = rounds[-1]
        deliver(Path(final["file"]), out)
        final = dict(final, file=str(out))
        rounds[-1] = final
        qa = dict(sequence=a.sequence, file=str(out), preset=a.preset, target_lufs=a.target, tp_max=a.tp,
                  gain_applied_db=round(applied, 2), rounds=rounds, final=final, notes=notes,
                  loudness_ok=abs(final["I"] - a.target) <= a.tol, true_peak_ok=final["TP"] <= a.tp,
                  probe=probe(out), finished_at=time.strftime("%Y-%m-%dT%H:%M:%S"),
                  note="Measured only. Nobody has listened: the heard verdict is the director's.")
        Path(f"{out}.qa.json").write_text(json.dumps(qa, indent=1) + "\n")
        print(json.dumps({k: qa[k] for k in ("final", "gain_applied_db", "loudness_ok", "true_peak_ok", "notes")}))
        return 0 if qa["loudness_ok"] and qa["true_peak_ok"] else 6
    except (BuildError, prc.ClientError) as e:
        print(f"native_finish: {e}", file=sys.stderr)
        return e.code


if __name__ == "__main__":
    sys.exit(main())
