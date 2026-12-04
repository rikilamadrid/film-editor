#!/usr/bin/env python3
"""Visual search tests (scripts/visual_search.py, scripts/visual_index.swift). Standard library only.

The fake-helper cases always run: a stand-in for the Swift helper labels each test photo from the words it contains and
gives it a feature print, so indexing, caching, resuming, privacy holds, query mapping, explain and similarity are
checked on any platform. Keyframe sampling needs ffmpeg; the real Apple Vision cases need macOS with swiftc and
use synthetic images only. Every file is generated in a temporary folder; FILM_EDITOR_HOME is a temporary folder.

    python3 tests/test_visual_search.py
"""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
TOOL = SCRIPTS / "visual_search.py"
HAVE_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
HAVE_VISION = sys.platform == "darwin" and bool(shutil.which("swiftc"))
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(SCRIPTS))
from fe_testkit import ModuleEnv  # noqa: E402
import visual_search as VS  # noqa: E402

ModuleEnv.temp_home(prefix="fe-visual-search-home-").install(globals())

VOCAB = ["boat", "rowboat", "watercraft", "water", "water_body", "lake", "structure", "building", "apartment",
         "blue_sky", "sky", "people", "adult", "dog", "canine", "outdoor"]
KEYWORDS = {"boat": [("boat", .62), ("watercraft", .62), ("water", .4)], "lake": [("water", .7), ("lake", .55)],
            "palace": [("structure", .58), ("apartment", .2)], "sky": [("blue_sky", .5), ("sky", .5)],
            "dog": [("dog", .8), ("canine", .8)], "red": [("outdoor", .1)], "green": [("outdoor", .1)]}
FAKE = r'''#!PYTHON
"""Stand-in for visual_index: labels from the words in a test photo, or a keyframe's shot colour.
FAKE_FAIL=word fails the batch holding that word."""
import base64, json, os, struct, sys, zlib
VOCAB = VOCAB_JSON
KEYWORDS = KEYWORDS_JSON
a = sys.argv[1:]
if a[0] == "labels":
    print(json.dumps(VOCAB)); sys.exit(0)
assert a[0] == "analyze"
keys = sorted(KEYWORDS)
with open(a[2], "w") as out:
    for line in open(a[1]):
        k, img, th = line.rstrip("\n").split("\t")
        name = os.path.basename(img).lower()
        if os.environ.get("FAKE_FAIL") and os.environ["FAKE_FAIL"] in name:
            print("fake failure", file=sys.stderr); sys.exit(3)
        if th:
            open(th, "wb").write(b"thumb")
        if os.path.getsize(img) == 0:
            out.write(json.dumps({"key": k, "error": "unreadable image"}) + "\n"); continue
        labs, vec = {}, [0.0] * len(keys)
        data = open(img, "rb").read()
        if data[:3] == b"\xff\xd8\xff":       # a keyframe of the test clip (named by its time in ms; 2 s shots)
            name += " red" if int(os.path.splitext(name)[0]) // 2000 % 2 == 0 else " green"
        else:                                                         # a test "photo": the words it contains
            name = data.decode(errors="ignore").lower()
        for i, w in enumerate(keys):
            if w in name:
                vec[i] = 1.0
                for lab, c in KEYWORDS[w]:
                    labs[lab] = max(labs.get(lab, 0), c)
        vec.append((zlib.crc32(name.encode()) % 100) / 1000)
        rec = {"key": k, "w": 64, "h": 64, "labels": sorted(([l, c] for l, c in labs.items()), key=lambda x: -x[1]),
               "fp": base64.b64encode(struct.pack(f"<{len(vec)}f", *vec)).decode(), "fp_n": len(vec),
               "faces": None, "text": ["Central Arcade"] if "--ocr" in a and "palace_sky" in name else None}
        out.write(json.dumps(rec) + "\n")
'''


