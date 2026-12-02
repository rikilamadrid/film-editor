#!/usr/bin/env python3
"""Tests for YouTube archive discovery, source recovery, acquisition and remastering. Standard library + ffmpeg.

What is real and what is not (keep the docs in step with this):
- MOCKED: YouTube itself. A fake `yt-dlp` executable (written into a temporary folder and selected with
  FILM_EDITOR_YTDLP) serves synthetic metadata and "downloads" synthetic media; the YouTube Data API is a mock
  HTTP server on 127.0.0.1. No test touches the network.
- SIMULATED: Premiere. `remaster.py build` writes FCP XML and an apply list; tests check the list's tools against
  the connector allow-list and the deny list. Nothing is imported into Premiere.
- REAL: every ffmpeg/ffprobe step (probing, decode checks, hashing, fingerprints, assessment, previews, export QA)
  on synthetic media generated here (testsrc2, smptebars, sine, noise) and deleted afterwards.

    python3 tests/test_youtube.py            # all cases
    python3 tests/test_youtube.py -k fetch   # cases whose name contains "fetch"
"""
import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fe_testkit import ModuleEnv, cases_testcase  # noqa: E402
# storage gate: tests are not a low-disk production. Applied while the tests run, never at import (fe_testkit)
ENV = ModuleEnv(FILM_EDITOR_STORAGE_POLICY=os.environ.get("FILM_EDITOR_STORAGE_POLICY") or str(Path(__file__).resolve().parent / "fixtures" / "storage-policy-tests.json"))
ENV.install(globals())

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
CASES = []
HAVE_FF = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
VIDS = ["AAAAAAAAAA1", "BBBBBBBBBB2", "CCCCCCCCCC3", "DDDDDDDDDD4", "EEEEEEEEEE5"]


class Skip(Exception):
    pass


def case(fn):
    CASES.append(fn)
    return fn


def needs_ffmpeg():
    if not HAVE_FF:
        raise Skip("ffmpeg/ffprobe not on PATH")


def load(name):
    sys.path.insert(0, str(SCRIPTS))
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run(script, *args, env=None):
    e = {**os.environ, "FILM_EDITOR_BACKOFF": "0", **(env or {})}
    p = subprocess.run([sys.executable, str(SCRIPTS / script), *map(str, args)], capture_output=True, text=True,
                       env=e, timeout=900)
    return p.returncode, p.stdout + p.stderr


def ff(*args):
    p = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", *map(str, args)], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr[-800:]


def clip(path, seconds=4, w=640, h=360, fps=30, pattern="testsrc2", vf=None, tone=440, noise=0.0):
    a = f"sine=frequency={tone}:sample_rate=48000:duration={seconds}"
    src = f"{pattern}{':' if '=' in pattern else '='}size={w}x{h}:rate={fps}"
    args = ["-f", "lavfi", "-t", str(seconds), "-i", src, "-f", "lavfi", "-i", a]
    if noise:
        args += ["-f", "lavfi", "-i", f"anoisesrc=d={seconds}:c=white:a={noise}:r=48000",
                 "-filter_complex", "[1:a][2:a]amix=inputs=2:normalize=0[a]", "-map", "0:v", "-map", "[a]"]
    if vf:
        args += ["-vf", vf]
    args += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-g", "15", "-c:a", "aac", "-ac", "2",
             "-shortest", str(path)]
    ff(*args)
    return Path(path)


def project(t, name="Test Film"):
    p = Path(t) / name
    p.mkdir(parents=True, exist_ok=True)
    (p / "CLAUDE.md").write_text("# synthetic test film\n")
    return p


# ---------------------------------------------------------------- fake yt-dlp

FAKE = r'''#!{py}
import json, os, shutil, sys
from pathlib import Path
d = Path(os.environ["FAKE_YTDLP_DIR"])
argv = sys.argv[1:]
with open(d / "calls.jsonl", "a") as f:
    f.write(json.dumps(argv) + "\n")
if "--version" in argv:
    print("2099.01.01-fake"); sys.exit(0)
url = argv[argv.index("--") + 1]
def opt(k, default=None):
    return argv[argv.index(k) + 1] if k in argv else default
if "--flat-playlist" in argv:
    name = "shorts.json" if url.endswith("/shorts") else "playlist.json"
    entries = json.loads((d / name).read_text()) if (d / name).exists() else []
    s, e = int(opt("--playlist-start", 1)), int(opt("--playlist-end", 10**6))
    print(json.dumps({"_type": "playlist", "id": "UCxxxxxxxxxxxxxxxxxxxxxx", "title": "Synthetic - Videos",
                      "entries": entries[s - 1:e]})); sys.exit(0)
vid = url.split("v=")[-1]
info = d / "videos" / f"{vid}.json"
if "--skip-download" in argv:
    if not info.exists():
        print(f"ERROR: [youtube] {vid}: Private video. Sign in if you've been granted access", file=sys.stderr); sys.exit(1)
    print(info.read_text()); sys.exit(0)
fail = d / "fail_first"
if fail.exists():
    fail.unlink()
    print("ERROR: unable to download video data: HTTP Error 503: Service Unavailable", file=sys.stderr); sys.exit(1)
out = Path(opt("-P")) / f"{vid}.{opt('--merge-output-format', 'mp4').split('/')[0]}"
media = Path(os.environ["FAKE_MEDIA"])
if os.environ.get("FAKE_TRUNCATE"):
    out.write_bytes(media.read_bytes()[: media.stat().st_size // 3])
else:
    shutil.copyfile(media, out)
print(out)
'''


