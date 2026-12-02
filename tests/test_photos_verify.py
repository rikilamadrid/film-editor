#!/usr/bin/env python3
"""Apple Photos verification (scripts/photos_verify.py) with a fake photos_kit. No Photos library, no PhotoKit
query, no network: the fake answers status / index / hash from a JSON library in a temporary folder.

    python3 tests/test_photos_verify.py
"""
import contextlib
import hashlib
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "tests"))
from fe_testkit import ModuleEnv  # noqa: E402
import cleanup as C  # noqa: E402
import photos_import as PI  # noqa: E402
import photos_verify as PV  # noqa: E402
import storage as S  # noqa: E402

WORK = Path(tempfile.mkdtemp(prefix="fe-photos-verify-")).resolve()
FAKE = WORK / "fake_photos_kit.py"
ENV = ModuleEnv.temp_home(prefix="fe-photos-verify-home-", FILM_EDITOR_STORAGE_POLICY=None,
                          SPLICE87_PHOTOKIT=str(FAKE), SPLICE87_PHOTOS_LIBRARY=str(WORK / "Library.photoslibrary"),
                          FAKE_PHOTOS_LIB=str(WORK / "library.json"), FAKE_PHOTOS_LOG=str(WORK / "calls.log"))

FAKE_SRC = r'''#!/usr/bin/env python3
"""Fake photos_kit: status / index / hash from $FAKE_PHOTOS_LIB; every call is logged to $FAKE_PHOTOS_LOG."""
import hashlib, json, os, sys
lib = json.load(open(os.environ["FAKE_PHOTOS_LIB"]))
with open(os.environ["FAKE_PHOTOS_LOG"], "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
a = sys.argv[1:]
access = lib["status"] in (3, 4)
if not a:
    sys.exit(64)
if a[0] == "status":
    print(json.dumps({"status": lib["status"], "access": access, "limited": lib["status"] == 4}))
    sys.exit(0)
if not access:
    print("no Photos access", file=sys.stderr)
    sys.exit(3)
if a[0] == "index":
    rows = [{k: v for k, v in r.items() if k != "data"} for r in lib["resources"]]
    print("progress assets=%d/%d resources=%d done" % (len(rows), len(rows), len(rows)), file=sys.stderr)
    json.dump(rows, open(a[a.index("--out") + 1], "w"))
    sys.exit(0)
if a[0] == "hash":
    rid, size = a[a.index("--id") + 1], int(a[a.index("--size") + 1])
    forced = lib.get("hash_exit", {}).get(rid)
    if forced:
        print("error: forced", file=sys.stderr)
        sys.exit(forced)
    for r in lib["resources"]:
        if r["id"] == rid and r.get("size") == size:
            data = r["data"].encode()
            print(hashlib.sha256(data).hexdigest(), len(data))
            sys.exit(0)
    print("no original resource of that size", file=sys.stderr)
    sys.exit(2)
sys.exit(64)
'''


def setUpModule():
    ENV.apply()
    FAKE.write_text(FAKE_SRC)
    FAKE.chmod(0o755)
    (WORK / "Library.photoslibrary").mkdir(exist_ok=True)


def tearDownModule():
    ENV.restore()
    shutil.rmtree(WORK, True)


def res(rid, name, data, size="auto", local=True, rtype=1):
    return {"id": rid, "name": name, "type": rtype, "size": len(data.encode()) if size == "auto" else size,
            "local": local, "date": 1.7e9, "media": 1, "dur": 0, "data": data}


def sha(data):
    return hashlib.sha256(data.encode()).hexdigest()