def run(*args, env=None, cwd=None):
    e = dict(os.environ, **(env or {}))
    r = subprocess.run([sys.executable, str(TOOL), *map(str, args)], capture_output=True, text=True, env=e, cwd=cwd)
    return r.returncode, r.stdout, r.stderr


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fe-visual-search-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.fake = self.tmp / "fake_visual_index.py"
        self.fake.write_text(FAKE.replace("PYTHON", sys.executable).replace("VOCAB_JSON", json.dumps(VOCAB))
                             .replace("KEYWORDS_JSON", json.dumps(KEYWORDS)))
        self.fake.chmod(0o755)
        self.lib = self.tmp / "library"
        self.lib.mkdir()
        self.idx = self.tmp / "project" / ".film-editor" / "visual-index"

    def photos(self, *names):
        for n in names:
            (self.lib / n).write_bytes(f"photo {n}".encode())

    def vs(self, *args, env=None):
        rc, out, err = run(*args, "--index", self.idx, "--helper", self.fake, env=env)
        return rc, out, err

    def index(self, *extra, env=None):
        rc, out, err = self.vs("index", self.lib, *extra, env=env)
        last = out.strip().splitlines()[-1] if out.strip() else "{}"
        return rc, json.loads(last), err


class FakeHelper(Base):
    def test_contextual_label_can_be_narrowed_by_visible_signage_without_faces(self):
        self.photos("palace_sky.jpg", "palace_road.jpg")
        rc, _, err = self.index("--ocr")
        self.assertEqual(rc, 0, err)
        rc, output, err = self.vs("query", "building", "--visible-text", "central  arcade", "--json")
        self.assertEqual(rc, 0, err)
        result, = json.loads(output)["results"]
        self.assertEqual(result["clip"], "palace_sky.jpg")
        self.assertIsNone(result["faces"])

    def test_index_query_explain_similar(self):
        self.photos("boat_on_lake.jpg", "palace_sky.jpg", "dog.png", "lake_only.jpg", "notes.txt")
        rc, stats, err = self.index()
        self.assertEqual(rc, 0, err)
        self.assertEqual((stats["considered"], stats["indexed"], stats["frames"]), (4, 4, 4))
        self.assertFalse((self.lib / ".film-editor").exists(), "nothing is written beside the source media")

        rc, out, _ = self.vs("query", "boats on the water", "--json")
        res = json.loads(out)
        self.assertEqual(rc, 0)
        self.assertEqual(res["results"][0]["clip"], "boat_on_lake.jpg")
        self.assertEqual(res["results"][0]["concepts_matched"], 2)
        self.assertTrue(Path(res["results"][0]["thumb"]).is_file())
        self.assertIn("lake_only.jpg", [r["clip"] for r in res["results"]])
        self.assertNotIn("dog.png", [r["clip"] for r in res["results"]])

        rc, out, _ = self.vs("query", "building")       # 'building' reaches 'structure' through the synonym table
        self.assertIn("palace_sky.jpg", out)
        self.assertIn("structure", out)

        rc, out, _ = self.vs("query", "gondolier", "--json")
        res = json.loads(out)
        self.assertEqual(res["unmatched_words"], ["gondolier"])
        self.assertEqual(res["results"], [])

        rc, out, _ = self.vs("explain", "boats buildings", "--json")
        ex = json.loads(out)
        boats = next(t for t in ex["terms"] if t["word"] == "boats")["labels"]
        self.assertEqual(boats["boat"]["how"], "exact")                 # plural stem
        self.assertEqual(boats["rowboat"]["how"], "compound")
        self.assertEqual(boats["watercraft"]["how"], "synonym of boat")
        self.assertNotIn("dog", boats)
        bld = next(t for t in ex["terms"] if t["word"] == "buildings")["labels"]
        self.assertEqual(bld["building"]["how"], "exact")
        self.assertTrue(all(k in VOCAB for k in bld), "the synonym table never invents a label")

        con = sqlite3.connect(self.idx / "visual_index.sqlite")
        fid = con.execute("SELECT fr.id FROM frames fr JOIN files f ON f.id=fr.file_id WHERE f.clip='boat_on_lake.jpg'"
                          ).fetchone()[0]
        rc, out, _ = self.vs("explain", "dog", "--frame", fid, "--json")
        self.assertEqual(json.loads(out)["frame"]["matched"], [])
        self.assertEqual(json.loads(out)["frame"]["clip"], "boat_on_lake.jpg")
        rc, out, _ = self.vs("similar", fid, "--json")
        sim = json.loads(out)["results"]
        self.assertEqual(sim[0]["clip"], "lake_only.jpg", sim)          # shares 'lake' in its feature print
        self.assertNotIn(fid, [r["frame"] for r in sim])
        rc, out, _ = self.vs("similar", self.lib / "dog.png", "--json")  # an image file: printed on the fly
        self.assertEqual(json.loads(out)["results"][0]["clip"], "dog.png")
        rc, out, _ = self.vs("similar", "boat_on_lake.jpg@0", "--json")
        self.assertEqual(rc, 0)

    def test_cache_by_mtime_then_hash_and_resume(self):
        self.photos("boat.jpg", "dog.jpg", "sky.jpg")
        rc, stats, err = self.index(env={"FAKE_FAIL": "dog"})          # the helper dies on one batch
        self.assertEqual(rc, 1)
        self.assertEqual(stats["errors"], 3)                            # one batch of photos, all failed together
        rc, stats, err = self.index()
        self.assertEqual((rc, stats["indexed"], stats["unchanged"]), (0, 3, 0), err)
        rc, stats, _ = self.index()
        self.assertEqual((stats["indexed"], stats["unchanged"]), (0, 3))
        t = time.time() + 5
        os.utime(self.lib / "boat.jpg", (t, t))                         # touched, same content: hash says unchanged
        rc, stats, _ = self.index()
        self.assertEqual((stats["indexed"], stats["unchanged"]), (0, 3))
        (self.lib / "dog.jpg").write_bytes(b"photo of a lake now")      # edited: analysed again, old frames replaced
        rc, stats, _ = self.index()
        self.assertEqual((stats["indexed"], stats["unchanged"]), (1, 2))
        con = sqlite3.connect(self.idx / "visual_index.sqlite")
        self.assertEqual(con.execute("SELECT count(*) FROM frames").fetchone()[0], 3)
        self.assertEqual(con.execute("SELECT count(*) FROM labels l JOIN frames fr ON fr.id=l.frame_id JOIN files f "
                                     "ON f.id=fr.file_id WHERE f.clip='dog.jpg' AND l.label='dog'").fetchone()[0], 0)
        rc, stats, _ = self.index("--force", "--limit", "1")
        self.assertEqual(stats["indexed"], 1)

    def test_catalogue_privacy_holds_are_never_indexed(self):
        self.photos("boat.jpg", "dog.jpg")
        cat = self.tmp / "project" / ".film-editor" / "catalog" / "catalog.sqlite"
        cat.parent.mkdir(parents=True)
        con = sqlite3.connect(cat)
        con.execute("CREATE TABLE assets(id TEXT, local_path TEXT, source_path TEXT, privacy TEXT)")
        con.execute("INSERT INTO assets VALUES('fs:1', ?, NULL, 'ok')", (str(self.lib / "boat.jpg"),))
        con.execute("INSERT INTO assets VALUES('fs:2', NULL, ?, 'manual')", (str(self.lib / "dog.jpg"),))
        con.commit()
        con.close()
        rc, out, err = run("index", "--catalog", cat, "--helper", self.fake)
        self.assertEqual(rc, 0, err)
        stats = json.loads(out.strip().splitlines()[-1])
        self.assertEqual((stats["indexed"], stats["held_back"]), (1, 1))
        self.assertEqual(Path(stats["index"]), cat.parent.parent / "visual-index")
        rc, out, _ = run("query", "dog", "--catalog", cat, "--json")
        self.assertEqual(json.loads(out)["results"], [])
        rc, out, _ = run("query", "boat", "--catalog", cat, "--json")
        self.assertEqual(json.loads(out)["results"][0]["clip"], "fs:1")

    def test_refuses_private_locations_and_skips_its_own_index(self):
        self.photos("boat.jpg")
        rc, out, err = run("index", self.lib, "--index", ROOT / "tmp-index", "--helper", self.fake)
        self.assertNotEqual(rc, 0)
        self.assertIn("REFUSING", out + err)
        self.assertFalse((ROOT / "tmp-index").exists())
        rc, out, err = run("index", self.lib, "--index", self.tmp / "x.photoslibrary" / "idx", "--helper", self.fake)
        self.assertIn("REFUSING", out + err)
        inside = self.lib / "idx"                       # an index inside the indexed folder is never indexed itself
        rc, out, err = run("index", self.lib, "--index", inside, "--helper", self.fake)
        rc, out, err = run("index", self.lib, "--index", inside, "--helper", self.fake)
        self.assertEqual(json.loads(out.strip().splitlines()[-1])["considered"], 1)
        rc, out, err = run("query", "boat", "--index", self.tmp / "none")
        self.assertNotEqual(rc, 0)
        self.assertIn("no visual index", out + err)
        self.assertNotIn("Traceback", out + err)

    def test_query_mapping_units(self):
        terms = dict(VS.expand("Blue sky over the boats", VOCAB))
        self.assertIn("blue sky", terms)                                # adjacent words form blue_sky
        self.assertEqual(terms["blue sky"], {"blue_sky": (VS.W_EXACT, "exact")})
        self.assertIn("boat", terms["boats"])
        self.assertEqual(VS.stem("ferries"), "ferry")
        self.assertEqual(VS.stem("boxes"), "box")
        self.assertEqual(VS.stem("glass"), "glass")
        self.assertEqual(dict(VS.expand("carnations", ["car", "carnation"]))["carnations"],
                         {"carnation": (VS.W_EXACT, "exact")}, "words match whole label words, not substrings")

    def test_never_opens_a_url(self):
        src = (SCRIPTS / "visual_search.py").read_text() + (SCRIPTS / "visual_index.swift").read_text()
        for bad in ("urllib", "http.client", "socket", "requests", "URLSession", "osascript", "webbrowser"):
            self.assertNotIn(bad, src)


