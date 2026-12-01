#!/usr/bin/env python3
"""Evidence-based song identification and on-screen song-title consistency.

Standard library only (plus ffmpeg and whisper.cpp's whisper-cli for `transcribe`). No network calls: candidate
lyrics come from the caller. See references/song-manifest.md.

  song_manifest.py validate MANIFEST.json
  song_manifest.py transcribe CLIP --in S --out S [--in S --out S ...] [--candidates LYRICS.json]
                   [--model PATH] [--language auto] [--json]
  song_manifest.py check --manifest MANIFEST.json --plan PLAN.json [--plan PLAN.json ...] [--allow-probable] [--json]

A manifest lists, per source clip, the song segments heard in it (source in/out seconds), each with a status
(verified | probable | unresolved), a confidence in [0, 1] and the evidence it rests on (lyrics, melody,
recognition, setlist, visual, tempo, chronology). `check` maps every on-screen song title in native-builder plans
to the audio under it and reports titles whose audio is another song, titles over unresolved (or, without
--allow-probable, probable) songs, titles over audio no segment covers, and one clip segment titled differently in
two sequences.

Exit codes: 0 ok, 2 invalid manifest or consistency problems, 1 usage or tool error.
"""
import argparse
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path

SCHEMA = 1
KIND = "film-editor/song-manifest"
STATUSES = ("verified", "probable", "unresolved")
EVIDENCE_TYPES = ("lyrics", "melody", "recognition", "setlist", "visual", "tempo", "chronology")
VERIFIED_MIN_CONFIDENCE = 0.8
VERIFIED_MIN_EVIDENCE_TYPES = 2
DEFAULT_MODEL = "~/.film-editor/models/ggml-large-v3-turbo.bin"


class ManifestError(Exception):
    pass


# ---------------------------------------------------------------- schema

def validate(doc):
    """Problems with a song manifest (empty when valid). Hand-written: the skill is stdlib only."""
    errs = []
    if not isinstance(doc, dict):
        return ["not a JSON object"]
    if doc.get("schema") != SCHEMA:
        errs.append(f"schema must be {SCHEMA}")
    if doc.get("kind") != KIND:
        errs.append(f"kind must be {KIND!r}")
    songs = doc.get("songs", [])
    if not isinstance(songs, list):
        errs.append("songs must be a list")
        songs = []
    names = set()
    for i, s in enumerate(songs):
        if not isinstance(s, dict) or not isinstance(s.get("title"), str) or not s["title"].strip():
            errs.append(f"songs[{i}] needs a title")
            continue
        if not isinstance(s.get("aliases", []), list):
            errs.append(f"songs[{i}].aliases must be a list")
        names.add(norm(s["title"]))
    clips = doc.get("clips")
    if not isinstance(clips, list):
        return errs + ["clips must be a list"]
    seen = set()
    for ci, c in enumerate(clips):
        where = f"clips[{ci}]"
        if not isinstance(c, dict) or not isinstance(c.get("src"), str) or not c["src"]:
            errs.append(f"{where} needs src")
            continue
        if c["src"] in seen:
            errs.append(f"{where}: src {c['src']!r} listed twice")
        seen.add(c["src"])
        segs = c.get("segments")
        if not isinstance(segs, list):
            errs.append(f"{where}.segments must be a list")
            continue
        prev_out = None
        for si, s in enumerate(segs):
            w = f"{where}.segments[{si}]"
            if not isinstance(s, dict):
                errs.append(f"{w} is not an object")
                continue
            a, b = s.get("src_in"), s.get("src_out")
            if not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in (a, b)) or a < 0 or b <= a:
                errs.append(f"{w}: src_in/src_out must be numbers with 0 <= src_in < src_out")
                continue
            if prev_out is not None and a < prev_out:
                errs.append(f"{w} overlaps or precedes the previous segment (segments are sorted, non-overlapping)")
            prev_out = b
            st, song, conf = s.get("status"), s.get("song"), s.get("confidence")
            if st not in STATUSES:
                errs.append(f"{w}: status must be one of {STATUSES}")
            if not isinstance(conf, (int, float)) or isinstance(conf, bool) or not 0 <= conf <= 1:
                errs.append(f"{w}: confidence must be a number in [0, 1]")
                conf = None
            ev = s.get("evidence", [])
            if not isinstance(ev, list):
                errs.append(f"{w}.evidence must be a list")
                ev = []
            types = set()
            for ei, e in enumerate(ev):
                if not isinstance(e, dict) or e.get("type") not in EVIDENCE_TYPES:
                    errs.append(f"{w}.evidence[{ei}].type must be one of {EVIDENCE_TYPES}")
                    continue
                if not isinstance(e.get("detail"), str) or not e["detail"].strip():
                    errs.append(f"{w}.evidence[{ei}] needs a detail (what was observed)")
                types.add(e["type"])
            if st in ("verified", "probable"):
                if not isinstance(song, str) or not song.strip():
                    errs.append(f"{w}: a {st} segment names its song")
                elif names and norm(song) not in names:
                    errs.append(f"{w}: song {song!r} is not in songs[]")
                if not ev:
                    errs.append(f"{w}: a {st} segment needs evidence")
            if st == "verified":
                if conf is not None and conf < VERIFIED_MIN_CONFIDENCE:
                    errs.append(f"{w}: verified needs confidence >= {VERIFIED_MIN_CONFIDENCE}")
                if len(types) < VERIFIED_MIN_EVIDENCE_TYPES:
                    errs.append(f"{w}: verified needs at least {VERIFIED_MIN_EVIDENCE_TYPES} independent evidence types "
                                f"(has {sorted(types) or 'none'})")
            if st == "unresolved" and song not in (None, ""):
                errs.append(f"{w}: an unresolved segment names no song (use candidates[])")
            if not isinstance(s.get("candidates", []), list):
                errs.append(f"{w}.candidates must be a list")
    return errs