def fake_ytdlp(t, n_entries=5, durations=None):
    d = Path(t) / "fake"
    (d / "videos").mkdir(parents=True)
    exe = d / "yt-dlp"
    exe.write_text(FAKE.replace("{py}", sys.executable))
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    titles = ["Road trip to the coast", "Kitchen renovation diary", "Summer vacation in the mountains 2018",
              "Road Trip to the Coast (HD)", "Birthday at the lake"]
    durations = durations or [300, 95, 610, 300, 45]
    entries = []
    for i, vid in enumerate(VIDS[:n_entries]):
        entries.append({"_type": "url", "id": vid, "url": f"https://www.youtube.com/watch?v={vid}", "title": titles[i],
                        "duration": durations[i], "view_count": 1000 * (i + 1), "__x_forwarded_for_ip": "10.1.2.3"})
        info = {"id": vid, "title": titles[i], "description": f"synthetic description {i}", "upload_date": f"201{i + 4}0612",
                "timestamp": 1400000000 + i, "duration": durations[i], "channel": "Synthetic", "channel_id": "UCxxxxxxxxxxxxxxxxxxxxxx",
                "thumbnail": f"https://i.ytimg.com/vi/{vid}/hq.jpg", "tags": ["travel"] if i in (0, 2, 3) else ["home"],
                "license": "Creative Commons Attribution license (reuse allowed)", "availability": "public",
                "live_status": "not_live", "view_count": 1000 * (i + 1), "width": 1280, "height": 720,
                "chapters": [{"start_time": 0, "end_time": 60, "title": "Departure"}] if i == 2 else None,
                "subtitles": {"en": [{"ext": "vtt"}]} if i == 0 else {}, "automatic_captions": {},
                "heatmap": [{"start_time": 10.0 * k, "end_time": 10.0 * k + 10, "value": 0.2 + (0.7 if k == 3 else 0)} for k in range(6)],
                "http_headers": {"Cookie": "secret"}, "_version": {"version": "2099.01.01"},
                "formats": [
                    {"format_id": "18", "ext": "mp4", "vcodec": "avc1.42001E", "acodec": "mp4a.40.2", "width": 640, "height": 360, "fps": 30, "tbr": 500, "protocol": "https"},
                    {"format_id": "136", "ext": "mp4", "vcodec": "avc1.4d401f", "acodec": "none", "width": 1280, "height": 720, "fps": 30, "tbr": 1500, "protocol": "https"},
                    {"format_id": "247", "ext": "webm", "vcodec": "vp9", "acodec": "none", "width": 1280, "height": 720, "fps": 30, "tbr": 1200, "protocol": "https"},
                    {"format_id": "140", "ext": "m4a", "vcodec": "none", "acodec": "mp4a.40.2", "abr": 129, "protocol": "https", "format_note": "medium"},
                    {"format_id": "140-drc", "ext": "m4a", "vcodec": "none", "acodec": "mp4a.40.2", "abr": 129.5, "protocol": "https", "format_note": "medium, DRC"},
                    {"format_id": "251", "ext": "webm", "vcodec": "none", "acodec": "opus", "abr": 130, "protocol": "https", "format_note": "medium"}]}
        if i == 1:
            continue                                     # BBBBBBBBBB2 has no details: a "private" video
        (d / "videos" / f"{vid}.json").write_text(json.dumps(info))
    (d / "playlist.json").write_text(json.dumps(entries))
    return d, {"FILM_EDITOR_YTDLP": str(exe), "FAKE_YTDLP_DIR": str(d), "FILM_EDITOR_HOME": str(Path(t) / "home")}


def calls(d):
    p = d / "calls.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


# ---------------------------------------------------------------- input parsing and subprocess safety

@case
def parse_accepts_every_youtube_input_and_canonicalises():
    C = load("yt_common")
    ok = {
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=10s": ("video", "dQw4w9WgXcQ"),
        "youtu.be/dQw4w9WgXcQ?si=abc": ("video", "dQw4w9WgXcQ"),
        "https://m.youtube.com/shorts/dQw4w9WgXcQ": ("video", "dQw4w9WgXcQ"),
        "https://www.youtube.com/live/dQw4w9WgXcQ": ("video", "dQw4w9WgXcQ"),
        "https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ": ("video", "dQw4w9WgXcQ"),
        "dQw4w9WgXcQ": ("video", "dQw4w9WgXcQ"),
        "https://www.youtube.com/playlist?list=PLabcdefghijKLMNOP": ("playlist", "PLabcdefghijKLMNOP"),
        "@some.creator": ("channel", "@some.creator"),
        "https://www.youtube.com/@Some_Creator/videos": ("channel", "@Some_Creator"),
        "https://www.youtube.com/channel/UCabcdefghijklmnopqrstuv": ("channel", "UCabcdefghijklmnopqrstuv"),
        "https://www.youtube.com/user/oldname": ("channel", "user/oldname"),
        "https://www.youtube.com/@créatrice": ("channel", "@créatrice"),
    }
    for raw, (kind, ident) in ok.items():
        p = C.parse_input(raw)
        assert (p["kind"], p["id"]) == (kind, ident), (raw, p)
        assert p["url"].startswith("https://www.youtube.com/"), p
    assert C.parse_input("https://www.youtube.com/@x_y_z/shorts")["tab"] == "shorts"
    assert C.parse_input("youtu.be/dQw4w9WgXcQ")["url"] == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


@case
def parse_rejects_unsafe_or_foreign_inputs():
    C = load("yt_common")
    bad = ["https://vimeo.com/123", "javascript:alert(1)", "file:///etc/passwd", "https://user:pw" + "@www.youtube.com/watch?v=dQw4w9WgXcQ",
           "https://www.youtube.com/watch?v=short", "https://evil.com/youtube.com/watch?v=dQw4w9WgXcQ", "", "   ",
           "https://www.youtube.com/watch?v=dQw4w9WgXcQ\n--exec rm", "--exec=rm -rf /", "https://www.youtube.com/",
           "https://www.youtube.com/channel/notachannel", "@a", "x" * 3000, "https://youtube.com.evil.com/watch?v=dQw4w9WgXcQ"]
    for raw in bad:
        try:
            C.parse_input(raw)
        except C.InputError:
            continue
        raise AssertionError(f"accepted {raw!r}")
    ok, errors = C.parse_inputs(["dQw4w9WgXcQ", "https://youtu.be/dQw4w9WgXcQ", "https://vimeo.com/1", "@creator_one"])
    assert len(ok) == 2 and len(errors) == 1, (ok, errors)


@case
def ytdlp_invocation_is_safe():
    C = load("yt_common")
    with tempfile.TemporaryDirectory() as t:
        _, env = fake_ytdlp(t)
        os.environ["FILM_EDITOR_YTDLP"] = env["FILM_EDITOR_YTDLP"]
        try:
            cmd = C.ytdlp_cmd("-J", url="https://www.youtube.com/watch?v=dQw4w9WgXcQ")
            for flag in ("--ignore-config", "--no-cookies-from-browser"):
                assert flag in cmd
            assert cmd[-2] == "--" and cmd[-1].startswith("https://www.youtube.com/")
            for raw in ("https://www.youtube.com.evil/watch?v=x", "--exec=x", "https://youtu.be/dQw4w9WgXcQ"):
                try:
                    C.ytdlp_cmd("-J", url=raw)
                except C.InputError:
                    continue
                raise AssertionError(f"non-canonical URL passed: {raw}")
        finally:
            os.environ.pop("FILM_EDITOR_YTDLP", None)
    text = "\n".join(p.read_text() for p in SCRIPTS.glob("*.py"))
    assert "cookies-from-browser\"" not in text.replace("--no-cookies-from-browser\"", ""), "browser cookies must never be used"
    assert "shell=True" not in text