class Base(unittest.TestCase):
    def setUp(self):
        ENV.apply()
        self.home = Path(os.environ["FILM_EDITOR_HOME"])
        shutil.rmtree(self.home / "cache", True)
        shutil.rmtree(self.home / "photos-verify", True)
        Path(os.environ["FAKE_PHOTOS_LOG"]).write_text("")
        self.tmp = Path(tempfile.mkdtemp(prefix="fe-pv-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.prod = self.tmp / "Trip"
        src = self.prod / "01 - Footage"
        src.mkdir(parents=True)
        (self.prod / "CLAUDE.md").write_text("# Trip\n")
        self.files = {"IMG_0001.HEIC": "heic-bytes-one", "clip_a.mov": "movie-a-bytes", "renamed.mov": "movie-b-bytes!",
                      "lonely.jpg": "not in photos at all", "unknown.jpg": "size unknown in photos",
                      "differs.jpg": "local bytes 1234"}
        for n, d in self.files.items():
            (src / n).write_text(d)
        self.library([
            res("A/L0/001", "IMG_0001.heic", "heic-bytes-one"),
            res("B/L0/001", "clip_a.mov", "movie-a-bytes", local=False),
            res("C/L0/001", "IMG_9999.MOV", "movie-b-bytes!"),                  # same size as renamed.mov
            res("D/L0/001", "unknown.jpg", "size unknown in photos", size=None),
            res("E/L0/001", "differs.jpg", "photo bytes 5678"),                 # same name and size, other bytes
        ])

    def library(self, resources, status=3, hash_exit=None):
        self.lib = {"status": status, "resources": resources, "hash_exit": hash_exit or {}}
        Path(os.environ["FAKE_PHOTOS_LIB"]).write_text(json.dumps(self.lib))

    def calls(self, kind=None):
        rows = [json.loads(x) for x in Path(os.environ["FAKE_PHOTOS_LOG"]).read_text().splitlines() if x]
        return [r for r in rows if kind is None or (r and r[0] == kind)]

    def verify(self, **kw):
        kw.setdefault("project", self.prod)
        kw.setdefault("floor_gb", 0)
        return PV.verify(log=lambda s: None, **kw)

    def results(self):
        return {r["path"]: r for r in PV.read_jsonl(self.prod / PV.RESULTS_REL)}


class StatusAndIndex(Base):
    def test_status_never_prompts_and_reports_limited(self):
        self.library(self.lib["resources"], status=4)
        a = PV.authorization(str(FAKE))
        self.assertTrue(a["access"] and a["limited"])
        self.assertIn("incomplete", PV.auth_message(a))
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(PV.main(["status"]), PV.EXIT_DONE)
        self.assertTrue(json.loads(out.getvalue())["limited"])

    def test_no_access_stops_before_indexing(self):
        self.library(self.lib["resources"], status=2)
        r, code = self.verify()
        self.assertEqual(code, PV.EXIT_NO_ACCESS)
        self.assertEqual(r["stopped"], "no-access")
        self.assertEqual([c[0] for c in self.calls()], ["status"])
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(PV.main(["index"]), PV.EXIT_NO_ACCESS)

    def test_index_is_private_handles_nil_sizes_and_records_the_library(self):
        doc = PV.build_index(str(FAKE))
        self.assertEqual(doc["count"]["unknown_size"], 1)
        self.assertIsNone([r for r in doc["resources"] if r["id"] == "D/L0/001"][0]["size"])
        mode = stat.S_IMODE(os.stat(PV.index_path()).st_mode)
        self.assertEqual(mode, 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(PV.cache_dir()).st_mode), 0o700)
        self.assertIsNotNone(doc["library"]["mtime"])
        self.assertNotIn("data", json.dumps(doc["resources"][0]))

    def test_never_writes_inside_a_photos_library(self):
        lib = Path(os.environ["SPLICE87_PHOTOS_LIBRARY"])
        with self.assertRaisesRegex(SystemExit, "REFUSING"):
            PV.write_private_json(lib / "x.json", {})
        with self.assertRaisesRegex(SystemExit, "REFUSING"):
            PV.append_private(lib / "database" / "r.jsonl", {})
        self.assertEqual(list(lib.iterdir()), [])

    def test_compiled_tool_is_cached_under_cache_bin(self):
        with mock.patch.dict(os.environ, {"SPLICE87_PHOTOKIT": ""}), mock.patch.object(PV.sys, "platform", "darwin"), \
                mock.patch.object(PV.shutil, "which", return_value="/usr/bin/swiftc"), \
                mock.patch.object(PV, "RUN", side_effect=lambda cmd, **k: (Path(cmd[-1]).write_text("x"),
                                                                            subprocess.CompletedProcess(cmd, 0, "", ""))[1]):
            exe = Path(PV.photokit_bin())
        self.assertEqual(exe.parent, self.home / "cache" / "bin")
        self.assertTrue(exe.name.startswith("photos_kit-"))

    def test_cache_staleness_by_age_and_library_change(self):
        PV.build_index(str(FAKE))
        doc, why = PV.load_index()
        self.assertEqual(why, [])
        doc["created_epoch"] -= 48 * 3600
        PV.write_private_json(PV.index_path(), doc)
        _, why = PV.load_index(max_age_hours=24)
        self.assertTrue(any("old" in w for w in why))
        lib = Path(os.environ["SPLICE87_PHOTOS_LIBRARY"])
        os.utime(lib, (time.time() + 100, time.time() + 100))
        _, why = PV.load_index(max_age_hours=1e6)
        self.assertTrue(any("changed" in w for w in why))
        PV.get_index(str(FAKE), refresh=True)
        self.assertEqual(PV.load_index()[1], [])
        self.assertEqual(len(self.calls("index")), 2)


class Match(Base):
    def test_strong_weak_name_only_and_none(self):
        r = PV.match(project=self.prod, exe=str(FAKE))
        kinds = {Path(x["path"]).name: x["match"] for x in r["rows"]}
        self.assertEqual(kinds["IMG_0001.HEIC"], "strong")                  # name compared case-insensitively
        self.assertEqual(kinds["clip_a.mov"], "strong")
        self.assertEqual(kinds["renamed.mov"], "weak")
        self.assertEqual(kinds["unknown.jpg"], "name-only")
        self.assertEqual(kinds["lonely.jpg"], "none")
        self.assertEqual(self.calls("hash"), [])                             # matching never downloads
        self.assertTrue([x for x in r["rows"] if x["path"].endswith("clip_a.mov")][0]["in_icloud_only"])


class Verify(Base):
    def test_verify_resume_and_mismatch_semantics(self):
        r, code = self.verify()
        res = self.results()
        self.assertEqual(code, PV.EXIT_MISMATCH)
        self.assertEqual(res["01 - Footage/IMG_0001.HEIC"]["status"], "verified")
        self.assertEqual(res["01 - Footage/IMG_0001.HEIC"]["evidence"], PV.EVIDENCE)
        self.assertEqual(res["01 - Footage/clip_a.mov"]["status"], "verified")
        self.assertEqual(res["01 - Footage/differs.jpg"]["status"], "mismatch")
        self.assertNotIn("evidence", res["01 - Footage/differs.jpg"])
        self.assertNotIn("01 - Footage/renamed.mov", res)                   # weak: not without --include-weak
        self.assertEqual(r["summary"], {"verified": 2, "mismatch": 1, "unverified": 0, "error": 0, "skipped": 0})
        self.assertEqual(stat.S_IMODE(os.stat(self.prod / PV.RESULTS_REL).st_mode), 0o600)
        self.assertEqual(r["estimate"]["download_bytes"], len("movie-a-bytes"))
        hashed = len(self.calls("hash"))
        r2, _ = self.verify()                                               # resume: nothing hashed again
        self.assertEqual(len(self.calls("hash")), hashed)
        self.assertEqual(r2["summary"]["skipped"], 3)
        self.assertIsNone(PV.photos_evidence(self.prod, "01 - Footage/differs.jpg"))
        ev = PV.photos_evidence(self.prod, "01 - Footage/IMG_0001.HEIC", deep=True)
        self.assertEqual(ev["sha256"], sha("heic-bytes-one"))
        self.assertIn("not an independent backup", ev["note"])

    def test_changed_file_is_verified_again_and_loses_evidence(self):
        self.verify()
        p = self.prod / "01 - Footage" / "IMG_0001.HEIC"
        os.utime(p, (time.time() + 50, time.time() + 50))
        self.assertIsNone(PV.photos_evidence(self.prod, "01 - Footage/IMG_0001.HEIC"))
        n = len(self.calls("hash"))
        self.verify()
        self.assertEqual(len(self.calls("hash")), n + 1)
        self.assertIsNotNone(PV.photos_evidence(self.prod, "01 - Footage/IMG_0001.HEIC"))

    def test_weak_only_with_include_weak(self):
        r, _ = self.verify(include_weak=True, paths=[self.prod / "01 - Footage" / "renamed.mov"])
        self.assertEqual(self.results()["01 - Footage/renamed.mov"]["status"], "verified")
        self.assertEqual(self.results()["01 - Footage/renamed.mov"]["match"], "weak")

    def test_error_is_never_a_mismatch_and_is_retried(self):
        self.library(self.lib["resources"], hash_exit={"A/L0/001": 1})
        r, code = self.verify(paths=[self.prod / "01 - Footage" / "IMG_0001.HEIC"])
        self.assertEqual(r["summary"]["error"], 1)
        self.assertEqual(r["summary"]["mismatch"], 0)
        self.assertEqual(code, PV.EXIT_DONE)
        self.library(self.lib["resources"])
        r, _ = self.verify(paths=[self.prod / "01 - Footage" / "IMG_0001.HEIC"])
        self.assertEqual(r["summary"]["verified"], 1)

    def test_not_found_is_unverified(self):
        self.library(self.lib["resources"], hash_exit={"A/L0/001": 2})
        r, _ = self.verify(paths=[self.prod / "01 - Footage" / "IMG_0001.HEIC"])
        self.assertEqual(r["summary"]["unverified"], 1)

    def test_access_lost_during_hash_stops_the_run(self):
        self.library(self.lib["resources"], hash_exit={"A/L0/001": 3})
        r, code = self.verify()
        self.assertEqual(code, PV.EXIT_NO_ACCESS)
        self.assertEqual(len(self.calls("hash")), 1)
        self.assertEqual(r["stopped"], "no-access")

    def test_limited_access_is_reported(self):
        self.library(self.lib["resources"], status=4)
        r, _ = self.verify()
        self.assertTrue(r["authorization"]["limited"])
        self.assertIn("incomplete", r["limited_note"])

    def test_floor_stops_before_a_file(self):
        free = [100 * S.GB, 100 * S.GB, 100 * S.GB, 1 * S.GB]             # estimate, file 1, file 2, then low
        with mock.patch.object(PV, "free_bytes", side_effect=lambda *a: free.pop(0) if len(free) > 1 else free[0]):
            r, code = self.verify(floor_gb=60)
        self.assertEqual(code, PV.EXIT_FLOOR)
        self.assertEqual(r["stopped"], "floor")
        self.assertEqual(len(self.calls("hash")), 2)
        self.assertEqual(len(self.results()), 2)

    def test_dry_run_makes_no_hash_calls(self):
        r, code = self.verify(dry_run=True)
        self.assertEqual(code, PV.EXIT_DONE)
        self.assertEqual(self.calls("hash"), [])
        self.assertEqual(len(r["would_verify"]), 3)
        self.assertFalse((self.prod / PV.RESULTS_REL).exists())

    def test_manifest_hash_is_used_when_given(self):
        manifest = self.tmp / "m.json"
        manifest.write_text(json.dumps({"assets": [{"local_path": "01 - Footage/IMG_0001.HEIC",
                                                    "sha256": sha("heic-bytes-one")}]}))
        self.verify(paths=[self.prod / "01 - Footage" / "IMG_0001.HEIC"], expect_manifest=manifest)
        self.assertEqual(self.results()["01 - Footage/IMG_0001.HEIC"]["expected_from"], "manifest")

    def test_standalone_results_live_in_the_data_home(self):
        loose = self.tmp / "loose"
        loose.mkdir()
        (loose / "IMG_0001.heic").write_text("heic-bytes-one")
        r, _ = PV.verify(paths=[loose], floor_gb=0, log=lambda s: None)
        self.assertEqual(Path(r["results"]), self.home / "photos-verify" / "results.jsonl")
        self.assertEqual(r["summary"]["verified"], 1)


class Integrations(Base):
    def test_cleanup_inventory_shows_evidence_without_changing_classes(self):
        pol = {**S.load_policy(), "production_roots": [str(self.tmp)], "protected_productions": []}
        before = C.inventory(self.prod, pol=pol)
        self.assertEqual(before["photos_evidence"]["count"], 0)
        self.verify()
        after = C.inventory(self.prod, pol=pol)
        self.assertEqual(after["photos_evidence"]["count"], 2)
        self.assertEqual(set(after["photos_evidence"]["files"]),
                         {"01 - Footage/IMG_0001.HEIC", "01 - Footage/clip_a.mov"})
        media = {k: v for k, v in after["by_class"].items() if k != C.RECORD}
        self.assertEqual(media, {k: v for k, v in before["by_class"].items() if k != C.RECORD})
        self.assertIn("not an independent backup", C.photos_line(after["photos_evidence"]))

    def test_import_inspect_reports_assets_already_in_the_project(self):
        PV.build_index(str(FAKE))
        assets = [{"uuid": "A", "original_filename": "IMG_0001.heic", "original_filesize": 14},
                  {"uuid": "Z", "original_filename": "new.jpg", "original_filesize": 5}]
        r = PI.present_in_project(self.prod, assets)
        self.assertEqual(r["status"], "fresh")
        self.assertEqual(r["assets"], [{"uuid": "A", "paths": ["01 - Footage/IMG_0001.HEIC"]}])
        shutil.rmtree(PV.cache_dir())
        self.assertEqual(PI.present_in_project(self.prod, assets)["status"], "no-index")
        self.assertEqual(self.calls("hash"), [])

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("swiftc"), "needs macOS with swiftc")
    def test_photos_kit_swift_compiles(self):
        out = self.tmp / "photos_kit"
        r = subprocess.run(["swiftc", "-O", str(SKILL / "scripts" / "photos_kit.swift"), "-o", str(out)],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-800:])
        r = subprocess.run([str(out), "bogus"], capture_output=True, text=True)   # usage only: never queries Photos
        self.assertEqual(r.returncode, 64)


if __name__ == "__main__":
    unittest.main()
