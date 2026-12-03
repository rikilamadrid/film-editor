#!/usr/bin/env python3
"""Tests for scripts/production_migrate.py: plan, verified copy (resumable), rewrite in the copy, verify.

    python3 tests/test_production_migrate.py

Synthetic productions (a gzip XML .prproj, build plans, journals, graphics index, scripts, symlinks) under a
temporary folder. No Premiere: the report's Premiere test stays a requirement for the root operator.
"""
import contextlib
import gzip
import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fe_testkit import ModuleEnv  # noqa: E402

SKILL = Path(__file__).resolve().parents[1]
SCRIPTS = SKILL / "scripts"
ENV = ModuleEnv.temp_home(prefix="fe-migrate-home-", FILM_EDITOR_STORAGE_POLICY=None, SPLICE87_STORAGE_ROOTS=None)
ENV.install(globals())


def load(name):
    sys.path.insert(0, str(SCRIPTS))
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def tree_digest(root):
    """Every path, link target, size and content hash under root: proof the source was not touched."""
    out = []
    for d, ds, fs in os.walk(root, followlinks=False):
        for x in sorted(ds + fs):
            p = Path(d) / x
            if p.is_symlink():
                out.append((str(p), "link", os.readlink(p)))
            elif p.is_file():
                out.append((str(p), p.stat().st_size, p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest()))
    return sorted(out)


