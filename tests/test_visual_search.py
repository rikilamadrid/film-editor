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
               "faces": None, "text": None}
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
        self.assertEqual(res["results"][0]["terms_matched"], 2)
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
