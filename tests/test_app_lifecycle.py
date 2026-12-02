#!/usr/bin/env python3
"""Tests for scripts/app_lifecycle.py with fakes (no Adobe app is touched). Standard library only.

    python3 tests/test_app_lifecycle.py

Regressions encoded here:
- 2026-12-02: an agent sent `quit` to Premiere it had launched while the director had since opened an unrelated
  personal project. Quit must be refused unless every open project is provably this production's own, and refused
  when the open documents are unknown.
- 2026-12-02: a Cmd-Q keystroke reached the frontmost app (not Premiere) after `activate` timed out. The module must
  never send keystrokes or signals to applications.
"""
import json, os, re, sys, tempfile, unittest
os.environ.setdefault("SPLICE87_APP_BOUNDARY", "fake")   # unit tests never launch or drive real apps
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import app_lifecycle as al  # noqa: E402

REC = {"name": "Adobe Premiere Pro 2026", "app": "/Applications/X.app", "version": "26.5.3", "executable": "/x"}


class FakeConn:
    def __init__(self, open_paths=(), active=None, connected=True, after=None):
        self.open, self.active, self.connected, self.after, self.calls = list(open_paths), active, connected, after, []

    def _info(self):
        return {"path": self.active, "openProjects": [{"path": p, "name": Path(p).name} for p in self.open]}

    def state(self, wait=0.0):
        return (self.connected, self._info() if self.connected else None)

    def call(self, tool, **args):
        self.calls.append((tool, args))
        if tool in ("open_project", "new_project"):
            p = self.after if self.after is not None else os.path.realpath(args["path"])
            if tool == "new_project":
                Path(args["path"]).write_text("prproj")
            self.open.append(p)
            self.active = p
        return {"success": True}