@case
def missing_ytdlp_explains_install_and_alternatives():
    with tempfile.TemporaryDirectory() as t:
        empty = Path(t) / "bin"
        empty.mkdir()
        rc, out = run("yt_archive.py", "discover", "@creator_one", env={"PATH": str(empty), "FILM_EDITOR_HOME": t,
                                                                          "FILM_EDITOR_YTDLP": "", "YOUTUBE_API_KEY": "",
                                                                          "FILM_EDITOR_YOUTUBE_API_KEY": ""})
        assert rc != 0 and "yt-dlp is optional" in out and "--backend api" in out and "Traceback" not in out, out


# ---------------------------------------------------------------- discovery

@case
def discover_paginates_merges_and_caches_details():
    with tempfile.TemporaryDirectory() as t:
        d, env = fake_ytdlp(t)
        rc, out = run("yt_archive.py", "discover", "@creator_one", "--page-size", "2", "--details", "10", env=env)
        assert rc == 2, out                                           # one private video: partial
        flats = [c for c in calls(d) if "--flat-playlist" in c]
        assert [c[c.index("--playlist-start") + 1] for c in flats] == ["1", "3", "5"], flats
        arch = Path(env["FILM_EDITOR_HOME"]) / "archives/youtube/creator-one"
        man = json.loads((arch / "archive.json").read_text())
        assert set(man["videos"]) == set(VIDS)
        v = man["videos"]["AAAAAAAAAA1"]
        assert v["published"] == "2014-06-12" and v["formats_summary"]["max_height"] == 720 and v["captions"]["manual"] == ["en"]
        assert v["heatmap_peaks"][0]["start"] == 30.0
        assert "errors" in man["videos"]["BBBBBBBBBB2"] and "private video" in man["videos"]["BBBBBBBBBB2"]["errors"][0].lower()
        assert "DDDDDDDDDD4" in v.get("possible_duplicates", []), "a re-upload with the same title and duration is flagged"
        raw = (arch / "archive.json").read_text() + "".join(p.read_text() for p in (arch / "details").glob("*.json"))
        assert "10.1.2.3" not in raw and "secret" not in raw, "forwarded IPs and headers are never stored"
        log = (arch / "log.jsonl").read_text()
        assert "synthetic description" not in log
        n = len(calls(d))
        rc, out = run("yt_archive.py", "discover", "@creator_one", "--page-size", "2", "--incremental", env=env)
        new_calls = calls(d)[n:]
        assert sum(1 for c in new_calls if "--flat-playlist" in c) == 1, "incremental stops at the first known page"
        assert sum(1 for c in new_calls if "--skip-download" in c) == 1, "cached details are not fetched again (only the failed one)"
        assert json.loads((arch / "archive.json").read_text())["sources"][0]["stopped"].startswith("incremental")


@case
def discover_limit_collection_and_offline_json():
    with tempfile.TemporaryDirectory() as t:
        d, env = fake_ytdlp(t)
        rc, out = run("yt_archive.py", "discover", "@creator_one", "--limit", "3", "--page-size", "2", "--details", "0",
                      "--name", "lim", env=env)
        man = json.loads((Path(env["FILM_EDITOR_HOME"]) / "archives/youtube/lim/archive.json").read_text())
        assert rc == 0 and len(man["videos"]) == 3 and man["sources"][0]["stopped"] == "limit 3", out
        files = Path(t) / "list.txt"
        files.write_text("# my films\nhttps://youtu.be/AAAAAAAAAA1\nhttps://www.youtube.com/watch?v=AAAAAAAAAA1\nCCCCCCCCCC3\nnot a url\n")
        rc, out = run("yt_archive.py", "discover", "--from-file", files, "--name", "coll", env=env)
        man = json.loads((Path(env["FILM_EDITOR_HOME"]) / "archives/youtube/coll/archive.json").read_text())
        assert set(man["videos"]) == {"AAAAAAAAAA1", "CCCCCCCCCC3"} and "SKIP" in out, out
        # offline: saved yt-dlp JSON, no yt-dlp at all
        saved = Path(t) / "saved.json"
        saved.write_text(json.dumps([json.loads((d / "videos" / f"{v}.json").read_text()) for v in ("AAAAAAAAAA1", "EEEEEEEEEE5")]))
        rc, out = run("yt_archive.py", "discover", "--from-json", saved, "--name", "offline",
                      env={**env, "FILM_EDITOR_YTDLP": str(Path(t) / "absent")})
        man = json.loads((Path(env["FILM_EDITOR_HOME"]) / "archives/youtube/offline/archive.json").read_text())
        assert rc == 0 and man["videos"]["EEEEEEEEEE5"]["published"] == "2018-06-12", out