class Migration(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fe-migrate-")).resolve()
        self.home = Path(os.environ["FILM_EDITOR_HOME"])
        for f in ("storage-roots.json", "storage-policy.json", "premiere-lease.json"):
            (self.home / f).unlink(missing_ok=True)
        self.M = load("production_migrate")
        self.old_root = self.tmp / "Old Root"
        self.new_root = self.tmp / "New Root"
        self.shared = self.tmp / "Shared Music"
        for d in (self.old_root, self.new_root, self.shared):
            d.mkdir()
        (self.shared / "song.wav").write_bytes(b"RIFF music")
        self.src = self.make_production(self.old_root / "My Film")
        self.dest = self.new_root / "My Film"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make_production(self, src):
        s = str(src)
        (src / "01 - Footage").mkdir(parents=True)
        (src / "01 - Footage" / "clip A.mov").write_bytes(os.urandom(4096))
        (src / "01 - Footage" / "clip A.xml").write_text(f"<clip>{s}/01 - Footage/clip A.mov</clip>")   # an original
        (src / "graphics" / "title_v01").mkdir(parents=True)
        (src / "graphics" / "title_v01" / "title.mov").write_bytes(os.urandom(2048))
        (src / ".film-editor").mkdir()
        (src / "CLAUDE.md").write_text(f"# My Film\nFootage: {s}/01 - Footage\n")
        xml = (f'<?xml version="1.0"?><PremiereData><Media><FilePath>{s}/01 - Footage/clip A.mov</FilePath>'
               f'<ActualMediaFilePath>{s}/01 - Footage/clip A.mov</ActualMediaFilePath></Media>'
               f'<Media><FilePath>{s}/graphics/title_v01/title.mov</FilePath></Media>'
               f'<Media><FilePath>{self.shared}/song.wav</FilePath></Media>'
               f'<Scratch>{s}/Adobe Premiere Pro Video Previews</Scratch></PremiereData>')
        (src / "My Film.prproj").write_bytes(gzip.compress(xml.encode()))
        b = src / "editing" / "build" / "rough_v01"
        b.mkdir(parents=True)
        (b / "plan.json").write_text(json.dumps({"size": [1920, 1080], "video": [
            {"kind": "clip", "path": f"{s}/01 - Footage/clip A.mov", "t0": 0, "t1": 2}]}))
        (b / "calls.jsonl").write_text(json.dumps({"tool": "import_media", "path": f"{s}/01 - Footage/clip A.mov"}) + "\n")
        (b / "rough_v01.journal").write_text(f"import {s}/graphics/title_v01/title.mov\n")
        (src / "graphics" / "INDEX.json").write_text(json.dumps({"title": f"{s}/graphics/title_v01/title.mov"}))
        (src / "scripts").mkdir()
        (src / "scripts" / "render.sh").write_text(f'#!/bin/sh\nffmpeg -i "{s}/01 - Footage/clip A.mov" out.mp4\n')
        (src / ".film-editor" / "state.json").write_text(json.dumps({"root": s, "other": s + " 2/x"}))
        (src / ".film-editor" / "lease.json.generation").write_text("7")
        (src / "latest.mov").symlink_to(f"{s}/graphics/title_v01/title.mov")             # absolute, inside
        (src / "music.wav").symlink_to(f"{self.shared}/song.wav")                         # absolute, outside
        (src / "clip.mov").symlink_to("01 - Footage/clip A.mov")                          # relative, inside
        return src

    def quiet(self, fn, *a, **k):
        with contextlib.redirect_stdout(io.StringIO()):
            return fn(*a, **k)

    def test_plan_is_read_only_and_finds_every_kind_of_absolute_path(self):
        before = tree_digest(self.src)
        p = self.M.plan(self.src, self.new_root)
        self.assertTrue(p["ready"], p["blockers"])
        self.assertEqual(tree_digest(self.src), before)
        self.assertFalse(self.dest.exists())
        kinds = {x["file"]: x["kind"] for x in p["absolute_paths"]}
        for f, k in {"editing/build/rough_v01/plan.json": "build", "editing/build/rough_v01/calls.jsonl": "build",
                     "editing/build/rough_v01/rough_v01.journal": "build", "graphics/INDEX.json": "graphics-index",
                     "scripts/render.sh": "script", ".film-editor/state.json": "film-editor", "CLAUDE.md": "text"}.items():
            self.assertEqual(kinds.get(f), k, f)
        pj = p["prproj"][0]
        self.assertEqual(pj["inside_src"], 2)                              # unique stored paths
        self.assertEqual(pj["external"], [str(self.shared / "song.wav")])
        self.assertEqual(pj["src_strings"], 4)                             # media fields and the scratch path
        links = {x["link"]: x["action"] for x in p["symlinks"]}
        self.assertEqual(links, {"latest.mov": "retarget to DEST", "music.wav": "keep unchanged",
                                 "clip.mov": "keep unchanged"})

    def test_full_migration_copies_rewrites_the_copy_only_and_verifies(self):
        before = tree_digest(self.src)
        self.quiet(self.M.copy, self.src, self.new_root)
        self.quiet(self.M.rewrite, self.src, self.new_root)
        rep = self.M.verify(self.src, self.new_root, allow_external=[str(self.shared)])
        self.assertTrue(rep["ok"], rep["failures"])
        self.assertEqual(tree_digest(self.src), before, "the source must never change")
        d, s = str(self.dest), str(self.src)
        xml = gzip.decompress((self.dest / "My Film.prproj").read_bytes()).decode()
        self.assertNotIn(s + "/", xml)
        self.assertIn(f"{d}/01 - Footage/clip A.mov", xml)
        self.assertIn(f"{self.shared}/song.wav", xml)
        self.assertTrue((self.dest / "My Film.prproj.pre-migrate").is_file())
        self.assertEqual((self.dest / "01 - Footage" / "clip A.xml").read_bytes(),
                         (self.src / "01 - Footage" / "clip A.xml").read_bytes())          # originals never rewritten
        self.assertTrue(any("an original" in w for w in rep["warnings"]))
        plan = json.loads((self.dest / "editing/build/rough_v01/plan.json").read_text())
        self.assertEqual(plan["video"][0]["path"], f"{d}/01 - Footage/clip A.mov")
        self.assertTrue((self.dest / "editing/build/rough_v01/plan.json.pre-migrate").is_file())
        state = json.loads((self.dest / ".film-editor/state.json").read_text())
        self.assertEqual(state, {"root": d, "other": s + " 2/x"})          # a sibling with a longer name is not SRC
        self.assertEqual(os.readlink(self.dest / "latest.mov"), f"{d}/graphics/title_v01/title.mov")
        self.assertEqual(os.readlink(self.dest / "music.wav"), f"{self.shared}/song.wav")
        self.assertEqual(os.readlink(self.dest / "clip.mov"), "01 - Footage/clip A.mov")
        # the lease is re-issued: none carried, the generation continues, the move is logged
        self.assertFalse((self.dest / ".film-editor/lease.json").exists())
        self.assertEqual((self.dest / ".film-editor/lease.json.generation").read_text(), "7")
        ev = [json.loads(l) for l in (self.dest / ".film-editor/handoffs.jsonl").read_text().splitlines()]
        self.assertEqual(ev[-1]["event"], "migrated")
        report = (self.dest / ".film-editor/migration/report.md").read_text()
        self.assertIn("A Premiere test is still required", report)
        self.assertIn("is not removed by this tool", report)

    def test_external_media_must_be_allowed_and_src_changes_fail_verification(self):
        self.quiet(self.M.copy, self.src, self.new_root)
        self.quiet(self.M.rewrite, self.src, self.new_root)
        rep = self.M.verify(self.src, self.new_root)
        self.assertFalse(rep["ok"])
        self.assertTrue(any("not an allowed external path" in f for f in rep["failures"]), rep["failures"])
        (self.src / "editing" / "notes.md").write_text("edited after the copy")
        rep = self.M.verify(self.src, self.new_root, allow_external=[str(self.shared)])
        self.assertTrue(any("SRC changed since the copy" in f for f in rep["failures"]), rep["failures"])

    def test_verify_fails_before_rewrite_and_on_a_tampered_copy(self):
        self.quiet(self.M.copy, self.src, self.new_root)
        rep = self.M.verify(self.src, self.new_root, allow_external=[str(self.shared)])
        self.assertFalse(rep["ok"])
        self.assertTrue(any("still names SRC" in f for f in rep["failures"]))
        self.quiet(self.M.rewrite, self.src, self.new_root)
        (self.dest / "01 - Footage" / "clip A.mov").write_bytes(b"damaged")
        rep = self.M.verify(self.src, self.new_root, allow_external=[str(self.shared)])
        self.assertTrue(any("content differs" in f for f in rep["failures"]), rep["failures"])

    def test_recopy_after_rewrite_rewrites_the_new_project_not_the_old_backup(self):
        self.quiet(self.M.copy, self.src, self.new_root)
        self.quiet(self.M.rewrite, self.src, self.new_root)
        proj = self.src / "My Film.prproj"                     # the director keeps editing at SRC, then copies again
        xml = gzip.decompress(proj.read_bytes()).decode().replace("</PremiereData>", "<Edit>v2</Edit></PremiereData>")
        proj.write_bytes(gzip.compress(xml.encode()))
        self.quiet(self.M.copy, self.src, self.new_root, recopy=True)
        rep = self.M.verify(self.src, self.new_root, allow_external=[str(self.shared)])
        self.assertFalse(rep["ok"])
        self.assertTrue(any("rewrite has not run" in f for f in rep["failures"]), rep["failures"])
        self.quiet(self.M.rewrite, self.src, self.new_root)
        rep = self.M.verify(self.src, self.new_root, allow_external=[str(self.shared)])
        self.assertTrue(rep["ok"], rep["failures"])
        got = gzip.decompress((self.dest / "My Film.prproj").read_bytes()).decode()
        self.assertIn("<Edit>v2</Edit>", got)                  # the later edit survives the second rewrite
        self.assertNotIn(str(self.src) + "/", got)

    def test_copy_resumes_and_skips_verified_files(self):
        man = self.quiet(self.M.copy, self.src, self.new_root)
        n = len(man["files"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.M.copy(self.src, self.new_root)
        self.assertIn(f"0 copied and verified, {n} already verified", out.getvalue())
        # an interrupted copy: a file and its record lost, a stale partial left behind
        (self.dest / "01 - Footage" / "clip A.mov").unlink()
        (self.dest / "graphics" / "title_v01" / "title.mov.partial").write_bytes(b"half")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.M.copy(self.src, self.new_root)
        self.assertIn("1 copied and verified", out.getvalue())

    def test_live_lease_refuses_unless_checkpointed(self):
        sleeper = subprocess.Popen(["sleep", "60"])
        try:
            S = load("session")
            started = None
            for _ in range(50):
                info = S.proc(sleeper.pid)
                if info:
                    started = info[1]
                    break
            (self.src / ".film-editor" / "lease.json").write_text(json.dumps(
                {"holder": {"pid": sleeper.pid, "pid_started": started, "harness": "claude-code"},
                 "project": str(self.src), "generation": 8}))
            p = self.M.plan(self.src, self.new_root)
            self.assertTrue(p["leases_held"])
            with self.assertRaises(self.M.Refused):
                self.quiet(self.M.copy, self.src, self.new_root)
            self.quiet(self.M.copy, self.src, self.new_root, checkpointed=True)
            self.assertFalse((self.dest / ".film-editor" / "lease.json").exists())   # never carried
            self.quiet(self.M.rewrite, self.src, self.new_root)
            self.assertEqual((self.dest / ".film-editor/lease.json.generation").read_text(), "8")
        finally:
            sleeper.kill()
            sleeper.wait()

    def test_refusals_missing_root_foreign_destination_and_overlap(self):
        with self.assertRaises(self.M.Refused):
            self.M.plan(self.src, self.tmp / "Unplugged Drive")
        (self.new_root / "My Film").mkdir()
        (self.new_root / "My Film" / "unrelated.txt").write_text("x")
        self.assertFalse(self.M.plan(self.src, self.new_root)["ready"])
        self.assertTrue(self.M.plan(self.src, self.new_root, name="My Film moved")["ready"])
        with self.assertRaises(self.M.Refused):
            self.M.plan(self.src, self.src)
        with self.assertRaises(self.M.Refused):
            self.M.plan(self.old_root, self.new_root)                  # a folder of productions, not a production

    def test_unavailable_configured_destination_root_refuses(self):
        (self.home / "storage-roots.json").write_text(json.dumps({"roots": [
            {"name": "ext", "path": str(self.tmp / "Gone Drive" / "Productions"), "kind": "external",
             "role": "active-productions"}]}))
        try:
            (self.tmp / "Gone Drive" / "Productions").mkdir(parents=True)
            p = self.M.plan(self.src, self.tmp / "Gone Drive" / "Productions")
            # a temp folder sits on the internal disk: an external root there reads as a stray folder, never usable
            self.assertFalse(p["ready"])
            self.assertTrue(any("internal volume" in b for b in p["blockers"]), p["blockers"])
        finally:
            (self.home / "storage-roots.json").unlink()

    def test_cli_runs_end_to_end(self):
        env = os.environ.copy()
        run = lambda *a: subprocess.run([sys.executable, str(SCRIPTS / "production_migrate.py"), *a],  # noqa: E731
                                        capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(run("plan", str(self.src), str(self.new_root)).returncode, 0)
        self.assertEqual(run("copy", str(self.src), str(self.new_root)).returncode, 0)
        self.assertEqual(run("rewrite", str(self.src), str(self.new_root)).returncode, 0)
        r = run("verify", str(self.src), str(self.new_root), "--allow-external", str(self.shared))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("REQUIRED", r.stdout)
        self.assertIn("Premiere test is still required", run("report", str(self.src), str(self.new_root)).stdout)


if __name__ == "__main__":
    unittest.main()



class ReviewFixes(Migration):
    """Independent-review regressions: destination work, vanishing drive, reserved names, quick verify."""

    def copy_and_rewrite(self):
        self.quiet(self.M.copy, self.src, self.new_root)
        self.quiet(self.M.rewrite, self.src, self.new_root)

    def test_recopy_after_rewrite_is_refused_and_keeps_destination_edits(self):
        self.copy_and_rewrite()
        note = self.dest / "CLAUDE.md"
        note.write_text("edited at the destination")
        with self.assertRaises(self.M.Refused):
            self.quiet(self.M.copy, self.src, self.new_root)
        self.assertEqual(note.read_text(), "edited at the destination")

    def test_destination_lease_is_never_cleared(self):
        self.quiet(self.M.copy, self.src, self.new_root)
        lease = self.dest / ".film-editor" / "lease.json"
        lease.write_text("{}")
        with self.assertRaises(self.M.Refused):
            self.quiet(self.M.rewrite, self.src, self.new_root)
        self.assertTrue(lease.exists())

    def test_reserved_backup_suffix_in_source_blocks_the_plan(self):
        (self.src / "editing" / "x.pre-migrate").write_text("mine")
        p = self.M.plan(self.src, self.new_root)
        self.assertFalse(p["ready"])
        self.assertTrue(any("pre-migrate" in b for b in p["blockers"]))

    def test_destination_root_vanishing_mid_copy_stops_without_recreating_it(self):
        real = self.M._copy_one

        def vanish(s, d):
            out = real(s, d)
            shutil.rmtree(self.new_root)      # the drive is pulled after the first file
            return out

        self.M._copy_one = vanish
        try:
            with self.assertRaises(self.M.Refused):
                self.quiet(self.M.copy, self.src, self.new_root)
        finally:
            self.M._copy_one = real
        self.assertFalse(self.new_root.exists())

    def test_quick_verify_is_labelled_quick(self):
        self.copy_and_rewrite()
        rep = self.quiet(self.M.verify, self.src, self.new_root, quick=True)
        man = json.loads((self.dest / self.M.MIGRATION_DIR / "manifest.json").read_text())
        self.assertEqual(man["status"], "verified-quick" if rep["ok"] else "failed-verification")