class Lifecycle(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.root = self.tmp / "Film"
        self.root.mkdir()
        self.target = os.path.realpath(self.root / "Film.prproj")
        al.wait_until.__defaults__  # noqa: B018  (keep import side-effect free)

    def ensure(self, conn, running=True, launched=None, create=True):
        return al.ensure_project(self.root, "Film.prproj", conn, REC, create=create, wait=0.1,
                                 is_running=lambda: running, do_launch=lambda d: launched.append(d) if launched is not None else None)

    # --- ensure ---------------------------------------------------------------------------------------------
    def test_creates_from_home_screen_and_records_ownership(self):
        c = FakeConn()
        r = self.ensure(c)
        self.assertEqual(r["action"], "created")
        self.assertEqual(c.calls[0][0], "new_project")
        self.assertIn(self.target, al.own_projects(self.root))

    def test_opens_existing_project_from_home(self):
        Path(self.target).write_text("x")
        c = FakeConn()
        self.assertEqual(self.ensure(c)["action"], "opened")
        self.assertEqual(c.calls[0][0], "open_project")

    def test_already_active_does_nothing(self):
        c = FakeConn(open_paths=[self.target], active=self.target)
        self.assertEqual(self.ensure(c)["action"], "already-active")
        self.assertEqual(c.calls, [])

    def test_refuses_when_unrelated_project_is_open(self):
        other = "/Users/x/Movies/Home Videos/Personal/Personal.prproj"
        c = FakeConn(open_paths=[other], active=other)
        with self.assertRaises(al.Refused) as e:
            self.ensure(c)
        self.assertIn("never closed, switched or saved", str(e.exception))
        self.assertEqual(c.calls, [], "nothing may be sent while an unrelated project is open")

    def test_identity_mismatch_after_open_stops(self):
        Path(self.target).write_text("x")
        c = FakeConn(after="/somewhere/else.prproj")
        orig = al.wait_until
        al.wait_until = lambda pred, timeout, **k: pred()
        try:
            with self.assertRaises(al.Refused) as e:
                self.ensure(c)
        finally:
            al.wait_until = orig
        self.assertEqual(e.exception.code, 6)

    def test_launches_with_document_when_closed(self):
        Path(self.target).write_text("x")
        launched, state = [], {"up": False}
        c = FakeConn(open_paths=[self.target], active=self.target)
        r = al.ensure_project(self.root, "Film.prproj", c, REC, wait=0.1,
                              is_running=lambda: state["up"], do_launch=lambda d: (launched.append(d), state.update(up=True)))
        self.assertEqual(r["action"], "already-active")
        self.assertEqual(os.path.realpath(launched[0]), self.target)

    def test_not_connected_escalates(self):
        with self.assertRaises(al.Refused) as e:
            self.ensure(FakeConn(connected=False))
        self.assertEqual(e.exception.code, 5)

    def test_refuses_to_create_outside_root(self):
        c = FakeConn()
        with self.assertRaises(al.Refused):
            al.ensure_project(self.root, "../Escape.prproj", c, REC, wait=0.1, is_running=lambda: True, do_launch=lambda d: None)

    # --- quit: the 2026-12-02 regression ---------------------------------------------------------------------
    def test_quit_refused_with_unrelated_project_open(self):
        al.record_own(self.root, self.target)
        other = "/Users/x/Movies/Home Videos/Personal/Personal.prproj"
        sent = []
        c = FakeConn(open_paths=[self.target, other], active=other)
        with self.assertRaises(al.Refused):
            al.quit_premiere(self.root, c, REC, is_running=lambda: True, send_quit=lambda: sent.append(1) or True)
        self.assertEqual(sent, [], "quit must never be sent while an unrelated project is open")
        self.assertNotIn("save_project", [t for t, _ in c.calls])

    def test_quit_refused_when_documents_unknown(self):
        sent = []
        with self.assertRaises(al.Refused):
            al.quit_premiere(self.root, FakeConn(connected=False), REC, is_running=lambda: True,
                             send_quit=lambda: sent.append(1) or True)
        self.assertEqual(sent, [])

    def test_quit_own_project_saves_then_quits(self):
        al.record_own(self.root, self.target)
        state = {"up": True}
        c = FakeConn(open_paths=[self.target], active=self.target)
        r = al.quit_premiere(self.root, c, REC, is_running=lambda: state["up"],
                             send_quit=lambda: state.update(up=False) or True)
        self.assertEqual(r["action"], "quit")
        self.assertEqual(c.calls[0][0], "save_project")

    def test_never_keystrokes_or_signals(self):
        src = (ROOT / "scripts" / "app_lifecycle.py").read_text()
        code = "\n".join(l for l in src.splitlines() if not l.lstrip().startswith("#"))
        code = re.sub(r'"""[\s\S]*?"""', "", code)
        for bad in ("keystroke", "key code", "os.kill", "signal.", "pkill", "killall", '"kill"', "SIGTERM", "SIGKILL"):
            self.assertNotIn(bad, code, f"app_lifecycle must not use {bad}")

    # --- leases -----------------------------------------------------------------------------------------------
    def test_lease_held_by_other_harness_refuses(self):
        with self.assertRaises(al.Refused):
            al.lease_gate(lambda: ("held", {"holder": {"pid": 42, "harness": "codex"}}))
        for ok in ("free", "mine", "stale"):
            self.assertEqual(al.lease_gate(lambda ok=ok: (ok, None)), ok)

    # --- test boundary (2026-12-02: the suite launched the real Premiere) -----------------------------------
    def test_boundary_refuses_real_launch(self):
        self.assertTrue(al.fake_boundary())
        with self.assertRaises(al.Refused):
            al.launch(REC)

    def test_fake_connector_server_is_a_boundary(self):
        saved = os.environ.pop("SPLICE87_APP_BOUNDARY")
        try:
            os.environ["FILM_EDITOR_CONNECTOR_SERVER"] = "/x/tests/fake_premiere_mcp.py"
            self.assertTrue(al.fake_boundary())
        finally:
            os.environ["SPLICE87_APP_BOUNDARY"] = saved
            os.environ.pop("FILM_EDITOR_CONNECTOR_SERVER", None)

    # --- discovery --------------------------------------------------------------------------------------------
    def test_discover_newest_and_skips_render_engine(self):
        import plistlib
        apps = self.tmp / "Applications"
        for folder, app, ver in [("Adobe Premiere Pro 2025", "Adobe Premiere Pro 2025", "25.1"),
                                 ("Adobe Premiere Pro 2026", "Adobe Premiere Pro 2026", "26.5.3"),
                                 ("Adobe After Effects 2027", "Adobe After Effects Render Engine 2027", "27.0"),
                                 ("Adobe After Effects 2027", "Adobe After Effects 2027", "27.0")]:
            c = apps / folder / f"{app}.app" / "Contents"
            c.mkdir(parents=True, exist_ok=True)
            (c / "Info.plist").write_bytes(plistlib.dumps({"CFBundleShortVersionString": ver, "CFBundleExecutable": app}))
        found = al.discover(apps)
        self.assertEqual(found["premiere"]["version"], "26.5.3")
        self.assertEqual(found["after-effects"]["name"], "Adobe After Effects 2027")

    def test_agent_detection(self):
        ext = self.tmp / "ext" / "CSXS"
        ext.mkdir(parents=True)
        (ext / "manifest.xml").write_text("<Extension Id=\"com.premiereconnector.panel\"/>")
        self.assertFalse(al.agent_installed(ext.parent))
        (ext / "manifest.xml").write_text("<Extension Id=\"com.premiereconnector.agent\"/>")
        self.assertTrue(al.agent_installed(ext.parent))


if __name__ == "__main__":
    unittest.main(verbosity=1)
