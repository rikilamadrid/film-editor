#!/usr/bin/env python3
"""Tests for scripts/premiere_client.py and `session.py preflight`, against a fake MCP server. No Premiere.

    python3 tests/test_premiere_client.py

Every case uses its own FILM_EDITOR_HOME and project under a temporary directory.
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
CLIENT = SKILL / "scripts" / "premiere_client.py"
SESSION = SKILL / "scripts" / "session.py"
FAKE = SKILL / "tests" / "fake_premiere_mcp.py"
CANONICAL = json.loads((SKILL / "assets" / "harness" / "claude-settings.json").read_text())["permissions"]["deny"]
DENIED = sorted(r.split("__")[-1] for r in CANONICAL)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fe-prc-"))
        self.home = self.tmp / "home"
        self.home.mkdir()
        (self.home / "connector.json").write_text(json.dumps({"node": sys.executable, "server": str(FAKE)}))
        self.project = self.tmp / "Film"
        (self.project / ".claude").mkdir(parents=True)
        (self.project / "CLAUDE.md").write_text("# test film\n")
        shutil.copy(SKILL / "assets" / "harness" / "claude-settings.json", self.project / ".claude" / "settings.json")
        self.log = self.tmp / "requests.jsonl"
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("FAKE_", "FILM_EDITOR_CONNECTOR_", "FILM_EDITOR_PRC_"))}
        self.env.update(FILM_EDITOR_HOME=str(self.home), FAKE_LOG=str(self.log),
                        FILM_EDITOR_CONNECTOR_PORT=str(free_port()))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_script(self, script, *args, timeout=60, **env):
        e = {**self.env, **env}
        p = subprocess.run([sys.executable, str(script), *args], capture_output=True, text=True, env=e, timeout=timeout)
        return p.returncode, p.stdout, p.stderr

    def client(self, *args, **env):
        return self.run_script(CLIENT, *args, **env)

    def sent_tools(self):
        if not self.log.exists():
            return []
        return [m["params"]["name"] for m in map(json.loads, self.log.read_text().splitlines())
                if m.get("method") == "tools/call"]


class Client(Base):
    def test_probe_live_and_refuses_every_denied_tool_without_sending_it(self):
        rc, out, err = self.client("probe", "--project", str(self.project), "--json", "--wait", "2")
        self.assertEqual(rc, 0, err)
        r = json.loads(out)
        self.assertTrue(r["connected"])
        self.assertEqual(r["refused"], DENIED)
        self.assertEqual(r["denied"], DENIED)
        self.assertEqual(r["server_exposes_denied"],
                         sorted({"save_project_as", "close_project", "create_proxy", "relink_media",
                                 "set_scratch_disks", "set_xmp_metadata"}))
        self.assertEqual(set(self.sent_tools()), {"get_status"}, "no denied tool may reach the server")

    def test_project_can_add_denied_tools_but_not_remove_any(self):
        (self.project / ".claude" / "settings.json").write_text(json.dumps(
            {"permissions": {"deny": ["mcp__premiere-connector__get_timeline_clips", "Bash(rm:*)"]}}))
        rc, out, err = self.client("probe", "--project", str(self.project), "--json", "--wait", "1")
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["denied"], sorted(DENIED + ["get_timeline_clips"]))
        rc, out, err = self.client("call", "get_timeline_clips", "--project", str(self.project))
        self.assertEqual(rc, 2)
        self.assertIn("REFUSED", out)
        self.assertNotIn("get_timeline_clips", self.sent_tools())

    def test_a_sequence_with_a_denied_tool_is_refused_whole(self):
        rc, out, err = self.client("call", "get_project_info", "save_project_as", '{"path": "/tmp/x.prproj"}',
                                   "get_status", "--wait", "1")
        self.assertEqual(rc, 2, out + err)
        self.assertIn("== save_project_as REFUSED", out)
        self.assertNotIn("== get_project_info", out)
        self.assertEqual(self.sent_tools(), [], "nothing in a refused sequence reaches the server")

    def test_call_runs_tools_in_order(self):
        rc, out, err = self.client("call", "get_project_info", "get_status", "--wait", "1")
        self.assertEqual(rc, 0, out + err)
        self.assertLess(out.index("== get_project_info"), out.index("== get_status\n"))

    def test_wildcard_and_server_wide_deny_rules(self):
        for rule in ("mcp__premiere-connector__*", "mcp__premiere-connector", "mcp__premiere-connector__save_*"):
            (self.project / ".claude" / "settings.json").write_text(json.dumps({"permissions": {"deny": [rule]}}))
            rc, out, err = self.client("call", "save_project", "--project", str(self.project))
            self.assertEqual(rc, 2, rule)
            self.assertIn("REFUSED", out, rule)
        self.assertNotIn("save_project", self.sent_tools())

    def test_settings_local_rules_count(self):
        (self.project / ".claude" / "settings.local.json").write_text(json.dumps(
            {"permissions": {"deny": ["mcp__premiere-connector__get_project_info"]}}))
        rc, out, err = self.client("call", "get_project_info", "--project", str(self.project))
        self.assertEqual(rc, 2)
        self.assertEqual(self.sent_tools(), [])

    def test_list_marks_denied_tools(self):
        rc, out, err = self.client("list")
        self.assertEqual(rc, 0, err)
        self.assertIn("save_project_as  [DENIED]", out)
        self.assertIn("get_status\n", out)

    def test_timeout_is_diagnosed_as_a_probable_modal_dialog(self):
        rc, out, err = self.client("call", "get_project_info", "--timeout", "2", "--wait", "1",
                                   FAKE_HANG="get_project_info")
        self.assertEqual(rc, 4)
        self.assertIn("modal dialog", err)
        self.assertIn("Do not repeat a mutation blindly", err)

    def test_panel_not_connected(self):
        rc, out, err = self.client("probe", "--wait", "1", FAKE_PANEL="disconnected")
        self.assertEqual(rc, 5)
        self.assertIn("panel is not connected", err)

    def test_waits_for_a_late_panel(self):
        rc, out, err = self.client("probe", "--wait", "10", FAKE_PANEL="late:3")
        self.assertEqual(rc, 0, err)

    def test_not_configured(self):
        (self.home / "connector.json").unlink()
        rc, out, err = self.client("probe")
        self.assertEqual(rc, 3)
        self.assertIn("not configured", err)

    def test_server_crash_reports_its_stderr(self):
        rc, out, err = self.client("probe", FAKE_CRASH="init")
        self.assertEqual(rc, 5)
        self.assertIn("Cannot find module", err)


class Preflight(Base):
    def test_ready(self):
        rc, out, err = self.run_script(SESSION, "preflight", "--project", str(self.project), "--wait", "2")
        self.assertEqual(rc, 0, out + err)
        self.assertIn(f"{len(DENIED)}/{len(DENIED)} denied tools refused", out)
        self.assertIn("result      : ready", out)

    def test_timeout(self):
        rc, out, err = self.run_script(SESSION, "preflight", "--project", str(self.project), "--timeout", "2",
                                       "--wait", "1", FAKE_HANG="get_status")
        self.assertEqual(rc, 4, out + err)
        self.assertIn("modal dialog", out)
        self.assertIn("result      : timeout", out)

    def test_not_connected(self):
        rc, out, err = self.run_script(SESSION, "preflight", "--project", str(self.project), "--wait", "1",
                                       FAKE_PANEL="disconnected")
        self.assertEqual(rc, 5, out + err)
        self.assertIn("result      : not connected", out)

    def test_unconfigured(self):
        (self.home / "connector.json").unlink()
        rc, out, err = self.run_script(SESSION, "preflight", "--project", str(self.project))
        self.assertEqual(rc, 3, out + err)


if __name__ == "__main__":
    unittest.main(verbosity=2)