class Api(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        from urllib.parse import parse_qs, urlsplit
        u = urlsplit(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        self.server.seen.append((u.path, q))
        if q.get("key") != "AIzaFAKEKEYfakekeyfakekey123":
            return self.reply(403, {"error": {"message": f"bad key {q.get('key')}"}})
        if u.path.endswith("/channels"):
            return self.reply(200, {"items": [{"contentDetails": {"relatedPlaylists": {"uploads": "UUxxxxxxxxxxxxxxxx"}},
                                               "snippet": {"title": "Synthetic"}}]})
        if u.path.endswith("/playlistItems"):
            ids = VIDS[:3] if "pageToken" not in q else VIDS[3:]
            body = {"items": [{"contentDetails": {"videoId": v, "videoPublishedAt": "2016-01-0%dT00:00:00Z" % (i + 1)},
                               "snippet": {"title": f"API video {v}"}} for i, v in enumerate(ids)]}
            if "pageToken" not in q:
                body["nextPageToken"] = "TOKEN2"
            return self.reply(200, body)
        if u.path.endswith("/videos"):
            items = [{"id": v, "snippet": {"title": f"API video {v}", "publishedAt": "2016-01-02T00:00:00Z",
                                           "channelTitle": "Synthetic", "tags": ["travel"],
                                           "thumbnails": {"high": {"url": "https://i.ytimg.com/x.jpg", "width": 480}}},
                      "contentDetails": {"duration": "PT4M5S", "definition": "hd", "caption": "true"},
                      "status": {"license": "creativeCommon", "privacyStatus": "public"},
                      "statistics": {"viewCount": "12"}} for v in q["id"].split(",")]
            return self.reply(200, {"items": items})
        self.reply(404, {})

    def reply(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)


@case
def api_backend_paginates_and_redacts_the_key():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Api)
    srv.seen = []
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with tempfile.TemporaryDirectory() as t:
            env = {"FILM_EDITOR_HOME": t, "FILM_EDITOR_YTDLP": str(Path(t) / "absent"),
                   "FILM_EDITOR_YOUTUBE_API_BASE": f"http://127.0.0.1:{srv.server_port}",
                   "FILM_EDITOR_YOUTUBE_API_KEY": "AIzaFAKEKEYfakekeyfakekey123"}
            rc, out = run("yt_archive.py", "discover", "@creator_one", "--backend", "api", "--page-size", "200", env=env)
            assert rc == 0, out
            man = json.loads((Path(t) / "archives/youtube/creator-one/archive.json").read_text())
            assert set(man["videos"]) == set(VIDS), man["videos"].keys()
            v = man["videos"]["AAAAAAAAAA1"]
            assert v["duration"] == 245 and v["license"].startswith("Creative Commons") and v["published"] == "2016-01-02"
            assert any(q.get("pageToken") == "TOKEN2" for _, q in srv.seen)
            rc, out = run("yt_archive.py", "discover", "@creator_one", "--backend", "api", "--name", "bad",
                          env={**env, "FILM_EDITOR_YOUTUBE_API_KEY": "X" * 24})
            assert rc != 0 and ("X" * 24) not in out and "[redacted]" in out, out
            logs = "".join(p.read_text() for p in Path(t).rglob("log.jsonl"))
            assert "AIza" not in logs
    finally:
        srv.shutdown()


@case
def list_filters_sorts_and_recommends_with_reasons():
    with tempfile.TemporaryDirectory() as t:
        d, env = fake_ytdlp(t)
        run("yt_archive.py", "discover", "@creator_one", "--details", "10", env=env)
        rc, out = run("yt_archive.py", "list", "--any", "travel vacation trip", "--sort", "oldest", "--json", env=env)
        rows = json.loads(out)
        assert [r["id"] for r in rows] == ["AAAAAAAAAA1", "CCCCCCCCCC3", "DDDDDDDDDD4"], rows
        rc, out = run("yt_archive.py", "list", "--year", "2016", "--json", env=env)
        assert [r["id"] for r in json.loads(out)] == ["CCCCCCCCCC3"]
        rc, out = run("yt_archive.py", "list", "--min-duration", "1:00", "--max-duration", "6:00", "--json", env=env)
        assert {r["id"] for r in json.loads(out)} == {"AAAAAAAAAA1", "BBBBBBBBBB2", "DDDDDDDDDD4"}
        rc, out = run("yt_archive.py", "recommend", "--for", "reels", "--json", env=env)
        rep = json.loads(out)
        assert rc == 0 and rep["candidates"] and all(c["reasons"] for c in rep["candidates"])
        assert "most-replayed" in " ".join(rep["candidates"][0]["reasons"])
        rc, out = run("yt_archive.py", "recommend", "--theme", "vacation", "--json", env=env)
        assert [c["id"] for c in json.loads(out)["candidates"]] == ["CCCCCCCCCC3"]
        rc, out = run("yt_archive.py", "select", "CCCCCCCCCC3", "--project", Path(t) / "nowhere", env=env)
        assert rc != 0
        proj = project(t)
        rc, out = run("yt_archive.py", "select", "CCCCCCCCCC3", "--project", proj, env=env)
        sel = json.loads((proj / ".film-editor/remaster/selection.json").read_text())
        assert rc == 0 and sel["videos"][0]["id"] == "CCCCCCCCCC3"


# ---------------------------------------------------------------- source selection

@case
def format_choice_prefers_quality_without_reencoding():
    A = load("yt_acquire")
    fs = [
        {"format_id": "18", "vcodec": "avc1", "acodec": "mp4a.40.2", "height": 360, "fps": 30, "tbr": 500},
        {"format_id": "137", "vcodec": "avc1.640028", "acodec": "none", "height": 1080, "fps": 30, "tbr": 4000},
        {"format_id": "248", "vcodec": "vp9", "acodec": "none", "height": 1080, "fps": 30, "tbr": 2500},
        {"format_id": "337", "vcodec": "vp9.2", "acodec": "none", "height": 2160, "fps": 60, "tbr": 20000, "dynamic_range": "HDR10"},
        {"format_id": "313", "vcodec": "vp9", "acodec": "none", "height": 2160, "fps": 30, "tbr": 15000},
        {"format_id": "999", "vcodec": "avc1", "acodec": "none", "height": 4320, "fps": 30, "tbr": 1, "has_drm": True},
        {"format_id": "140", "vcodec": "none", "acodec": "mp4a.40.2", "abr": 129},
        {"format_id": "140-drc", "vcodec": "none", "acodec": "mp4a.40.2", "abr": 130, "format_note": "medium, DRC"},
        {"format_id": "251", "vcodec": "none", "acodec": "opus", "abr": 135},
    ]
    best = A.choose_formats(fs, "best")
    assert best["selector"] == "313+251" and best["container"] == "mkv", best
    assert any("HDR" in n for n in best["notes"]) and any("DRM" in n for n in best["notes"])
    assert A.choose_formats(fs, "best", hdr=True)["selector"].startswith("337")
    c1080 = A.choose_formats(fs, "best", max_height=1080)
    assert c1080["selector"] == "137+251" or c1080["selector"] == "137+140", c1080
    fs_tie = [f for f in fs if f["format_id"] != "251"] + [{"format_id": "251", "vcodec": "none", "acodec": "opus", "abr": 130}]
    tie = A.choose_formats(fs_tie, "best", max_height=1080)
    assert tie["selector"] == "137+140" and tie["container"] == "mp4", tie      # AAC at ~same bitrate keeps MP4; never DRC
    comp = A.choose_formats(fs, "compatible")
    assert comp["selector"] == "137+140" and comp["container"] == "mp4", comp
    assert A.choose_formats(fs, "proxy")["selector"] in ("18",), A.choose_formats(fs, "proxy")
    assert A.choose_formats([fs[0]], "best")["selector"] == "18"
    try:
        A.choose_formats([fs[6]], "best")
    except ValueError:
        pass
    else:
        raise AssertionError("audio-only must be refused")


# ---------------------------------------------------------------- acquisition

def fetch_env(t, media):
    d, env = fake_ytdlp(t, durations=[4, 95, 4, 300, 45])
    env["FAKE_MEDIA"] = str(media)
    run("yt_archive.py", "discover", "@creator_one", "--details", "10", env=env)
    return d, env


@case
def fetch_requires_rights_verifies_records_provenance_and_is_idempotent():
    needs_ffmpeg()
    with tempfile.TemporaryDirectory() as t:
        media = clip(Path(t) / "synthetic.mp4", 4)
        d, env = fetch_env(t, media)
        proj = project(t)
        rc, out = run("yt_acquire.py", "fetch", "AAAAAAAAAA1", "--project", proj, env=env)
        assert rc == 3 and "authorisation" in out, out
        (d / "fail_first").write_text("1")                      # one transient failure: retried, resumed
        rc, out = run("yt_acquire.py", "fetch", "AAAAAAAAAA1", "--project", proj, "--rights", "licence",
                      "--note", "synthetic CC BY fixture", "--retries", "3", env=env)
        assert rc == 0, out
        dest = proj / "00 - Source/youtube/AAAAAAAAAA1"
        f = dest / "AAAAAAAAAA1.mp4"
        prov = json.loads((dest / "provenance.json").read_text())
        assert prov["format"]["selector"] == "136+140" and prov["transcoded"] is False and prov["verification"]["ok"]
        assert prov["file"]["sha256"] and "not equivalent to the original master" in prov["caveat"]
        assert not os.access(f, os.W_OK), "acquired media is read-only"
        dl = [c for c in calls(d) if "-f" in c]
        assert len(dl) == 2 and "--continue" in dl[-1] and "--no-overwrites" in dl[-1]
        led = json.loads((proj / ".film-editor/remaster/AAAAAAAAAA1/sources.json").read_text())
        assert led["sources"][0]["kind"] == "youtube"
        n = len(calls(d))
        rc, out = run("yt_acquire.py", "fetch", "AAAAAAAAAA1", "--project", proj, "--rights", "licence", "--note", "x", env=env)
        assert rc == 0 and "already acquired" in out and len(calls(d)) == n, out
        rc, out = run("yt_acquire.py", "verify", "AAAAAAAAAA1", "--project", proj, env=env)
        assert rc == 0 and "intact" in out
        assert media.exists() and f.stat().st_size == media.stat().st_size


@case
def fetch_detects_truncation_and_refuses_overwrite_and_private():
    needs_ffmpeg()
    with tempfile.TemporaryDirectory() as t:
        media = clip(Path(t) / "synthetic.mp4", 4)
        d, env = fetch_env(t, media)
        proj = project(t)
        run("yt_archive.py", "rights", "--basis", "owner", "--note", "synthetic", env=env)
        rc, out = run("yt_acquire.py", "fetch", "CCCCCCCCCC3", "--project", proj, "--retries", "1",
                      env={**env, "FAKE_TRUNCATE": "1"})
        assert rc == 4 and "verification FAILED" in out, out
        assert not (proj / "00 - Source/youtube/CCCCCCCCCC3/CCCCCCCCCC3.mp4").exists()
        blocker = proj / "00 - Source/youtube/EEEEEEEEEE5"
        blocker.mkdir(parents=True)
        (blocker / "EEEEEEEEEE5.mp4").write_bytes(b"precious original")
        rc, out = run("yt_acquire.py", "fetch", "EEEEEEEEEE5", "--project", proj, env=env)
        assert rc == 3 and (blocker / "EEEEEEEEEE5.mp4").read_bytes() == b"precious original", out
        rc, out = run("yt_acquire.py", "fetch", "BBBBBBBBBB2", "--project", proj, env=env)
        assert rc == 1 and "no stream formats" in out, out
        rc, out = run("yt_acquire.py", "fetch", "CCCCCCCCCC3", "--project", Path(t) / "absent", env=env)
        assert rc != 0


@case
def import_registers_in_place_or_clones_without_touching_the_source():
    needs_ffmpeg()
    with tempfile.TemporaryDirectory() as t:
        media = clip(Path(t) / "master_export.mp4", 3)
        before = media.read_bytes()
        proj = project(t)
        env = {"FILM_EDITOR_HOME": str(Path(t) / "home")}
        rc, out = run("yt_acquire.py", "import", media, "--video-id", "AAAAAAAAAA1", "--project", proj, "--kind", "master", env=env)
        assert rc == 0 and "reference" in out, out
        rc, out = run("yt_acquire.py", "import", media, "--video-id", "AAAAAAAAAA1", "--project", proj, "--kind", "takeout",
                      "--copy", env=env)
        assert rc == 0, out
        copy = proj / "00 - Source/recovered/AAAAAAAAAA1/takeout/master_export.mp4"
        assert copy.read_bytes() == before and not os.access(copy, os.W_OK)
        rc, out = run("yt_acquire.py", "import", media, "--video-id", "AAAAAAAAAA1", "--project", proj, "--kind", "takeout",
                      "--copy", env=env)
        assert rc == 0 and "already imported" in out
        link = Path(t) / "link.mp4"
        link.symlink_to(media)
        rc, out = run("yt_acquire.py", "import", link, "--video-id", "AAAAAAAAAA1", "--project", proj, "--kind", "original", env=env)
        assert rc == 3
        rc, out = run("yt_acquire.py", "status", "AAAAAAAAAA1", "--project", proj, env=env)
        assert "best available source: master" in out, out
        assert media.read_bytes() == before


@case
def find_sources_ranks_master_and_footage_by_fingerprint():
    needs_ffmpeg()
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        lib = t / "Media Library"
        (lib / "Trip 2014 raw").mkdir(parents=True)
        (lib / "Exports").mkdir()
        shot_a = clip(lib / "Trip 2014 raw/clip_0001.mp4", 4, pattern="testsrc2", tone=300)
        shot_b = clip(lib / "Trip 2014 raw/clip_0002.mp4", 4, pattern="smptebars", tone=900, noise=0.05)
        other = clip(lib / "Trip 2014 raw/unrelated.mp4", 4, pattern="color=c=0x885522", vf="drawgrid=w=40:h=40:t=3:c=white", tone=1200, w=640, h=360)
        film = t / "film.mp4"
        ff("-i", shot_a, "-i", shot_b, "-filter_complex", "[0:v][0:a][1:v][1:a]concat=n=2:v=1:a=1[v][a]", "-map", "[v]",
           "-map", "[a]", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", film)
        master = lib / "Exports/road_trip_coast_final.mov"
        ff("-i", film, "-c:v", "libx264", "-crf", "12", "-preset", "ultrafast", "-c:a", "aac", master)
        (lib / "Exports/Road Trip Coast.prproj").write_bytes(b"\x1f\x8b fake project")
        digest = {p: p.read_bytes() for p in lib.rglob("*") if p.is_file()}
        d, env = fake_ytdlp(t, durations=[8, 95, 600, 300, 45])
        run("yt_archive.py", "discover", "@creator_one", "--details", "10", env=env)
        proj = project(t)
        rc, out = run("yt_acquire.py", "find-sources", "AAAAAAAAAA1", "--project", proj, "--search", lib,
                      "--reference", film, env=env)
        assert rc == 0, out
        rep = json.loads((proj / ".film-editor/remaster/AAAAAAAAAA1/source-candidates.json").read_text())
        by = {Path(c["path"]).name: c for c in rep["candidates"]}
        assert by["road_trip_coast_final.mov"]["role"] == "master" and by["road_trip_coast_final.mov"]["confidence"] == "high", by
        assert any("frames match" in e for e in by["road_trip_coast_final.mov"]["evidence"])
        assert by["Road Trip Coast.prproj"]["role"] == "project"
        for name in ("clip_0001.mp4", "clip_0002.mp4"):
            assert by[name]["role"] == "original-footage" and by[name].get("appears_at") is not None, by.get(name)
        assert by.get("unrelated.mp4", {"confidence": "low"})["confidence"] == "low"
        assert all(p.read_bytes() == b for p, b in digest.items()), "search must not modify anything"


# ---------------------------------------------------------------- analysis, modes, previews, Premiere package

def synthetic_film(t):
    """Three shots: a clean pattern, a dark blue-cast noisy shot, and a repeat of the first (repetition)."""
    t = Path(t)
    a = clip(t / "s1.mp4", 3, tone=300)
    b = clip(t / "s2.mp4", 3, pattern="smptebars", tone=500, noise=0.2,
             vf="eq=brightness=-0.25:contrast=0.7,colorbalance=bm=0.35:rm=-0.2,noise=alls=40:allf=t")
    c = clip(t / "s3.mp4", 3, tone=300)
    film = t / "Source" / "film.mp4"
    film.parent.mkdir()
    ff("-i", a, "-i", b, "-i", c, "-filter_complex", "[0:v][0:a][1:v][1:a][2:v][2:a]concat=n=3:v=1:a=1[v][a]",
       "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", film)
    return film


@case
def assess_measures_issues_shots_and_reframing():
    needs_ffmpeg()
    with tempfile.TemporaryDirectory() as t:
        film = synthetic_film(t)
        before = film.read_bytes()
        rc, out = run("remaster.py", "assess", film, film.parent / "analysis")
        assert rc != 0 and "REFUSING" in out, "analysis never goes next to the source"
        out_dir = Path(t) / "proj/.film-editor/remaster/film"
        rc, out = run("remaster.py", "assess", film, out_dir, "--frames", "4")
        assert rc == 0, out
        doc = json.loads((out_dir / "assessment.json").read_text())
        assert doc["pacing"]["shots"] >= 3, doc["pacing"]
        kinds = {i["kind"] for i in doc["issues"]}
        assert kinds & {"underexposure", "low contrast", "white balance", "shot-to-shot colour inconsistency", "noise"}, kinds
        assert all(s.get("vertical") for s in doc["shots"]) and doc["reframing"]["vertical_ready"] is not None
        assert doc["measurements"]["audio"]["integrated_lufs"] is not None
        assert len(doc["frames"]) >= 3 and all(Path(f["path"]).exists() for f in doc["frames"])
        md = (out_dir / "assessment.md").read_text()
        for head in ("Source quality", "Technical problems", "Creative opportunities", "Restoration feasibility",
                     "Recommended approach", "Risks and limitations", "Not measured"):
            assert f"## {head}" in md, head
        assert film.read_bytes() == before


def assessed(t):
    film = synthetic_film(t)
    out_dir = Path(t) / "proj/.film-editor/remaster/film"
    rc, out = run("remaster.py", "assess", film, out_dir, "--quick", "--frames", "2")
    assert rc == 0, out
    return film, out_dir


@case
def plans_enforce_the_three_modes():
    needs_ffmpeg()
    R = load("remaster")
    with tempfile.TemporaryDirectory() as t:
        film, a = assessed(t)
        plans = Path(t) / "plans"
        rc, out = run("remaster.py", "plan", a / "assessment.json", plans, "--mode", "faithful")
        assert rc == 0, out
        fp = sorted(plans.glob("*faithful*"))[0]
        plan = json.loads(fp.read_text())
        assert plan["corrections"] and not {c["op"] for c in plan["corrections"]} & R.STRUCTURAL
        assert len(plan["segments"]) == json.loads((a / "assessment.json").read_text())["pacing"]["shots"]
        assert run("remaster.py", "validate", fp)[0] == 0
        tampered = dict(plan, segments=plan["segments"][1:])
        bad = Path(t) / "bad.plan.json"
        bad.write_text(json.dumps(tampered))
        rc, out = run("remaster.py", "validate", bad)
        assert rc == 1 and "keep every original shot" in out, out
        bad.write_text(json.dumps(dict(plan, corrections=plan["corrections"] + [{"op": "reorder", "params": {}}])))
        assert run("remaster.py", "validate", bad)[0] == 1
        rc, out = run("remaster.py", "plan", a / "assessment.json", plans, "--mode", "faithful", "--deliverable", "reel")
        assert rc != 0, "faithful restoration keeps the original frame"
        rc, out = run("remaster.py", "plan", a / "assessment.json", plans, "--mode", "creative", "--deliverable", "reel",
                      "--from", fp)
        assert rc == 0 and "new lineage" in out, out
        assert json.loads(fp.read_text()) == plan, "the faithful plan is never changed"
        cp = json.loads(sorted(plans.glob("*creative_reel*"))[0].read_text())
        assert cp["lineage"]["from_mode"] == "faithful" and all("x" in s and "frame" in s for s in cp["segments"])
        rev = dict(cp, segments=list(reversed(cp["segments"])))
        bad.write_text(json.dumps(rev))
        rc, out = run("remaster.py", "validate", bad)
        assert rc == 1 and "story order" in out
        rc, out = run("remaster.py", "plan", a / "assessment.json", plans, "--mode", "directors-cut")
        dp = json.loads(sorted(plans.glob("*directors-cut*"))[0].read_text())
        assert rc == 0 and len(dp["treatments"]) == 3 and len({t["name"] for t in dp["treatments"]}) == 3
        rc, _ = run("remaster.py", "plan", a / "assessment.json", plans, "--mode", "faithful")
        assert len(list(plans.glob("*faithful_yt_v*.plan.json"))) == 2, "versions are never overwritten"


@case
def previews_are_labelled_ffmpeg_and_pass_export_qa():
    needs_ffmpeg()
    with tempfile.TemporaryDirectory() as t:
        film, a = assessed(t)
        plans, prev = Path(t) / "plans", Path(t) / "proj/.film-editor/remaster/film/previews"
        run("remaster.py", "plan", a / "assessment.json", plans, "--mode", "faithful")
        run("remaster.py", "plan", a / "assessment.json", plans, "--mode", "creative", "--deliverable", "reel")
        fp, cp = sorted(plans.glob("*faithful*"))[0], sorted(plans.glob("*creative*"))[0]
        rc, out = run("remaster.py", "preview", fp, prev, "--compare", "split", "--height", "360", "--preset", "ultrafast")
        assert rc == 0 and "not a Premiere sequence" in out, out
        mp4 = sorted(prev.glob("*faithful*compare_v01.mp4"))[0]
        label = json.loads(mp4.with_suffix(".preview.json").read_text())
        assert label["kind"] == "ffmpeg-preview" and label["premiere_sequence"] is False
        rc, out = run("verify_export.py", mp4, Path(t) / "qa", "--width", "640", "--height", "360", "--fps", "30")
        assert rc == 0, out
        rc, out = run("remaster.py", "preview", cp, prev, "--height", "360", "--preset", "ultrafast", "--start", "1", "--duration", "4")
        assert rc == 0, out
        v = sorted(prev.glob("*creative_reel*"))[0]
        p = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "stream=width,height:format=duration",
                            "-of", "json", str(v)], capture_output=True, text=True)
        j = json.loads(p.stdout)
        assert (j["streams"][0]["width"], j["streams"][0]["height"]) == (360, 640), j
        assert abs(float(j["format"]["duration"]) - 4.0) < 0.3, j
        run("remaster.py", "preview", fp, prev, "--compare", "split", "--height", "360", "--preset", "ultrafast")
        assert len(list(prev.glob("*faithful*compare_v0*.mp4"))) == 2, "previews are versioned, never overwritten"


