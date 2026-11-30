#!/usr/bin/env python3
"""Build an offline personal film library from the local Takeout manifest.

    python3 scripts/archive_catalogue.py --project /path/to/archive

No servers, remote assets or dependencies. The catalogue is a read-only snapshot;
regenerate after importing media or updating the manifest's production statuses.
"""
import argparse
import base64
import hashlib
import json
import math
import os
import re
import sys
from pathlib import Path
from urllib.parse import quote, urlsplit, parse_qs

ASSETS = Path(__file__).resolve().parents[1] / "assets" / "archive-catalogue"
STATUSES = {"archived", "selected", "assessing", "planning", "editing", "review", "approved", "published"}


def local_url(value, project, catalogue):
    """Only project-contained local files; symlinks cannot escape the project."""
    if not isinstance(value, str) or not value or "\\" in value or "\x00" in value:
        return None
    candidate = Path(value)
    if candidate.is_absolute() or urlsplit(value).scheme or value.startswith("//"):
        return None
    resolved = (project / candidate).resolve()
    if not resolved.is_relative_to(project) or not resolved.is_file():
        return None
    return quote(os.path.relpath(resolved, catalogue), safe="/")


def youtube_url(film):
    vid = film.get("video_id")
    if isinstance(vid, str) and re.fullmatch(r"[A-Za-z0-9_-]{11}", vid):
        return "https://www.youtube.com/watch?v=" + vid
    raw = film.get("url")
    if isinstance(raw, str):
        try:
            parsed = urlsplit(raw)
            if parsed.scheme == "https" and parsed.hostname in {"youtube.com", "www.youtube.com", "youtu.be"} and not parsed.username and not parsed.port:
                vid = parsed.path.strip("/") if parsed.hostname == "youtu.be" else parse_qs(parsed.query).get("v", [""])[0]
                if re.fullmatch(r"[A-Za-z0-9_-]{11}", vid):
                    return "https://www.youtube.com/watch?v=" + vid
        except ValueError:
            pass
    return None


def number(value):
    try:
        result = float(value)
        return result if math.isfinite(result) and result >= 0 else None
    except (TypeError, ValueError):
        return None


def normalize(manifest, project, catalogue):
    films = []
    for i, raw in enumerate(manifest.get("films", [])):
        if not isinstance(raw, dict):
            continue
        published = str(raw.get("published") or "")
        known_year = published[:4] if re.match(r"^\d{4}(?:-|$)", published) else None
        fallback = str(raw.get("year") or "")
        year = known_year or (fallback if re.fullmatch(r"\d{4}", fallback) else "Unknown year")
        year_evidence = "publication metadata" if known_year else str(raw.get("year_evidence") or "unverified year")
        categories = raw.get("categories") or []
        if not isinstance(categories, list):
            categories = [categories]
        height = number(raw.get("height"))
        quality = "4K" if height and height >= 2160 else "HD" if height and height >= 720 else "SD" if height else "Unknown quality"
        status = str(raw.get("production_status") or "archived")
        editions = raw.get("editions") or []
        films.append({
            "id": str(raw.get("id") or f"film-{i}"), "title": str(raw.get("title") or "Untitled film"),
            "published": published, "year": year, "year_evidence": year_evidence, "description": str(raw.get("description") or ""),
            "categories": [str(x) for x in categories if x is not None], "quality": quality,
            "duration": number(raw.get("duration")), "width": number(raw.get("width")), "height": height,
            "video_codec": str(raw.get("video_codec") or "Unknown"), "audio_codec": str(raw.get("audio_codec") or "Unknown"),
            "status": status, "editions": len(editions) if isinstance(editions, list) else 0,
            "sha256": str(raw.get("sha256") or ""), "local_path": str(raw.get("local_path") or ""),
            "media": local_url(raw.get("preview_path") or raw.get("local_path"), project, catalogue),
            "preview_kind": str(raw.get("preview_kind") or "original"),
            "thumb": local_url(raw.get("thumbnail_path"), project, catalogue), "url": youtube_url(raw),
        })
    return {"films": films, "archives": len(manifest.get("archives", [])),
            "duplicates": len(manifest.get("duplicates", [])), "unresolved": len(manifest.get("unresolved_assets", [])),
            "generated": str(manifest.get("updated_at") or manifest.get("updated") or "Local snapshot"),
            "recommendations": [{"film_id": str(r.get("film_id") or ""), "reason": str(r.get("reason") or ""), "evidence": str(r.get("evidence") or "")} for r in manifest.get("editorial_recommendations", []) if isinstance(r, dict)]}


def build(project):
    project = Path(project).resolve()
    source = project / ".film-editor" / "archive" / "manifest.json"
    manifest = json.loads(source.read_text()) if source.is_file() else {"films": []}
    if not isinstance(manifest, dict) or not isinstance(manifest.get("films", []), list):
        raise ValueError("manifest must be an object containing films[]")
    target = project / "catalogue"
    if target.resolve() != target or (target.exists() and not target.is_dir()):
        raise ValueError("catalogue output must be a real project directory")
    target.mkdir(parents=True, exist_ok=True)
    output = target / "index.html"
    if output.is_symlink():
        raise ValueError("refusing to overwrite a symlink catalogue")
    data = normalize(manifest, project, target)
    # Escaping '<' also prevents user text from closing the inert JSON script tag.
    payload = json.dumps(data, ensure_ascii=True, allow_nan=False).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    js = (ASSETS / "catalogue.js").read_text()
    digest = base64.b64encode(hashlib.sha256(js.encode()).digest()).decode()
    html = (ASSETS / "index.html").read_text().replace("__STYLE__", (ASSETS / "catalogue.css").read_text()).replace("__DATA__", payload).replace("__SCRIPT__", js).replace("__SCRIPT_HASH__", digest)
    temp = output.with_suffix(".html.tmp")
    if temp.is_symlink():
        raise ValueError("refusing symlink temporary output")
    temp.write_text(html)
    temp.replace(output)
    return output, len(data["films"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, type=Path)
    args = parser.parse_args()
    try:
        path, count = build(args.project)
    except (OSError, ValueError, TypeError) as exc:
        print(f"Catalogue error: {exc}", file=sys.stderr)
        return 1
    print(f"Catalogue: {path}\nFilms: {count}\nOpen index.html directly in your browser. Regenerate after manifest changes.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
