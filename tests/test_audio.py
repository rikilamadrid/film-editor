#!/usr/bin/env python3
"""Tests for scripts/audio_qa.py and the audio defaults of scripts/verify_export.py.
Standard library + ffmpeg. Synthetic signals only; writes nothing outside a temporary folder.

    python3 ~/.agents/skills/film-editor/tests/test_audio.py
"""
import json, os, shutil, subprocess, sys, tempfile, time
from pathlib import Path

S = Path(__file__).resolve().parent.parent / "scripts"


def run(*a):
    return subprocess.run([sys.executable, "-I", *map(str, a)], capture_output=True, text=True)


def check(name, v):
    print(("PASS  " if v else "FAIL  ") + name)
    return bool(v)


def integrated(path):
    e = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-i", str(path), "-af", "ebur128", "-f", "null", "-"],
                       capture_output=True, text=True).stderr
    return float(e[e.rfind("Summary:"):].split("I:")[1].split("LUFS")[0])


def audio_aware(td):
    """2026-11-27 audio-aware additions: loudness ranges, passage mode, feedback log, cached profiles."""
    ok = True
    pink = td / "pink.wav"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "anoisesrc=c=pink:a=0.1:r=48000:s=3",
                    "-t", "12", "-af", "pan=stereo|c0=c0|c1=c0", "-c:a", "pcm_f32le", str(pink)], check=True)
    g = integrated(pink)
    levels = {}
    for lab, want in (("a165", -16.5), ("a155", -15.5)):
        mp4 = td / f"{lab}.mp4"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=1080x1920:r=30:d=12",
                        "-i", str(pink), "-af", f"volume={want - g:.2f}dB", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                        "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-c:a", "aac", "-b:a", "320k",
                        "-shortest", str(mp4)], check=True)
        for plat in ("youtube", "reel"):
            run(S / "verify_export.py", mp4, td / "qa2", "--platform", plat)
            j = json.loads((td / "qa2" / f"{lab}.qa.json").read_text())
            levels[(lab, plat)] = {x["check"]: x["level"] for x in j["results"]}["loudness"]
    ok &= check("verify_export youtube: -16.5 accepted, -15.5 warned",
                levels[("a165", "youtube")] == "INFO" and levels[("a155", "youtube")] == "WARN")
    ok &= check("verify_export reel: -16.5 and -15.5 both accepted (-17 to -15)",
                levels[("a165", "reel")] == "INFO" and levels[("a155", "reel")] == "INFO")
    run(S / "verify_export.py", td / "a155.mp4", td / "qa3", "--platform", "youtube", "--lufs-range", "-16", "-15")
    j = json.loads((td / "qa3" / "a155.qa.json").read_text())
    ok &= check("verify_export --lufs-range override", {x["check"]: x["level"] for x in j["results"]}["loudness"] == "INFO")
    # passage mode CLI keeps the file timeline and writes the passage block
    r = run(S / "audio_qa.py", pink, "--start", "6", "--end", "8", "--context", "3", "--out", td / "aqp")
    js = next((td / "aqp").glob("*.audio-qa.json"), None)
    j = json.loads(js.read_text()) if js else {}
    ok &= check("audio_qa --start/--end: passage on the file timeline",
                r.returncode == 0 and j.get("passage", {}).get("start") == 6.0 and j["summary"]["t0"] == 3.0)
    # feedback CLI appends to FILM_EDITOR_HOME/listening-feedback.jsonl
    home = td / "fe-home"
    env = dict(os.environ, FILM_EDITOR_HOME=str(home))
    r = subprocess.run([sys.executable, "-I", str(S / "audio_qa.py"), "feedback", str(pink), "--start", "5", "--end", "7",
                        "--note", "a bit harsh", "--context", "4"], capture_output=True, text=True, env=env)
    fb = home / "listening-feedback.jsonl"
    rec = json.loads(fb.read_text().splitlines()[-1]) if fb.exists() else {}
    ok &= check("audio_qa feedback appends a record", r.returncode == 0 and rec.get("categories") == ["harsh"] and rec.get("before"))
    # cached profiles: measured once, then cached until the file changes
    proj = td / "proj"; proj.mkdir(); (proj / "CLAUDE.md").write_text("test project\n")
    src = proj / "pink.wav"; shutil.copy(pink, src)
    outs = []
    for i in range(3):
        if i == 2:
            os.utime(src, (time.time() + 5, time.time() + 5))
        outs.append(run(S / "audio_profile.py", src, "--no-music").stdout)
    prof = next((proj / ".film-editor" / "audio-profiles").glob("pink-*.json"), None)
    pj = json.loads(prof.read_text()) if prof else {}
    ok &= check("audio_profile: measured, cached, re-measured after mtime change",
                "0 cached" in outs[0] and "1 cached" in outs[1] and "0 cached" in outs[2])
    ok &= check("audio_profile: keyed JSON with series and floor",
                pj.get("key", {}).get("size") == src.stat().st_size and len(pj.get("series_1s", {}).get("S", [])) >= 10
                and pj.get("noise_floor_dbfs") is not None)
    return ok


def main():
    ok = True
    r = run(S / "audio_qa.py", "--self-test")
    print(r.stdout.strip())
    ok &= r.returncode == 0
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        mp4 = td / "tone.mp4"
        # 6 s 1080p30 black + sine at -6 dBFS peak (true peak above -2: must FAIL by default, PASS with --tp-limit 0)
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=1920x1080:r=30:d=6",
                        "-f", "lavfi", "-i", "aevalsrc=0.9*sin(2*PI*440*t)|0.9*sin(2*PI*440*t):s=48000:d=6",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-color_primaries", "bt709", "-color_trc", "bt709",
                        "-colorspace", "bt709", "-c:a", "aac", "-shortest", str(mp4)], check=True)
        def tp_level(*extra):
            out = td / "qa"
            run(S / "verify_export.py", mp4, out, "--platform", "youtube", *extra)
            j = json.loads((out / "tone.qa.json").read_text())
            return {x["check"]: x["level"] for x in j["results"]}
        d = tp_level()
        c1 = d.get("true peak") == "FAIL" and d.get("loudness") == "WARN"
        d = tp_level("--tp-limit", "0", "--lufs-target", "-3")
        c2 = d.get("true peak") == "PASS"
        for name, v in (("verify_export default: -2 dBTP limit and loudness range WARN", c1),
                        ("verify_export backward-compatible flags", c2)):
            print(("PASS  " if v else "FAIL  ") + name)
            ok &= v
        r = run(S / "audio_qa.py", mp4, "--out", td / "aq", "--platform", "youtube")
        j = json.loads((td / "aq" / "tone.audio-qa.json").read_text())
        c3 = r.returncode == 0 and j["summary"]["integrated_lufs"] is not None and len(j["series_1s"]["S"]) >= 5
        print(("PASS  " if c3 else "FAIL  ") + "audio_qa on a video file")
        ok &= c3
        ok &= audio_aware(td)
    print("tests", "PASSED" if ok else "FAILED")
    return 0 if ok else 1


# the same run under unittest discovery (python3 -m unittest discover -s tests)
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fe_testkit import main_testcase  # noqa: E402
Main = main_testcase(__name__, main)


if __name__ == "__main__":
    sys.exit(main())