class Library(Base):
    """The persistent library index in the data home: several productions, moves, disappearances, duplicates."""

    def setUp(self):
        super().setUp()
        self.home = self.tmp / "home"
        self.env = {"FILM_EDITOR_HOME": str(self.home)}

    def lv(self, *args, env=None):
        return run(*args, "--library", "--helper", self.fake, env=dict(self.env, **(env or {})))

    def lindex(self, *paths, extra=(), env=None):
        rc, out, err = self.lv("index", *paths, *extra, env=env)
        self.assertNotIn("Traceback", err)
        return rc, json.loads(out.strip().splitlines()[-1]), err

    def write(self, folder, name, words):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(f"photo {words}".encode())
        return folder / name

    def db(self):
        return sqlite3.connect(self.home / "visual-library" / "visual_index.sqlite")

    def test_productions_incremental_moved_missing_restored(self):
        venice = self.tmp / "Venice Film"
        venice.mkdir()
        (venice / "CLAUDE.md").write_text("# film\n")
        self.write(venice / "footage" / "day1", "gondola.jpg", "boat lake")
        self.write(venice / "footage", "palazzo.jpg", "palace sky")
        loose = self.tmp / "Loose photos"
        self.write(loose, "dog.jpg", "dog")
        rc, s, err = self.lindex(venice)
        self.assertEqual((rc, s["indexed"]), (0, 2), err)
        rc, s, _ = self.lindex(loose)
        self.assertEqual(s["indexed"], 1)
        self.assertTrue((self.home / "visual-library" / "visual_index.sqlite").is_file())
        self.assertFalse(any(venice.rglob("*.sqlite")), "the library index lives in the data home only")

        rc, out, _ = self.lv("query", "boat", "--json")
        top = json.loads(out)["results"][0]
        self.assertEqual((top["source"], top["clip"]), ("Venice Film", "gondola.jpg"))
        self.assertTrue(Path(top["thumb"]).is_file())
        rc, out, _ = self.lv("query", "dog", "--json")
        self.assertEqual(json.loads(out)["results"][0]["source"], "Loose photos")
        rc, out, _ = self.lv("query", "dog", "--source", "Venice Film", "--json")
        self.assertEqual(json.loads(out)["results"], [])

        frames_before = self.db().execute("SELECT id, file_id FROM frames ORDER BY id").fetchall()
        rc, s, _ = self.lindex(venice)                                   # nothing changed
        self.assertEqual((s["indexed"], s["unchanged"], s["moved"], s["missing"]), (0, 2, 0, 0))

        (venice / "selects").mkdir()                                     # moved: same content, new path
        os.replace(venice / "footage" / "day1" / "gondola.jpg", venice / "selects" / "gondola-best.jpg")
        rc, s, _ = self.lindex(venice)
        self.assertEqual((s["indexed"], s["moved"], s["missing"]), (0, 1, 0))
        self.assertEqual(self.db().execute("SELECT id, file_id FROM frames ORDER BY id").fetchall(), frames_before,
                         "a move keeps its frames, without re-analysis")
        row = self.db().execute("SELECT path, moved_from, state FROM files WHERE clip='gondola-best.jpg'").fetchone()
        self.assertEqual((Path(row[0]).name, Path(row[1]).name, row[2]), ("gondola-best.jpg", "gondola.jpg", "done"))

        gone = venice / "footage" / "palazzo.jpg"                       # disappeared: marked, never deleted
        keep = gone.read_bytes()
        gone.unlink()
        rc, s, _ = self.lindex(venice)
        self.assertEqual(s["missing"], 1)
        row = self.db().execute("SELECT state, missing_since FROM files WHERE clip='palazzo.jpg'").fetchone()
        self.assertEqual(row[0], "missing")
        self.assertTrue(row[1])
        self.assertEqual(self.db().execute("SELECT count(*) FROM frames f JOIN files x ON x.id=f.file_id "
                                           "WHERE x.clip='palazzo.jpg'").fetchone()[0], 1)
        rc, out, _ = self.lv("query", "building", "--json")
        self.assertEqual(json.loads(out)["results"], [], "a missing file leaves the results")
        rc, out, _ = self.lv("status")
        self.assertIn("palazzo.jpg", out)
        rc, s, _ = self.lindex(loose)                                    # another root: no effect on Venice rows
        self.assertEqual(s["missing"], 0)
        gone.write_bytes(keep)                                           # back again: restored
        rc, s, _ = self.lindex(venice)
        self.assertEqual((s["restored"], s["indexed"]), (1, 0))
        rc, out, _ = self.lv("query", "building", "--json")
        self.assertEqual(json.loads(out)["results"][0]["clip"], "palazzo.jpg")

        lib = self.home / "visual-library"                               # owner-only files and folders
        for p in [lib, *lib.rglob("*")]:
            mode = p.stat().st_mode & 0o777
            self.assertEqual(mode, 0o700 if p.is_dir() else 0o600, f"{p}: {oct(mode)}")

    def test_resume_after_interruption_and_partial_runs_mark_nothing_missing(self):
        folder = self.tmp / "Folder"
        for i in range(4):
            self.write(folder, f"p{i}.jpg", f"boat {i}")
        rc, s, _ = self.lindex(folder, extra=("--limit", "1"))
        self.assertEqual(s["indexed"], 1)
        (folder / "p0.jpg").unlink()
        rc, s, _ = self.lindex(folder, extra=("--limit", "1"))          # partial: a vanished file is not judged yet
        self.assertEqual((s["indexed"], s["missing"]), (1, 0))
        rc, s, _ = self.lindex(folder)
        self.assertEqual((s["indexed"], s["unchanged"], s["missing"]), (2, 1, 1))
        rc, s, _ = self.lindex(folder)
        self.assertEqual((s["indexed"], s["unchanged"], s["missing"]), (0, 3, 0))

    def test_catalogue_hold_after_indexing_removes_frames(self):
        prod = self.tmp / "Film"
        p = self.write(prod / "media", "dog.jpg", "dog")
        cat = prod / ".film-editor" / "catalog" / "catalog.sqlite"
        cat.parent.mkdir(parents=True)
        con = sqlite3.connect(cat)
        con.execute("CREATE TABLE assets(id TEXT, local_path TEXT, source_path TEXT, privacy TEXT)")
        con.execute("INSERT INTO assets VALUES('fs:1', NULL, ?, 'ok')", (str(p),))
        con.commit()
        rc, s, _ = self.lindex(extra=("--catalog", cat))
        self.assertEqual(s["indexed"], 1)
        rc, out, _ = self.lv("query", "dog", "--json")
        self.assertEqual(json.loads(out)["results"][0]["source"], "Film")
        con.execute("UPDATE assets SET privacy='manual'")
        con.commit()
        rc, s, _ = self.lindex(extra=("--catalog", cat))
        self.assertEqual((s["held_removed"], s["held_back"], s["indexed"]), (1, 1, 0))
        rc, out, _ = self.lv("query", "dog", "--json")
        self.assertEqual(json.loads(out)["results"], [])
        self.assertEqual(self.db().execute("SELECT count(*) FROM frames").fetchone()[0], 0)
        self.assertEqual(list((self.home / "visual-library" / "thumbs").rglob("*.jpg")), [])

    def test_vault_is_read_never_written(self):
        vault = self.tmp / "Vault"
        vault.mkdir()
        (vault / ".film-editor-vault.json").write_text("{}")
        self.write(vault / "Productions" / "Old Film", "boat.jpg", "boat")
        rc, out, err = run("index", vault, "--index", vault / "idx", "--helper", self.fake, env=self.env)
        self.assertIn("REFUSING", out + err)
        self.assertFalse((vault / "idx").exists())
        self.home.mkdir()
        (self.home / "vault.json").write_text(json.dumps({"root": str(self.tmp / "Registered")}))
        rc, out, err = run("index", vault, "--index", self.tmp / "Registered" / "i", "--helper", self.fake,
                           env=self.env)
        self.assertIn("REFUSING", out + err)
        rc, s, _ = self.lindex(vault)                                    # reading vault media is fine
        self.assertEqual(s["indexed"], 1)
        self.assertEqual(sorted(p.name for p in vault.rglob("*")),
                         sorted([".film-editor-vault.json", "Productions", "Old Film", "boat.jpg"]))

    def test_dupes_exact_and_near_groups_never_delete(self):
        a = self.tmp / "A"
        b = self.tmp / "B Film"
        self.write(a, "lake1.jpg", "boat lake one")
        shutil.copy2(a / "lake1.jpg", self.tmp / "lake1-copy.jpg")
        b.mkdir()
        os.replace(self.tmp / "lake1-copy.jpg", b / "lake1-copy.jpg")
        self.write(b, "lake1-export.jpg", "boat lake two")                # same subject: near (fake prints agree)
        self.write(b, "dog.jpg", "dog")
        self.lindex(a)
        self.lindex(b)
        rc, out, _ = self.lv("dupes", "--json")
        d = json.loads(out)
        self.assertEqual(len(d["exact"]), 1)
        self.assertEqual(sorted(f["clip"] for f in d["exact"][0]["files"]), ["lake1-copy.jpg", "lake1.jpg"])
        self.assertEqual({f["source"] for f in d["exact"][0]["files"]}, {"A", "B Film"})
        self.assertEqual(len(d["near"]), 1)
        self.assertEqual(sorted(f["clip"] for f in d["near"][0]["files"]),
                         ["lake1-copy.jpg", "lake1-export.jpg", "lake1.jpg"])
        self.assertLess(d["near"][0]["max_pair_distance"], VS.NEAR_DUP_DISTANCE)
        rc, out, _ = self.lv("dupes", "--threshold", "0.0001", "--json")
        self.assertEqual(json.loads(out)["near"], [])
        for f in ("lake1.jpg",):
            self.assertTrue((a / f).is_file())
        self.assertEqual(len(list(b.iterdir())), 3, "dupes never deletes anything")

    def test_multi_word_queries_rank_by_weighted_concept_coverage(self):
        f = self.tmp / "Mixed"
        self.write(f, "both.jpg", "boat lake")
        self.write(f, "boat.jpg", "boat")
        for i in range(4):
            self.write(f, f"lake{i}.jpg", f"lake {i}")
        self.write(f, "dog.jpg", "dog")
        self.lindex(f)
        rc, out, _ = self.lv("query", "a boat on the lake with a gondolier", "--json")
        q = json.loads(out)
        self.assertEqual(q["concepts"], ["boat", "lake"])
        self.assertEqual(q["unmatched_words"], ["gondolier"])
        self.assertIn("contact-sheet", q["fallback"])
        self.assertTrue(q["all_concepts_matched"])
        self.assertEqual(q["results"][0]["clip"], "both.jpg")            # AND first
        self.assertEqual(q["results"][0]["match"], "all")
        self.assertTrue(all(r["match"] == "partial" for r in q["results"][1:]))   # then OR fallback
        rc, out, _ = self.lv("query", "dog lake", "--json")              # no frame has both
        q = json.loads(out)
        self.assertFalse(q["all_concepts_matched"])
        self.assertEqual(q["results"][0]["clip"], "dog.jpg", "the rarer concept weighs more")
        self.assertGreater(q["results"][0]["coverage"], q["results"][1]["coverage"])
        rc, out, _ = self.lv("query", "dog lake")
        self.assertIn("partial matches (OR)", out)
        rc, out, _ = self.lv("explain", "boat gondolier")
        self.assertIn("'gondolier' -> no Vision label: not searched; look for it by contact-sheet review", out)
        rc, out, _ = self.lv("explain", "boat gondolier", "--json")
        terms = {t["word"]: t for t in json.loads(out)["terms"]}
        self.assertEqual((terms["boat"]["searched"], terms["gondolier"]["searched"]), (True, False))
        rc, out, _ = self.lv("query", "gondolier singing")
        self.assertIn("no word had a Vision label", out)