def load(path):
    try:
        doc = json.loads(Path(path).read_text())
    except (OSError, ValueError) as e:
        raise ManifestError(f"{path}: cannot read the song manifest ({e})")
    errs = validate(doc)
    if errs:
        raise ManifestError(f"{path} is invalid: " + "; ".join(errs))
    return doc


def norm(text):
    """Comparison key for titles and lyrics: accents, case and punctuation folded."""
    t = unicodedata.normalize("NFKD", str(text or ""))
    t = "".join(ch for ch in t if not unicodedata.combining(ch)).casefold()
    return re.sub(r"[^\w]+", " ", t).strip()


def song_key(doc, title):
    """The canonical song a title or segment names (aliases resolved), as a norm() key."""
    k = norm(title)
    for s in doc.get("songs", []):
        if k == norm(s["title"]) or k in {norm(a) for a in s.get("aliases", [])}:
            return norm(s["title"])
    return k


# ---------------------------------------------------------------- transcription + lyric matching

def words(text):
    return norm(text).split()


def lyric_score(transcript, lyrics):
    """How well a transcript matches a song's lyrics, in [0, 1]: the best fuzzy match of the transcript against
    any lyric window of the same length, blended with the share of the transcript's content words found in the
    lyrics. Whisper mishears sung words, so neither alone is enough."""
    t, l = words(transcript), words(lyrics)
    if not t or not l:
        return 0.0
    n = len(t)
    best = 0.0
    step = max(1, n // 4)
    for i in range(0, max(1, len(l) - n + 1), step):
        best = max(best, difflib.SequenceMatcher(None, t, l[i:i + n]).ratio())
    if len(l) < n:
        best = max(best, difflib.SequenceMatcher(None, t, l).ratio())
    content = [w for w in t if len(w) >= 3]
    vocab = set(l)
    overlap = sum(1 for w in content if w in vocab) / len(content) if content else 0.0
    return round(0.6 * best + 0.4 * overlap, 3)


def rank_candidates(transcript, candidates):
    """[{song, score}] best first. candidates: {song title: lyrics text} supplied by the caller."""
    return sorted(({"song": s, "score": lyric_score(transcript, ly)} for s, ly in candidates.items()),
                  key=lambda r: -r["score"])


def whisper_command(wav, out_prefix, model, language="auto", binary="whisper-cli"):
    return [binary, "-m", str(model), "-f", str(wav), "-l", language, "-oj", "-of", str(out_prefix), "-np"]


def extract_window(clip, t_in, t_out, wav):
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{t_in:.3f}", "-t", f"{t_out - t_in:.3f}",
           "-i", str(clip), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise ManifestError(f"ffmpeg could not extract {t_in}-{t_out} s of {clip}: {r.stderr.strip()[-300:]}")


def transcribe_window(clip, t_in, t_out, model=None, language="auto", binary=None, runner=subprocess.run):
    """Transcript text of one clip window with whisper.cpp. The model path is configurable
    (FILM_EDITOR_WHISPER_MODEL, else DEFAULT_MODEL); the binary is FILM_EDITOR_WHISPER_CLI or whisper-cli."""
    model = Path(os.path.expanduser(model or os.environ.get("FILM_EDITOR_WHISPER_MODEL") or DEFAULT_MODEL))
    binary = binary or os.environ.get("FILM_EDITOR_WHISPER_CLI") or "whisper-cli"
    if not model.is_file():
        raise ManifestError(f"whisper model not found: {model} (download a ggml model, or pass --model)")
    if runner is subprocess.run and not shutil.which(binary) and not Path(binary).is_file():
        raise ManifestError(f"{binary} not found: install whisper.cpp (brew install whisper-cpp), or set FILM_EDITOR_WHISPER_CLI")
    with tempfile.TemporaryDirectory(prefix="fe-whisper-") as td:
        wav, prefix = Path(td) / "window.wav", Path(td) / "window"
        extract_window(clip, t_in, t_out, wav)
        r = runner(whisper_command(wav, prefix, model, language, binary), capture_output=True, text=True)
        if r.returncode != 0:
            raise ManifestError(f"whisper-cli failed on {clip} {t_in}-{t_out} s: {(r.stderr or '').strip()[-300:]}")
        try:
            j = json.loads(Path(f"{prefix}.json").read_text())
        except (OSError, ValueError) as e:
            raise ManifestError(f"whisper-cli wrote no readable JSON ({e})")
    return " ".join((seg.get("text") or "").strip() for seg in j.get("transcription", [])).strip()


def lyrics_evidence(clip, windows, candidates, **kw):
    """Per window: transcript, ranked candidates and a ready `lyrics` evidence item for the best match. The
    evidence is a suggestion: a song becomes verified only with a second, independent kind of evidence."""
    out = []
    for t_in, t_out in windows:
        text = transcribe_window(clip, t_in, t_out, **kw)
        ranked = rank_candidates(text, candidates) if candidates else []
        best = ranked[0] if ranked else None
        item = {"src_in": t_in, "src_out": t_out, "transcript": text, "candidates": ranked}
        if best and best["score"] > 0:
            item["evidence"] = {"type": "lyrics", "confidence": best["score"],
                                "detail": f"whisper transcript matches {best['song']!r} lyrics (score {best['score']:.2f}): "
                                          f"\"{text[:120]}\""}
        out.append(item)
    return out


# ---------------------------------------------------------------- title consistency

def _plan_titles(plan):
    """On-screen song titles in a plan: plan.titles[], plan.graphics[] and video items that carry a `song` (or
    role "title" with a `text`). Each as {song, t0, t1, where}."""
    out = []
    for key in ("titles", "graphics"):
        for i, t in enumerate(plan.get(key) or []):
            song = t.get("song") or (t.get("text") if t.get("kind", "song") == "song" else None)
            t0, t1 = t.get("t0", t.get("seq_in")), t.get("t1", t.get("seq_out"))
            if song and t0 is not None and t1 is not None:
                out.append({"song": song, "t0": float(t0), "t1": float(t1), "where": f"{key}[{i}]"})
    for i, v in enumerate(plan.get("video") or []):
        song = v.get("song") or (v.get("text") if v.get("role") == "title" else None)
        if song:
            out.append({"song": song, "t0": float(v["t0"]), "t1": float(v["t1"]), "where": f"video[{i}]"})
    return out


def _source_at(plan, t):
    """(src, source time) of the programme audio at sequence time t: the audio item under it (spine first), else
    a picture clip under it (its linked audio)."""
    def at(items):
        for it in items:
            if float(it["t0"]) <= t < float(it["t1"]):
                return it["src"], float(it.get("sourceIn") or 0) + (t - float(it["t0"]))
        return None
    auds = list(plan.get("audio") or [])
    auds.sort(key=lambda a: 0 if a.get("role") in (None, "spine", "music") else 1)
    clips = [v for v in plan.get("video") or [] if v.get("kind") in (None, "clip") and not v.get("song")
             and v.get("role") != "title"]
    return at(auds) or at(clips)


def _segment(doc, src, st):
    names = {src, os.path.basename(src)}
    for c in doc["clips"]:
        if c["src"] in names or os.path.basename(c["src"]) in names:
            for i, s in enumerate(c["segments"]):
                if s["src_in"] <= st < s["src_out"]:
                    return c["src"], i, s
            return c["src"], None, None
    return None, None, None


def check(doc, plans, allow_probable=False):
    """plans: {sequence name: plan dict}. Problems: [{kind, sequence, title, ...}]."""
    problems, titled = [], {}
    for seq, plan in plans.items():
        for t in _plan_titles(plan):
            mid = (t["t0"] + t["t1"]) / 2
            base = {"sequence": seq, "title": t["song"], "where": t["where"], "t0": t["t0"], "t1": t["t1"]}
            src = _source_at(plan, mid)
            if src is None:
                problems.append(dict(base, kind="no-audio", why=f"no audio under the title at {mid:.2f} s"))
                continue
            clip, idx, seg = _segment(doc, *src)
            if clip is None:
                problems.append(dict(base, kind="unknown-clip", src=src[0],
                                     why=f"{src[0]} is not in the song manifest"))
                continue
            if seg is None:
                problems.append(dict(base, kind="no-segment", src=clip, src_time=round(src[1], 3),
                                     why=f"{clip} @ {src[1]:.2f} s is in no manifest segment"))
                continue
            info = dict(base, src=clip, segment=idx, src_time=round(src[1], 3), status=seg["status"],
                        manifest_song=seg.get("song"))
            if seg["status"] == "unresolved":
                problems.append(dict(info, kind="unresolved", why=f"{clip} segment {idx} is unresolved"))
            elif song_key(doc, seg["song"]) != song_key(doc, t["song"]):
                problems.append(dict(info, kind="mismatch",
                                     why=f"titled {t['song']!r} but the audio is {seg['song']!r} ({seg['status']})"))
            elif seg["status"] == "probable" and not allow_probable:
                problems.append(dict(info, kind="probable",
                                     why=f"{seg['song']!r} is only probable (confidence {seg['confidence']})"))
            titled.setdefault((clip, idx), []).append((seq, t["song"]))
    for (clip, idx), uses in titled.items():
        keys = {song_key(doc, s) for _, s in uses}
        if len(keys) > 1:
            problems.append({"kind": "inconsistent", "src": clip, "segment": idx,
                             "titles": [{"sequence": q, "title": s} for q, s in uses],
                             "why": f"{clip} segment {idx} is titled differently: "
                                    + "; ".join(f"{q}: {s!r}" for q, s in uses)})
    return problems


def load_plans(paths):
    plans = {}
    for p in paths:
        try:
            plan = json.loads(Path(p).read_text())
        except (OSError, ValueError) as e:
            raise ManifestError(f"{p}: cannot read the plan ({e})")
        plans[plan.get("name") or Path(p).stem] = plan
    return plans


def export_check(manifest, plan_paths, allow_probable=False):
    """For finishing and export: [] when every song title is consistent, else readable problem lines."""
    return [p["why"] if p["kind"] == "inconsistent" else f"{p['sequence']}: {p['title']!r} ({p['where']}): {p['why']}"
            for p in check(load(manifest), load_plans(plan_paths), allow_probable)]


# ---------------------------------------------------------------- CLI

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("validate")
    s.add_argument("manifest")
    s = sub.add_parser("transcribe", help="whisper.cpp on clip windows, matched to caller-supplied lyrics")
    s.add_argument("clip")
    s.add_argument("--in", dest="t_in", type=float, action="append", required=True)
    s.add_argument("--out", dest="t_out", type=float, action="append", required=True)
    s.add_argument("--candidates", help='JSON {"Song title": "lyrics text", ...}')
    s.add_argument("--model")
    s.add_argument("--language", default="auto")
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("check", help="on-screen song titles against the manifest")
    s.add_argument("--manifest", required=True)
    s.add_argument("--plan", action="append", required=True)
    s.add_argument("--allow-probable", action="store_true")
    s.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "validate":
            errs = validate(json.loads(Path(a.manifest).read_text()))
            print("valid" if not errs else "INVALID:\n  " + "\n  ".join(errs))
            return 0 if not errs else 2
        if a.cmd == "transcribe":
            if len(a.t_in) != len(a.t_out):
                raise ManifestError("give one --out per --in")
            cands = json.loads(Path(a.candidates).read_text()) if a.candidates else {}
            res = lyrics_evidence(a.clip, list(zip(a.t_in, a.t_out)), cands, model=a.model, language=a.language)
            if a.json:
                print(json.dumps(res, indent=1, ensure_ascii=False))
            else:
                for r in res:
                    print(f"{r['src_in']:.2f}-{r['src_out']:.2f}: \"{r['transcript']}\"")
                    for c in r["candidates"][:3]:
                        print(f"    {c['score']:.2f}  {c['song']}")
            return 0
        if a.cmd == "check":
            probs = check(load(a.manifest), load_plans(a.plan), a.allow_probable)
            if a.json:
                print(json.dumps(probs, indent=1, ensure_ascii=False))
            else:
                for p in probs:
                    print(f"{p['kind'].upper():<13} {p['why']}" + (f"  [{p['sequence']} {p['where']}]" if "sequence" in p else ""))
                print("song titles : " + ("CONSISTENT" if not probs else f"{len(probs)} problems"))
            return 0 if not probs else 2
    except (ManifestError, OSError, ValueError) as e:
        print(f"song_manifest: {e}", file=sys.stderr)
        return 1 if not isinstance(e, ManifestError) or "invalid" not in str(e) else 2
    return 1


if __name__ == "__main__":
    sys.exit(main())
