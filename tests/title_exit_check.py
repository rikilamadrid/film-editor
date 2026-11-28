#!/usr/bin/env python3
"""Measure how a title leaves the picture in an exported file: a fade or a one-frame cut.

Standard library plus ffmpeg. Reads only the export; writes nothing.

    python3 title_exit_check.py EXPORT.mp4 --region X,Y,W,H --frames A-B [--ref-frame N] [--threshold T]

--region   the title's box in the export, in pixels (find it from the graphic's own alpha, not by eye)
--frames   frame range to print, 0-based frame numbers of the export (inclusive)
--ref-frame a frame inside the range where the title is fully visible (default: the first one)
--threshold luma above which a pixel of the reference frame counts as glyph (default 180)

For each frame it prints the mean luma (the Y plane, as stored, video range 16-235) of the whole
region and of the glyph pixels (the pixels that are bright in the reference frame). The glyph mean
is the number to read: it sits near the text colour while the title is up and falls to the
picture behind it when the title has gone.

Verdict: the fall of the glyph mean, from the reference frame to the last frame, is split into
per-frame drops. If one frame carries 80% or more of it, the exit is a one-frame cut; otherwise
it is a fade, and the frames that each carry more than 2% of it are counted as its length.
A fall of under 20 code values is reported as "no exit in this range".
"""
import argparse
import subprocess
import sys


def frames_y(path, region, first, last):
    x, y, w, h = region
    vf = (f"select='between(n\\,{first}\\,{last})',extractplanes=y,crop={w}:{h}:{x}:{y}")
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-i", path, "-vf", vf, "-fps_mode", "passthrough",
           "-f", "rawvideo", "-pix_fmt", "gray", "-"]
    p = subprocess.run(cmd, capture_output=True)
    if p.returncode:
        sys.exit(f"ffmpeg failed: {p.stderr.decode(errors='replace').strip()}")
    size = w * h
    data = p.stdout
    if len(data) % size:
        sys.exit(f"unexpected output size {len(data)} for a {w}x{h} region")
    return [data[i:i + size] for i in range(0, len(data), size)]


def fps_of(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=r_frame_rate",
                          "-of", "csv=p=0", path], capture_output=True, text=True).stdout.strip()
    try:
        n, d = out.split("/")
        return float(n) / float(d)
    except ValueError:
        return None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("export")
    ap.add_argument("--region", required=True, help="X,Y,W,H in pixels")
    ap.add_argument("--frames", required=True, help="A-B, 0-based, inclusive")
    ap.add_argument("--ref-frame", type=int)
    ap.add_argument("--threshold", type=int, default=180)
    a = ap.parse_args()
    try:
        region = tuple(int(v) for v in a.region.split(","))
        first, last = (int(v) for v in a.frames.split("-"))
        assert len(region) == 4 and min(region) >= 0 and region[2] > 0 and region[3] > 0 and 0 <= first <= last
    except (ValueError, AssertionError):
        sys.exit("bad --region or --frames")
    ref = first if a.ref_frame is None else a.ref_frame
    if not first <= ref <= last:
        sys.exit("--ref-frame must be inside --frames")

    frames = frames_y(a.export, region, first, last)
    if len(frames) != last - first + 1:
        sys.exit(f"got {len(frames)} frames, expected {last - first + 1} (is the range past the end of the file?)")
    mask = [i for i, v in enumerate(frames[ref - first]) if v > a.threshold]
    if not mask:
        sys.exit(f"no pixel above {a.threshold} in frame {ref}: the title is not up there, or the region is wrong")
    fps = fps_of(a.export)

    print(f"export {a.export}")
    print(f"region x={region[0]} y={region[1]} w={region[2]} h={region[3]}; glyph pixels: {len(mask)} "
          f"(luma > {a.threshold} in frame {ref}); fps {fps:.3f}" if fps else "")
    print(f"{'frame':>6} {'time s':>8} {'region':>7} {'glyph':>7}")
    glyph = []
    for n, f in zip(range(first, last + 1), frames):
        g = sum(f[i] for i in mask) / len(mask)
        glyph.append(g)
        t = f"{n / fps:8.3f}" if fps else f"{'':>8}"
        print(f"{n:>6} {t} {sum(f) / len(f):7.1f} {g:7.1f}")

    start = ref - first
    total = glyph[start] - glyph[-1]
    if total < 20:
        print(f"verdict: no exit in this range (glyph mean falls {total:.1f} from frame {ref} to frame {last})")
        return 0
    drops = [(first + i, glyph[i - 1] - glyph[i]) for i in range(start + 1, len(glyph))]
    big_n, big = max(drops, key=lambda d: d[1])
    if big >= 0.8 * total:
        print(f"verdict: ONE-FRAME CUT at frame {big_n}: {big:.1f} of the {total:.1f} fall "
              f"({100 * big / total:.0f}%) happens between frames {big_n - 1} and {big_n}")
    else:
        moving = [n for n, d in drops if d > 0.02 * total]
        print(f"verdict: FADE over {len(moving)} frames ({moving[0]}-{moving[-1]}); largest single step "
              f"{big:.1f} of {total:.1f} ({100 * big / total:.0f}%) at frame {big_n}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