@case
def premiere_package_uses_only_allowed_connector_tools():
    needs_ffmpeg()
    R = load("remaster")
    with tempfile.TemporaryDirectory() as t:
        film, a = assessed(t)
        plans, pk = Path(t) / "plans", Path(t) / "proj/.film-editor/remaster/film/premiere"
        run("remaster.py", "plan", a / "assessment.json", plans, "--mode", "faithful")
        rc, out = run("remaster.py", "build", sorted(plans.glob("*faithful*"))[0], pk, "--proj", "TST")
        assert rc == 0 and "not applied" in out, out
        apply = json.loads(sorted(pk.glob("*premiere-apply*.json"))[0].read_text())
        assert apply["status"].startswith("planned: NOT executed")
        names = [s["sequence"] for s in apply["sequences"]]
        assert names == ["TST YT original-reference v01 film", "TST YT restoration v01 film"], names
        for s in apply["sequences"]:
            ET.parse(s["xml"])                                    # well-formed FCP XML from edit_build
        deny = json.loads((ROOT / "assets/harness/claude-settings.json").read_text())["permissions"]["deny"]
        denied = {d.split("__")[-1] for d in deny}
        tools = {s["tool"] for s in apply["steps"] if "tool" in s}
        assert tools <= R.ALLOWED_TOOLS and not tools & denied, tools & denied
        assert {"create_checkpoint", "create_bin", "import_media", "apply_effect", "export_frame", "export_sequence"} <= tools
        assert any("session.py claim --premiere" in p for p in apply["preconditions"])
        lum = [s for s in apply["steps"] if s.get("tool") == "set_effect_property"]
        assert all("verify" in s for s in lum)


