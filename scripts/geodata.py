#!/usr/bin/env python3
"""Natural Earth geodata for the motion kit. Standard library only.

  geodata.py fetch [--only NAME ...] [--verify]     download Natural Earth (public domain) into FILM_EDITOR_HOME/geodata
  geodata.py status [--verify]                      what is present (and, with --verify, whether it still matches its SHA-256)
  geodata.py place "Name" [--country X] [--json]    coordinates from the 10m populated places; ambiguous -> a list, never a guess

Layout under FILM_EDITOR_HOME/geodata (default ~/.film-editor/geodata):
  raw/                       the downloads (geojson files and the two raster zips)
  relief/sr50/SR_50M.tif     Natural Earth shaded relief with water, 50m (10800x5400, equirectangular, whole world)
  relief/gray50/GRAY_50M_SR_OB.tif   the grey shaded relief, a neutral base that a style grades with rasterAdjust
  SHA256SUMS                 the hashes the downloads were verified against

Every download is pinned: the SHA-256 is in this file, a mismatch deletes the partial file and fails. Natural Earth is in
the public domain; no credit is required, and the kit's manifest records the sources anyway. Borders are drawn as Natural
Earth draws them (de facto lines, disputed areas as it shows them): check a border that matters to the story.
"""
import argparse
import hashlib
import json
import os
import sys
import tempfile
import unicodedata
import urllib.request
import zipfile
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import storage  # noqa: E402

ATTRIBUTION = "Made with Natural Earth (naturalearthdata.com), public domain."
VECTOR_BASE = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson/"
RASTER_BASE = "https://naciscdn.org/naturalearth/50m/raster/"

# name -> download description. sha256 pins the file as downloaded (geojson, or the zip).
ASSETS = {
    "countries_110m": {"file": "ne_110m_admin_0_countries.geojson", "url": VECTOR_BASE + "ne_110m_admin_0_countries.geojson",
                       "sha256": "6866c877d39cba9c357620878839b336d569f8c662d3cfab4cb1dbe2d39c977f"},
    "countries_50m": {"file": "ne_50m_admin_0_countries.geojson", "url": VECTOR_BASE + "ne_50m_admin_0_countries.geojson",
                      "sha256": "3e458fc036ad0a66411f2c1e6cac49c5d7bfb81cb1123bc513b22511a2b7fdeb"},
    "countries_10m": {"file": "ne_10m_admin_0_countries.geojson", "url": VECTOR_BASE + "ne_10m_admin_0_countries.geojson",
                      "sha256": "239eec57ac17f100a11e2536cffc56752c318b50ae765b0918ff7aab4ce8f255", "optional": True},   # city-to-region maps; about 13 MB
    "coastline_50m": {"file": "ne_50m_coastline.geojson", "url": VECTOR_BASE + "ne_50m_coastline.geojson",
                      "sha256": "271f1c4c1908312bac6b29d158ea1356544beafc129f260005300913aa5ea283"},
    "lakes_50m": {"file": "ne_50m_lakes.geojson", "url": VECTOR_BASE + "ne_50m_lakes.geojson",
                  "sha256": "d350b75978b26fe839b797c2c529b2fb8f47fb3983c03f4964e36d5df9378a52"},
    "rivers_50m": {"file": "ne_50m_rivers_lake_centerlines.geojson", "url": VECTOR_BASE + "ne_50m_rivers_lake_centerlines.geojson",
                   "sha256": "f286e0ce978fde999ca2d7a78c764be08542e19b63cded52b05c12d5173ccc51"},
    "places_10m": {"file": "ne_10m_populated_places_simple.geojson", "url": VECTOR_BASE + "ne_10m_populated_places_simple.geojson",
                   "sha256": "fd3fa867a320cbd5c5b6bb5bc550afeec2939fb2cef688e508007282a55ac42f"},
    "relief_sr50": {"file": "SR_50M.zip", "url": RASTER_BASE + "SR_50M.zip", "unzip_to": "relief/sr50", "extract": "SR_50M.tif",
                    "sha256": "ff810f5f2747463fd8ffa612b23e5f5e5d593a345218976872b6749610976ab7"},
    "relief_gray50": {"file": "GRAY_50M_SR_OB.zip", "url": RASTER_BASE + "GRAY_50M_SR_OB.zip", "unzip_to": "relief/gray50",
                      "extract": "GRAY_50M_SR_OB.tif", "sha256": "60da5a9845131f0f74e5bd36a904957143bb2faccb9d01cbbb4a1651317df397"},
}
RELIEF = {"sr50": "relief/sr50/SR_50M.tif", "gray50": "relief/gray50/GRAY_50M_SR_OB.tif"}
RELIEF_BOUNDS = [-180.0, -90.0, 180.0, 90.0]


class GeodataError(Exception):
    pass


class Ambiguous(GeodataError):
    def __init__(self, name, candidates):
        self.candidates = candidates
        lines = [f"  {c['name']}, {c['country']} ({c['lon']:.3f}, {c['lat']:.3f}, pop {c['pop_max']})" for c in candidates[:10]]
        super().__init__(f"{name!r} is ambiguous; pass --country or coordinates:\n" + "\n".join(lines))