@unittest.skipUnless(HAVE_FFMPEG, "ffmpeg and ffprobe needed")
class Keyframes(Base):
    def test_scene_changes_bounded_and_deduplicated(self):
        clip = self.lib / "cuts.mp4"
        parts = ["color=c=red:s=320x180:d=2", "color=c=green:s=320x180:d=2", "color=c=red:s=320x180:d=2",
                 "color=c=green:s=320x180:d=2"]
        args = ["ffmpeg", "-v", "error", "-y"]
        for p in parts:
            args += ["-f", "lavfi", "-i", p + ":r=25"]
        args += ["-filter_complex", "".join(f"[{i}]" for i in range(4)) + "concat=n=4:v=1[v]", "-map", "[v]",
                 "-pix_fmt", "yuv420p", str(clip)]
        subprocess.run(args, check=True)
        rc, stats, err = self.index()
        self.assertEqual(rc, 0, err)
        con = sqlite3.connect(self.idx / "visual_index.sqlite")
        ts = [t for (t,) in con.execute("SELECT t FROM frames ORDER BY t")]
        self.assertEqual(ts, [0.0, 2.0, 4.0, 6.0], "one keyframe per shot, cut by cut")
        self.assertEqual(len(list((self.idx / "thumbs").rglob("*.jpg"))), 4)
        rc, out, _ = self.vs("query", "outdoors", "--frames", "--json")
        self.assertEqual(len(json.loads(out)["results"]), 4)
        rc, stats, err = self.index("--force", "--max-frames", "2")
        con = sqlite3.connect(self.idx / "visual_index.sqlite")
        self.assertLessEqual(con.execute("SELECT count(*) FROM frames").fetchone()[0], 2)
        self.assertEqual(len(list((self.idx / "thumbs").rglob("*.jpg"))),
                         con.execute("SELECT count(*) FROM frames").fetchone()[0], "dropped keyframes leave no file")