@case
def mezzanine_only_when_needed_and_never_in_place():
    needs_ffmpeg()
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        (t / "src").mkdir()
        mp4 = clip(t / "src/a.mp4", 2)
        rc, out = run("remaster.py", "mezzanine", mp4, t / "mez")
        assert rc == 0 and "not needed" in out
        webm = t / "src/b.webm"
        ff("-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=2", "-f", "lavfi", "-i", "sine=d=2",
           "-c:v", "libvpx-vp9", "-b:v", "200k", "-deadline", "realtime", "-c:a", "libopus", "-shortest", webm)
        before = webm.read_bytes()
        rc, out = run("remaster.py", "mezzanine", webm, t / "mez")
        assert rc == 0 and "ProRes" in out, out
        assert list((t / "mez").glob("b_mezzanine_v01.mov")) and webm.read_bytes() == before


def variant_film(t, name, w, h, audio=True):
    t = Path(t)
    parts = [clip(t / f"{name}{i}.mp4", 2, w=w, h=h, pattern=pat, tone=300 + 200 * i)
             for i, pat in enumerate(("testsrc2", "smptebars", "rgbtestsrc"))]
    film = t / f"{name}_src" / f"{name}.mp4"
    film.parent.mkdir()
    ins = sum((["-i", str(x)] for x in parts), [])
    if audio:
        ff(*ins, "-filter_complex", "[0:v][0:a][1:v][1:a][2:v][2:a]concat=n=3:v=1:a=1[v][a]", "-map", "[v]", "-map", "[a]",
           "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", film)
    else:
        ff(*ins, "-filter_complex", "[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]", "-map", "[v]",
           "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", film)
    return film