def geo_dir():
    return storage.home_dir() / "geodata"


def sha256_file(path, block=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            b = fh.read(block)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def asset_path(key):
    a = ASSETS[key]
    return geo_dir() / "raw" / a["file"]


def vector_path(kind, scale):
    """Path of a vector layer ('countries', 'lakes'...) at '110m', '50m' or (countries) '10m'."""
    key = f"{kind}_{scale}"
    if key not in ASSETS:
        raise GeodataError(f"no geodata layer {key!r}")
    p = asset_path(key)
    if not p.is_file():
        raise GeodataError(f"{p.name} is not in {geo_dir()}; run `python3 scripts/geodata.py fetch`")
    return p


def relief_path(kind):
    if kind not in RELIEF:
        raise GeodataError(f"relief must be one of {sorted(RELIEF)}")
    p = geo_dir() / RELIEF[kind]
    if not p.is_file():
        raise GeodataError(f"{RELIEF[kind]} is not in {geo_dir()}; run `python3 scripts/geodata.py fetch`")
    return p


def status(verify=False):
    rows = []
    for key, a in ASSETS.items():
        p = asset_path(key)
        row = {"key": key, "file": a["file"], "present": p.is_file(), "sha256": a["sha256"]}
        if "unzip_to" in a:
            row["extracted"] = (geo_dir() / a["unzip_to"] / a["extract"]).is_file()
        if p.is_file() and verify:
            row["verified"] = sha256_file(p) == a["sha256"]
        rows.append(row)
    return rows


def _download(url, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkstemp(prefix=dest.name + ".", suffix=".part", dir=dest.parent)[1])
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "film-editor-geodata"})
        with urllib.request.urlopen(req, timeout=120) as r, open(tmp, "wb") as out:
            while True:
                b = r.read(1 << 20)
                if not b:
                    break
                out.write(b)
        return tmp
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _unzip(zip_path, a):
    dest = geo_dir() / a["unzip_to"]
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            name = Path(info.filename)
            if info.is_dir() or name.is_absolute() or ".." in name.parts:
                continue                                  # zip-slip: only plain files, flattened into dest
            target = dest / name.name
            with z.open(info) as src, open(target, "wb") as out:
                while True:
                    b = src.read(1 << 20)
                    if not b:
                        break
                    out.write(b)
    if not (dest / a["extract"]).is_file():
        raise GeodataError(f"{a['file']} did not contain {a['extract']}")


def fetch(only=None, base_override=None, log=print):
    """Download what is missing (or fails its hash). base_override replaces the URL prefix (tests serve file:// fixtures)."""
    geo_dir().mkdir(parents=True, exist_ok=True)
    storage.gate(geo_dir(), "download", need_gb=0.2, quiet=True)
    done = []
    for key, a in ASSETS.items():
        if only and key not in only:
            continue
        p = asset_path(key)
        if p.is_file() and sha256_file(p) == a["sha256"]:
            log(f"ok       {a['file']}")
        else:
            url = a["url"]
            if base_override:
                url = base_override.rstrip("/") + "/" + a["file"]
            log(f"download {url}")
            tmp = _download(url, p)
            got = sha256_file(tmp)
            if got != a["sha256"]:
                tmp.unlink(missing_ok=True)
                raise GeodataError(f"{a['file']}: SHA-256 {got} does not match the pinned {a['sha256']}; refusing it")
            os.replace(tmp, p)
        if "unzip_to" in a and not (geo_dir() / a["unzip_to"] / a["extract"]).is_file():
            _unzip(p, a)
        done.append(key)
    sums = geo_dir() / "SHA256SUMS"
    sums.write_text("".join(f"{a['sha256']}  {a['file']}\n" for k, a in ASSETS.items() if asset_path(k).is_file()))
    return done