@unittest.skipUnless(HAVE_VISION and HAVE_FFMPEG, "macOS with swiftc (Apple Vision) and ffmpeg needed")
class RealVision(unittest.TestCase):
    def test_helper_vocabulary_and_analysis(self):
        import swift_tools
        exe = swift_tools.compiled("visual_index")
        vocab = json.loads(subprocess.run([exe, "labels"], capture_output=True, text=True, check=True).stdout)
        self.assertGreater(len(vocab), 500)
        for lab in ("boat", "water", "structure", "building", "people", "sunset_sunrise"):
            self.assertIn(lab, vocab)
        for word, syns in VS.SYNONYMS.items():
            self.assertTrue(set(syns) & set(vocab), f"synonym entry {word!r} reaches no real label")
        with tempfile.TemporaryDirectory(prefix="fe-visual-real-") as t:
            img = Path(t) / "sky.jpg"
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                            "gradients=s=640x360:c0=0x3070d0:c1=0xbfe0ff:x0=0:y0=0:x1=0:y1=360", "-frames:v", "1",
                            str(img)], check=True)
            lst = Path(t) / "list.tsv"
            lst.write_text(f"k\t{img}\t{Path(t) / 'th.jpg'}\n")
            subprocess.run([exe, "analyze", str(lst), str(Path(t) / "o.jsonl"), "--faces"], check=True,
                           capture_output=True)
            rec = json.loads((Path(t) / "o.jsonl").read_text().splitlines()[0])
            self.assertGreater(rec["fp_n"], 100)
            self.assertTrue(rec["labels"] and all(0 <= c <= 1 for _, c in rec["labels"]))
            self.assertEqual(rec["faces"], 0)
            self.assertTrue((Path(t) / "th.jpg").is_file())


if __name__ == "__main__":
    unittest.main()
