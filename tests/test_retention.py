#!/usr/bin/env python3
"""Automatic superseded-version retention on a synthetic production: classification, protection, reversible hold,
purge only against a verified independent copy. No Adobe application.

    python3 tests/test_retention.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(HERE))
import retention as R  # noqa: E402
from fe_testkit import ModuleEnv  # noqa: E402

ENV = ModuleEnv.temp_home()
ENV.install(globals())
OLD = time.time() - 3 * 3600


def master(path):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=64x64:d=1", str(path)], check=True)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fe-ret-")).resolve()
        self.root = self.tmp / "Film"
        (self.root / "exports").mkdir(parents=True)
        (self.root / ".film-editor").mkdir()
        self.doc = {"schema": 1, "kind": "film-editor/versions", "films": {"*": {"versions": {}}}}
        for n in range(1, 6):
            f = self.root / "exports" / f"Film v{n:02d}.mp4"
            if n in (1, 2, 3, 4):
                master(f)
            else:
                f.write_bytes(b"x" * 100)
            os.utime(f, (OLD, OLD))
            self.doc["films"]["*"]["versions"][f"v{n:02d}"] = {"artifacts": [f"exports/{f.name}"]}
        self.save()
        for n in (3, 4):
            R.validate(self.root, "*", f"v{n:02d}", self.root / "exports" / f"Film v{n:02d}.mp4", "tester")

    def reload(self):
        self.doc = json.loads((self.root / ".film-editor" / "versions.json").read_text())

    def save(self):
        (self.root / ".film-editor" / "versions.json").write_text(json.dumps(self.doc))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def roles(self):
        rows = R.classify(self.root, R.load(self.root))["*"]
        return {r["version"]: r["role"] for r in rows}


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg")
class Retention(Base):
    def test_latest_validated_plus_one_rollback_and_the_rest_superseded(self):
        self.assertEqual(self.roles(), {5: "in-flight", 4: "current", 3: "rollback", 2: "superseded", 1: "superseded"})

    def test_nothing_validated_means_nothing_superseded(self):
        self.reload()
        for v in self.doc["films"]["*"]["versions"].values():
            v.pop("validated", None)
        (self.root / ".film-editor" / "versions.json").write_text(json.dumps(self.doc))
        self.assertEqual(set(self.roles().values()), {"in-flight"})
        self.assertEqual(R.build_plan(self.root)["hold"], [])

    def test_the_plan_holds_only_superseded_files_and_changes_nothing(self):
        plan = R.build_plan(self.root)
        self.assertEqual(sorted(h["path"] for h in plan["hold"]), ["exports/Film v01.mp4", "exports/Film v02.mp4"])
        self.assertTrue((self.root / "exports" / "Film v01.mp4").exists())

    def test_a_file_shared_with_a_kept_version_recent_files_and_symlinks_are_protected(self):
        self.reload()
        v = self.doc["films"]["*"]["versions"]
        v["v04"]["artifacts"].append("exports/Film v01.mp4")                # shared with the current version
        self.save()
        os.utime(self.root / "exports" / "Film v02.mp4", None)               # touched just now
        plan = R.build_plan(self.root)
        self.assertEqual(plan["hold"], [])
        self.assertIn("kept version", plan["protected"]["exports/Film v01.mp4"])
        self.assertIn("15 minutes", plan["protected"]["exports/Film v02.mp4"])

    def test_hold_is_reversible_and_rechecked_at_apply_time(self):
        plan = R.build_plan(self.root)
        with self.assertRaises(R.Refused):
            R.apply_hold(plan, yes=False)
        (self.root / "exports" / "Film v01.mp4").write_bytes(b"changed after the plan")
        with self.assertRaisesRegex(R.Refused, "changed since the plan"):
            R.apply_hold(plan, yes=True)
        self.assertTrue((self.root / "exports" / "Film v02.mp4").exists(), "a refused apply moves nothing")
        plan = R.build_plan(self.root)
        os.utime(self.root / "exports" / "Film v01.mp4", (OLD, OLD))
        plan = R.build_plan(self.root)
        got = R.apply_hold(plan, yes=True)
        self.assertEqual(got["held"], 2)
        self.assertFalse((self.root / "exports" / "Film v02.mp4").exists())
        self.assertTrue((self.root / "exports" / "Film v04.mp4").exists())
        self.assertEqual(R.gate(self.root)["ok"], True)
        import storage_plan
        self.assertEqual(storage_plan.restore(self.root / R.HOLDING)["restored"], 2)
        self.assertTrue((self.root / "exports" / "Film v02.mp4").exists())

    def test_purge_deletes_only_what_an_independent_copy_holds_identically(self):
        R.apply_hold(R.build_plan(self.root), yes=True)
        archive = self.tmp / "archive"
        (archive / "exports").mkdir(parents=True)
        (archive / "exports" / "Film v01.mp4").write_bytes(b"not the same file")
        held = {Path(e["original"]).name: e for e in json.loads((self.root / R.HOLDING / "manifest.json").read_text())}
        shutil.copy(self.root / R.HOLDING / held["Film v02.mp4"]["held"], archive / "exports" / "Film v02.mp4")   # identical
        got = R.purge(self.root, archive, yes=True, same_volume=lambda a, b: False)
        self.assertEqual((got["deleted"], got["kept"]), (1, 1))
        left = json.loads((self.root / R.HOLDING / "manifest.json").read_text())
        self.assertEqual([Path(e["original"]).name for e in left], ["Film v01.mp4"])

    def test_purge_refuses_an_archive_on_the_same_volume(self):
        R.apply_hold(R.build_plan(self.root), yes=True)
        same = self.tmp / "copy"
        same.mkdir()
        with self.assertRaisesRegex(R.Refused, "same volume"):
            R.purge(self.root, same, yes=True)

    def test_a_file_another_production_depends_on_is_never_held(self):
        shared = os.path.realpath(self.root / "exports" / "Film v02.mp4")
        plan = R.build_plan(self.root, others={shared: "Other Film"})
        self.assertIn("referenced by another production (Other Film)", plan["protected"]["exports/Film v02.mp4"])
        self.assertNotIn("exports/Film v02.mp4", [h["path"] for h in plan["hold"]])

    def test_other_productions_are_found_under_the_active_roots_and_their_projects_are_read(self):
        active = self.tmp / "active"
        other = active / "Other Film"
        (other / ".film-editor").mkdir(parents=True)
        victim = os.path.realpath(self.root / "exports" / "Film v02.mp4")
        (other / "Other.prproj").write_text(f"<Project><FilePath>{victim}</FilePath></Project>")
        got = R.other_production_refs(self.root, active_roots=[str(active)])
        self.assertEqual(got.get(victim), "Other Film")
        (other / "Broken.prproj").write_bytes(b"\x1f\x8b not gzip at all")
        self.assertIsInstance(R.other_production_refs(self.root, active_roots=[str(active)]), dict)

    def test_purge_needs_a_validated_current_version_and_a_named_or_configured_archive(self):
        R.apply_hold(R.build_plan(self.root), yes=True)
        with self.assertRaisesRegex(R.Refused, "no archive root"):
            R.purge(self.root, None, yes=True)
        self.reload()
        for v in self.doc["films"]["*"]["versions"].values():
            v.pop("validated", None)
        self.save()
        archive = self.tmp / "archive"
        archive.mkdir()
        with self.assertRaisesRegex(R.Refused, "no validated current version"):
            R.purge(self.root, archive, yes=True, same_volume=lambda a, b: False)

    def test_the_default_archive_comes_from_the_configured_archive_role_root(self):
        cfg = self.tmp / "roots.json"
        cfg.write_text(json.dumps({"roots": [{"path": str(self.tmp / "arch"), "kind": "internal", "role": "archive"}]}))
        old = os.environ.get("SPLICE87_STORAGE_ROOTS")
        try:
            os.environ["SPLICE87_STORAGE_ROOTS"] = str(cfg)
            got = R.configured_archive(self.root)
        finally:
            if old is None:
                os.environ.pop("SPLICE87_STORAGE_ROOTS", None)
            else:
                os.environ["SPLICE87_STORAGE_ROOTS"] = old
        self.assertEqual(got, self.tmp / "arch" / "Film")

    def test_an_approved_version_and_a_production_without_records(self):
        self.reload()
        self.doc["films"]["*"]["versions"]["v02"]["approved"] = True
        self.save()
        self.assertEqual(self.roles()[2], "approved")
        os.remove(self.root / ".film-editor" / "versions.json")
        with self.assertRaises(R.Refused):
            R.load(self.root)

    def test_validate_needs_a_real_master_and_records_its_hash(self):
        with self.assertRaises(R.Refused):
            R.validate(self.root, "*", "v05", self.root / "exports" / "Film v05.mp4", "x")      # not media
        rec = json.loads((self.root / ".film-editor" / "versions.json").read_text())["films"]["*"]["versions"]["v04"]
        self.assertEqual(len(rec["validated"]["sha256"]), 64)

    def test_files_inside_a_git_working_tree_are_never_held(self):
        (self.root / "exports" / ".git").mkdir()
        plan = R.build_plan(self.root)
        self.assertEqual(plan["hold"], [])
        self.assertIn("git working tree", plan["protected"]["exports/Film v01.mp4"])

    def test_auto_hold_on_validation_is_reversible_and_survives_a_refusal(self):
        self.reload()
        self.doc["retention"] = {"auto": "hold"}
        self.save()
        master(self.root / "exports" / "Film v05.mp4")
        os.utime(self.root / "exports" / "Film v05.mp4", (OLD, OLD))
        rec = R.validate(self.root, "*", "v05", self.root / "exports" / "Film v05.mp4", "tester")
        self.assertEqual(rec["auto"]["held"], 3, "v05 current, v04 rollback: v01, v02 and v03 are superseded")
        self.assertEqual(self.roles()[5], "current")
        orig = R.guard
        R.guard = lambda root: ["the drive is not mounted"]
        self.addCleanup(setattr, R, "guard", orig)
        master(self.root / "exports" / "Film v06.mp4")
        os.utime(self.root / "exports" / "Film v06.mp4", (OLD, OLD))
        self.reload()
        self.doc["films"]["*"]["versions"]["v06"] = {"artifacts": ["exports/Film v06.mp4"]}
        self.save()
        rec = R.validate(self.root, "*", "v06", self.root / "exports" / "Film v06.mp4", "tester")
        self.assertEqual(rec["auto"]["held"], 0)
        self.assertIn("not mounted", rec["auto"]["refused"])
        self.assertTrue((self.root / "exports" / "Film v04.mp4").exists(), "a refused hold moves nothing")

    def test_cli_gate_exit_codes(self):
        run = lambda *a: subprocess.run([sys.executable, str(HERE.parent / "scripts/retention.py"), *a], capture_output=True, text=True)  # noqa: E731
        self.assertEqual(run("gate", "--project", str(self.root)).returncode, 2)
        R.apply_hold(R.build_plan(self.root), yes=True)
        self.assertEqual(run("gate", "--project", str(self.root)).returncode, 0)


if __name__ == "__main__":
    unittest.main()