# ------------------------------------------------------------------ places and countries
def _fold(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode()
    return " ".join(s.lower().split())


@lru_cache(maxsize=4)
def _load(path_str):
    return json.loads(Path(path_str).read_text())


def places():
    p = asset_path("places_10m")
    if not p.is_file():
        raise GeodataError(f"{p.name} is not in {geo_dir()}; run `python3 scripts/geodata.py fetch`")
    return _load(str(p))["features"]


def _place_record(f):
    pr, c = f["properties"], f["geometry"]["coordinates"]
    return {"name": pr.get("name") or pr.get("nameascii"), "country": pr.get("adm0name"), "iso_a2": pr.get("iso_a2"),
            "adm1": pr.get("adm1name"), "lon": float(c[0]), "lat": float(c[1]), "pop_max": int(pr.get("pop_max") or 0),
            "rank_max": int(pr.get("rank_max") or 0), "ne_id": pr.get("ne_id"),
            "source": "Natural Earth 10m populated places (simple)"}


def place(name, country=None):
    """Coordinates of a populated place. One exact (name or ASCII name) match, or one that is at least 10x the next
    in population, resolves; anything else raises Ambiguous with the candidates. Never guesses."""
    want = _fold(name)
    cw = _fold(country) if country else None
    hits = []
    for f in places():
        pr = f["properties"]
        if want in (_fold(pr.get("name")), _fold(pr.get("nameascii"))):
            if cw and cw not in (_fold(pr.get("adm0name")), _fold(pr.get("iso_a2")), _fold(pr.get("adm0_a3")),
                                 _fold(pr.get("sov0name"))):
                continue
            hits.append(_place_record(f))
    if not hits:
        raise GeodataError(f"no populated place named {name!r}" + (f" in {country!r}" if country else "")
                           + "; give coordinates in the content instead")
    hits.sort(key=lambda r: (-r["pop_max"], -r["rank_max"]))
    if len(hits) == 1 or hits[0]["pop_max"] >= 10 * max(1, hits[1]["pop_max"]):
        return hits[0]
    raise Ambiguous(name, hits)


@lru_cache(maxsize=8)
def country_index(scale="110m"):
    """ADMIN name -> {bbox, centroid, area, aliases} for one scale. bbox/centroid use the largest ring (so a country with
    islands across the antimeridian still frames on its main body)."""
    out = {}
    for f in _load(str(vector_path("countries", scale)))["features"]:
        pr, g = f["properties"], f["geometry"]
        polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        best, best_area = None, -1.0
        allpts = []
        for poly in polys:
            ring = poly[0]
            a = abs(_ring_area(ring))
            allpts.append(ring)
            if a > best_area:
                best, best_area = ring, a
        if best is None:
            continue
        xs, ys = [p[0] for p in best], [p[1] for p in best]
        admin = pr.get("ADMIN") or pr.get("NAME") or pr.get("name") or ""
        out[admin] = {"admin": admin, "bbox": [min(xs), min(ys), max(xs), max(ys)], "centroid": _ring_centroid(best),
                      "area": best_area,
                      "aliases": {_fold(x) for x in (admin, pr.get("NAME"), pr.get("NAME_LONG"), pr.get("ABBREV"),
                                                     pr.get("ISO_A3"), pr.get("ADM0_A3"), pr.get("SOVEREIGNT"),
                                                     pr.get("NAME_EN")) if x}}
    return out


def _ring_area(ring):
    s = 0.0
    for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]):
        s += x0 * y1 - x1 * y0
    return s / 2.0


def _ring_centroid(ring):
    a = _ring_area(ring)
    if abs(a) < 1e-9:
        return [sum(p[0] for p in ring) / len(ring), sum(p[1] for p in ring) / len(ring)]
    cx = cy = 0.0
    for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]):
        f = x0 * y1 - x1 * y0
        cx += (x0 + x1) * f
        cy += (y0 + y1) * f
    return [cx / (6 * a), cy / (6 * a)]


ALIASES = {"usa": "united states of america", "us": "united states of america", "united states": "united states of america",
           "uk": "united kingdom", "great britain": "united kingdom", "russia": "russia", "czech republic": "czechia",
           "ivory coast": "ivory coast", "burma": "myanmar", "swaziland": "eswatini", "holland": "netherlands"}


def country(name, scale="110m"):
    """Resolve a country name (ADMIN, short or long name, ISO code, common alias) to its index record, or raise."""
    idx = country_index(scale)
    w = _fold(name)
    w = ALIASES.get(w, w)
    for rec in idx.values():
        if w in rec["aliases"]:
            return rec
    raise GeodataError(f"no country named {name!r} in Natural Earth ({scale}); use its English name, e.g. 'Peru'")


# ------------------------------------------------------------------ CLI
def main(argv=None):
    ap = argparse.ArgumentParser(description="Natural Earth geodata for the motion kit")
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--only", nargs="*", choices=sorted(ASSETS))
    f.add_argument("--verify", action="store_true")
    s = sub.add_parser("status")
    s.add_argument("--verify", action="store_true")
    p = sub.add_parser("place")
    p.add_argument("name")
    p.add_argument("--country")
    p.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "fetch":
            fetch(a.only, os.environ.get("FE_GEODATA_BASE") or None)
            print(ATTRIBUTION)
            return 0
        if a.cmd == "status":
            rows = status(a.verify)
            print(f"geodata: {geo_dir()}")
            for r in rows:
                flag = "ok     " if r["present"] and r.get("verified", True) else ("BAD    " if r["present"] else "missing")
                ex = "" if "extracted" not in r else ("" if r["extracted"] else "  (zip present, tif not extracted)")
                print(f"  {flag} {r['key']:15s} {r['file']}{ex}")
            return 0 if all(r["present"] and r.get("verified", True) for r in rows) else 1
        if a.cmd == "place":
            r = place(a.name, a.country)
            print(json.dumps(r) if a.json else f"{r['name']}, {r['country']}: lon {r['lon']:.4f}, lat {r['lat']:.4f} (pop {r['pop_max']})")
            return 0
    except Ambiguous as e:
        print(str(e), file=sys.stderr)
        return 3
    except (GeodataError, OSError, storage.StorageRefused) as e:
        print(f"geodata: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
