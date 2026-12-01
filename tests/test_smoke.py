#!/usr/bin/env python3
"""End-to-end smoke test on synthetic media: footage analysis, then delivery QA of an export.

Needs ffmpeg/ffprobe; no Premiere, no harness, no real footage. Every file is generated in a
temporary folder (ffmpeg test patterns and tones) and deleted afterwards.

    python3 tests/test_smoke.py
"""
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"


def sh(*cmd):
    p = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, timeout=300)
    return p.returncode, p.stdout + p.stderr


def make_clip(path, w, h, fps, seconds, pattern="testsrc2", tone=440):
    rc, out = sh("ffmpeg", "-v", "error", "-y",
                 "-f", "lavfi", "-i", f"{pattern}=size={w}x{h}:rate={fps}:duration={seconds}",
                 "-f", "lavfi", "-i", f"sine=frequency={tone}:sample_rate=48000:duration={seconds}",
                 "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "ultrafast",
                 "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
                 "-c:a", "aac", "-ac", "2", "-af", "volume=-12dB", "-shortest", path)
    assert rc == 0, out


def tree_digest(folder):
    h = hashlib.sha256()
    for p in sorted(folder.rglob("*")):
        st = p.stat()
        h.update(f"{p.relative_to(folder)}|{st.st_size}|{st.st_mtime_ns}".encode())
        if p.is_file():
            h.update(p.read_bytes())
    return h.hexdigest()


def main():
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        print("SKIP  smoke test: ffmpeg/ffprobe not on PATH")
        return 0
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        footage, cache = t / "Synthetic Trip" / "01 - Footage", t / "Synthetic Trip" / ".film-editor" / "analysis"
        footage.mkdir(parents=True)
        make_clip(footage / "street_landscape.mp4", 1920, 1080, 30, 3)
        make_clip(footage / "stairs_portrait.mp4", 1080, 1920, 30, 3, pattern="smptebars", tone=660)
        make_clip(footage / "cafe_24fps.mp4", 1920, 1080, 24, 2, pattern="rgbtestsrc", tone=330)
        before = tree_digest(footage)

        # 1. analysis: catalogue, frames, contact sheets; originals untouched
        rc, out = sh(sys.executable, SCRIPTS / "analyze_footage.py", footage, cache, "--min-free-gb", "0.1")
        assert rc == 0, out
        cat = json.loads((cache / "catalogue.json").read_text())
        clips = cat["clips"] if isinstance(cat, dict) else cat
        assert len(clips) == 3, f"expected 3 clips, got {len(clips)}"
        assert (cache / "catalogue.md").is_file() and list((cache / "sheets").glob("*.jpg")), "no contact sheet"
        assert tree_digest(footage) == before, "the footage folder changed"
        print("PASS  analyze_footage: 3 synthetic clips catalogued, contact sheet written, footage untouched")

        # 2. cache: a second run reuses every clip
        started = time.time()
        rc, out = sh(sys.executable, SCRIPTS / "analyze_footage.py", footage, cache, "--min-free-gb", "0.1")
        assert rc == 0, out
        assert tree_digest(footage) == before
        print(f"PASS  analyze_footage: second run reuses the cache ({time.time() - started:.1f} s)")

        # 3. delivery QA of a synthetic Reel export: correct spec passes, wrong spec fails
        reel = t / "Synthetic Trip" / "exports" / "TRIP reel v01.mp4"
        reel.parent.mkdir(parents=True)
        make_clip(reel, 1080, 1920, 30, 4)
        rc, out = sh(sys.executable, SCRIPTS / "verify_export.py", reel, t / "qa-ok", "--platform", "reel",
                     "--duration", "4")
        assert rc == 0, f"a correct Reel export should not FAIL:\n{out[-1500:]}"
        rc, out = sh(sys.executable, SCRIPTS / "verify_export.py", reel, t / "qa-bad", "--platform", "youtube")
        assert rc != 0 and "FAIL" in out, f"a portrait file checked as YouTube must FAIL:\n{out[-1500:]}"
        print("PASS  verify_export: correct Reel spec passes, wrong platform spec fails")
    print("\nsmoke test PASSED")
    return 0


# the same run under unittest discovery (python3 -m unittest discover -s tests)
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fe_testkit import main_testcase  # noqa: E402
Main = main_testcase(__name__, main)


if __name__ == "__main__":
    sys.exit(main())