@case
def non_16x9_vertical_and_silent_sources_preview_in_every_mode():
    needs_ffmpeg()
    with tempfile.TemporaryDirectory() as t:
        for name, w, h, audio in (("sd43", 640, 480, True), ("phone", 360, 640, True), ("silent", 640, 360, False)):
            film = variant_film(t, name, w, h, audio)
            out = Path(t) / "proj/.film-editor/remaster" / name
            rc, o = run("remaster.py", "assess", film, out, "--quick", "--frames", "2")
            assert rc == 0, o
            for mode, deliv in (("faithful", "yt"), ("creative", "yt"), ("creative", "reel"), ("creative", "square"),
                                ("directors-cut", "yt")):
                rc, o = run("remaster.py", "plan", out / "assessment.json", out / "plans", "--mode", mode, "--deliverable", deliv)
                assert rc == 0, (name, mode, deliv, o)
            for plan in sorted((out / "plans").glob("*.plan.json")):
                rc, o = run("remaster.py", "preview", plan, out / "previews", "--height", "240", "--preset", "ultrafast")
                assert rc == 0, (name, plan.name, o)
            assert not list((out / "previews").glob("*.filter.txt"))
            sizes = set()
            for mp4 in (out / "previews").glob("*.mp4"):
                p = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "stream=width,height",
                                    "-of", "csv=p=0", str(mp4)], capture_output=True, text=True)
                sizes.add(p.stdout.strip())
            assert {"426,240", "240,426", "240,240"} <= sizes, (name, sizes)


@case
def validation_rejects_unsafe_or_mixed_plans():
    needs_ffmpeg()
    R = load("remaster")
    with tempfile.TemporaryDirectory() as t:
        film, a = assessed(t)
        plans = Path(t) / "plans"
        run("remaster.py", "plan", a / "assessment.json", plans, "--mode", "faithful")
        run("remaster.py", "plan", a / "assessment.json", plans, "--mode", "creative")
        fp = json.loads(sorted(plans.glob("*faithful*"))[0].read_text())
        cp = json.loads(sorted(plans.glob("*creative*"))[0].read_text())
        assert not R.validate(fp) and not R.validate(cp)
        bad = [dict(fp, source="concat:/etc/passwd|x"), dict(fp, source="http://example.com/a.mp4"),
               dict(fp, video_id="../../etc"), dict(fp, assessment=str(Path(t) / "missing.json")),
               dict(fp, corrections=[{"op": "exposure", "params": {"brightness": "0.1,drawtext=text=x", "contrast": 1}}]),
               dict(fp, corrections=[{"op": "upscale", "params": {"height": 99999, "filter": "lanczos"}}]),
               dict(cp, treatments=[{}]), dict(cp, segments=[]), dict(fp, mode="weird")]
        for b in bad:
            assert R.validate(b), b
        assert any("assessment cannot be read" in x for x in R.validate(dict(fp, assessment="")))


@case
def packages_for_two_films_never_overwrite_each_other():
    needs_ffmpeg()
    with tempfile.TemporaryDirectory() as t:
        pk = Path(t) / "premiere"
        built = {}
        for name in ("one", "two"):
            film = variant_film(t, name, 640, 360)
            out = Path(t) / "proj/.film-editor/remaster" / name
            run("remaster.py", "assess", film, out, "--quick", "--frames", "1")
            for mode in ("faithful", "creative"):
                rc, o = run("remaster.py", "plan", out / "assessment.json", out / "plans", "--mode", mode)
                assert rc == 0, o
                rc, o = run("remaster.py", "build", sorted((out / "plans").glob(f"*{mode}*"))[0], pk, "--proj", "TST")
                assert rc == 0, o
            built[name] = film
        for name, film in built.items():
            ref = json.loads((pk / f"TST_YT_original-reference_{name}_v01.intent.json").read_text())
            assert Path(ref["media"]["S"]) == film.resolve()
            assert film.name in (pk / f"TST_YT_original-reference_v01_{name}.xml").read_text()
        applies = sorted(pk.glob("*premiere-apply*.json"))
        assert len(applies) == 4, [p.name for p in applies]
        for ap in applies:
            steps = json.loads(ap.read_text())["steps"]
            order = [s.get("tool") for s in steps]
            assert order.index("set_active_sequence") < order.index("rename_track")
            assert "add_markers" not in order and "add_project_item_marker" in order


@case
def rights_are_scoped_to_the_channel():
    needs_ffmpeg()
    with tempfile.TemporaryDirectory() as t:
        media = clip(Path(t) / "synthetic.mp4", 4)
        d, env = fetch_env(t, media)
        info = json.loads((d / "videos" / "EEEEEEEEEE5.json").read_text())
        info["channel_id"] = "UCyyyyyyyyyyyyyyyyyyyyyy"
        (d / "videos" / "EEEEEEEEEE5.json").write_text(json.dumps(info))
        run("yt_archive.py", "discover", "EEEEEEEEEE5", "--name", "creator-one", "--refresh", env=env)
        rc, out = run("yt_archive.py", "rights", "--basis", "owner", "--note", "mine", env=env)
        assert rc == 1 and "several channels" in out, out
        rc, out = run("yt_archive.py", "rights", "--basis", "owner", "--note", "mine", "--channel", "UCxxxxxxxxxxxxxxxxxxxxxx", env=env)
        assert rc == 0, out
        proj = project(t)
        rc, out = run("yt_acquire.py", "fetch", "EEEEEEEEEE5", "--project", proj, env=env)
        assert rc == 3 and "not this video's channel" in out, out
        rc, out = run("yt_acquire.py", "fetch", "AAAAAAAAAA1", "--project", proj, env=env)
        assert rc == 0, out
        rc, out = run("yt_acquire.py", "fetch", "AAAAAAAAAA1", "--project", proj, "--source-dir", "../escape", env=env)
        assert rc != 0 and not (Path(t) / "escape").exists()


@case
def assess_allows_an_in_place_master_at_the_project_root():
    needs_ffmpeg()
    with tempfile.TemporaryDirectory() as t:
        proj = project(t)
        master = clip(proj / "master_export.mp4", 2)
        rc, out = run("remaster.py", "assess", master, proj / ".film-editor/remaster/master", "--quick", "--frames", "1")
        assert rc == 0, out
        rc, out = run("remaster.py", "assess", master, proj / "analysis", "--quick")
        assert rc != 0 and "REFUSING" in out


# ---------------------------------------------------------------- routing and documentation

PHRASES = ["Browse my YouTube channel", "Download one of my old films", "Remaster this YouTube video",
           "Restore my old home movies", "Find the original footage for this published video",
           "Make a modern director's cut of this travel film", "Turn my old vacation videos into Instagram reels",
           "Review my YouTube archive and recommend films worth revisiting"]


@case
def skill_routes_youtube_requests_to_the_reference():
    skill = (ROOT / "SKILL.md").read_text()
    desc = skill.split("---")[1]
    assert "YouTube" in desc and "remaster" in desc.lower()
    assert "references/youtube-remastering.md" in skill
    ref = (ROOT / "references/youtube-remastering.md").read_text()
    for p in PHRASES:
        assert p.lower() in ref.lower(), f"routing example missing: {p}"
    for s in ("yt_archive.py", "yt_acquire.py", "remaster.py"):
        assert f"scripts/{s}" in ref
    readme = (ROOT / "README.md").read_text()          # the README stays short: it links the dedicated guide
    assert "docs/youtube-archive.md" in readme
    assert (ROOT / "docs/youtube-archive.md").read_text().startswith("# YouTube Archive")


def main():
    ENV.apply()
    only = sys.argv[sys.argv.index("-k") + 1] if "-k" in sys.argv else ""
    passed = failed = skipped = 0
    for fn in CASES:
        if only not in fn.__name__:
            continue
        try:
            fn()
            print(f"PASS  {fn.__name__}")
            passed += 1
        except Skip as e:
            print(f"SKIP  {fn.__name__}: {e}")
            skipped += 1
        except Exception as e:                         # noqa: BLE001 - report every failure and continue
            print(f"FAIL  {fn.__name__}: {type(e).__name__}: {e}")
            failed += 1
    print(f"\n{passed} passed, {failed} failed, {skipped} skipped")
    return 1 if failed else 0


# the same cases under unittest discovery (python3 -m unittest discover -s tests)
Cases = cases_testcase(__name__, CASES, Skip)


if __name__ == "__main__":
    sys.exit(main())
