#!/usr/bin/env python3
"""Studio Experience: the splice.py router, host-aware help, first run, the onboarding interview and brief, modes,
status, resume and doctor. Temporary FILM_EDITOR_HOME, HOME and project roots; no Adobe app, no browser, no network.

    python3 tests/test_studio_experience.py
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "tests"))
from fe_testkit import ModuleEnv, permissive_storage_policy  # noqa: E402
import splice  # noqa: E402

ENV = ModuleEnv.temp_home(prefix="fe-studio-experience-home-", SPLICE87_OFFLINE="1", SPLICE87_APP_BOUNDARY="fake")
ENV.install(globals())
SCRIPT = SKILL / "scripts" / "splice.py"


class Base(unittest.TestCase):
    def setUp(self):
        t = Path(tempfile.mkdtemp(prefix="fe-sx-"))
        self.home, self.data, self.proj = t / "home", t / "data", t / "Summer Film"
        for d in (self.home, self.data, self.proj, t / "apps", t / "volumes"):
            d.mkdir(parents=True, exist_ok=True)
        self.env = {**os.environ, "HOME": str(self.home), "FILM_EDITOR_HOME": str(self.data),
                    "SPLICE87_OFFLINE": "1", "SPLICE87_APP_BOUNDARY": "fake", "SPLICE87_HOST": "unknown",
                    "SPLICE87_APPLICATIONS": str(t / "apps"), "SPLICE87_VOLUMES_DIR": str(t / "volumes"),
                    "SPLICE_WEB_NODE": str(t / "no-node"), "FILM_EDITOR_STORAGE_POLICY": permissive_storage_policy()}
        self.env.pop("CLAUDE_CONFIG_DIR", None)

    def run_splice(self, *args, host=None, project=True):
        env = dict(self.env, **({"SPLICE87_HOST": host} if host else {}))
        argv = [sys.executable, str(SCRIPT), *args] + (["--project", str(self.proj)] if project else [])
        p = subprocess.run(argv, capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return p.stdout

    def media(self):
        (self.proj / "footage").mkdir()
        (self.proj / "photos").mkdir()
        for f in ("footage/a.mov", "footage/b.MP4", "photos/x.jpg", "photos/y.heic"):
            (self.proj / f).write_bytes(b"0")

    def brief(self):
        return json.loads((self.proj / "editing" / "brief.json").read_text())


class Routing(Base):
    def test_every_verb_routes_to_a_handler_or_an_honest_fallback(self):
        for verb, (_, plain, route) in splice.VERBS.items():
            out = self.run_splice(verb)
            if route is None:
                self.assertNotIn("is not automated", out, verb)
            else:
                self.assertIn("is not automated by splice.py yet", out, verb)
                self.assertIn(plain, out, verb)
                self.assertIn("scripts/", out, verb)
        self.assertEqual(set(splice.VERBS), {"start", "resume", "status", "import", "inspire", "edit", "review",
                                             "export", "archive", "doctor", "update", "help"})
        for route in (r for _, _, r in splice.VERBS.values() if r):
            for item in route:
                if item.startswith("python3 scripts/"):
                    self.assertTrue((SKILL / item.split()[1]).is_file(), item)

    def test_no_verb_prints_help(self):
        self.assertIn("start", self.run_splice(project=False))


class Host(Base):
    def test_detection_reuses_ancestry_then_environment(self):
        self.assertEqual(splice.detect_host({}, False)[0], "unknown")
        self.assertEqual(splice.detect_host({"CLAUDECODE": "1"}, False)[0], "claude-code")
        self.assertEqual(splice.detect_host({"CODEX_THREAD_ID": "x"}, False)[0], "codex")
        self.assertEqual(splice.detect_host({}, (1, "t", "codex")), ("codex", "process ancestry"))
        self.assertEqual(splice.detect_host({"SPLICE87_HOST": "unknown", "CLAUDECODE": "1"}, False)[0], "unknown")

    def test_help_never_claims_syntax_the_host_lacks(self):
        out = self.run_splice("help", host="unknown", project=False)
        self.assertIn("unknown host: use plain language", out)
        self.assertNotIn("/splice", out)
        self.assertNotIn("$splice", out)
        out = self.run_splice("help", host="codex", project=False)
        self.assertIn("$splice87 start", out)
        self.assertNotIn("/splice", out)
        out = self.run_splice("help", host="claude-code", project=False)
        self.assertIn("/splice87 start", out)
        self.assertNotIn("/splice start", out)               # the alias is not installed in this HOME
        self.assertNotIn("$splice", out)
        alias = self.home / ".claude" / "skills" / "splice"
        alias.parent.mkdir(parents=True)
        alias.symlink_to(SKILL / "compat" / "splice")
        self.assertIn("/splice start", self.run_splice("help", host="claude-code", project=False))
        self.assertEqual(splice.syntax("unknown", alias=True), [])


class FirstRun(Base):
    def test_marker_written_once_setup_has_run(self):
        self.assertIn("first time", self.run_splice("help", project=False))
        rep = json.loads(self.run_splice("doctor", "--json", project=False))
        self.assertTrue(rep["first_run"])
        self.assertTrue((self.data / splice.MARKER).is_file())
        self.assertNotIn("first time", self.run_splice("help", project=False))
        self.assertFalse(json.loads(self.run_splice("doctor", "--json", project=False))["first_run"])


class Onboarding(Base):
    def test_interview_state_machine_and_resume(self):
        self.media()
        out = self.run_splice("start")
        self.assertIn("Question 1 of", out)
        self.assertIn("What would you like to make", out)
        self.assertIn("Skip:", out)
        self.assertIn("Why it matters", out)
        self.assertEqual(self.brief()["discovered"]["folders"],
                         [{"path": "footage", "videos": 2, "photos": 0, "archives": 0},
                          {"path": "photos", "videos": 0, "photos": 2, "archives": 0}])
        out = self.run_splice("answer", "what", "a film of our summer trip for the family")
        self.assertIn("How involved", out)
        self.run_splice("answer", "mode", "director")
        out = self.run_splice("start")                       # interrupted: a new process continues, it does not restart
        self.assertIn("Where are the photos and videos", out)
        self.assertIn("I found: footage/ (2 videos); photos/ (2 photos)", out)
        self.run_splice("answer", "sources", "yes")
        b = self.brief()
        self.assertEqual(b["answers"]["sources"]["confirmed"], ["footage", "photos"])
        self.assertEqual(b["answers"]["what"]["source"], "user")
        out = self.run_splice("skip", "story")
        self.assertIn("(default)", out)
        b = self.brief()
        self.assertEqual(b["answers"]["story"]["source"], "default")    # never recorded as the director's words
        self.assertEqual(b["film_type"]["value"], "travel")
        self.run_splice("answer", "people", "Ana, my sister; Leo, our son")
        self.run_splice("answer", "events", "the boat trip, Leo's first swim")
        self.run_splice("answer", "exclusions", "the hospital visit")
        out = self.run_splice("answer", "direction", "propose it")
        self.assertIn("proposal", out)
        self.assertTrue(self.brief()["answers"]["direction"]["proposals"])
        out = self.run_splice("answer", "platforms", "YouTube")
        self.assertIn("complete", out)
        b = self.brief()
        self.assertTrue(b["complete"])
        self.assertEqual([p["name"] for p in b["protagonists"]], ["Ana", "Leo"])
        self.assertEqual(b["experiences"]["exclude"], ["the-hospital-visit"])
        self.assertNotIn("length", b["answers"])            # an expert question, not asked in director mode

    def test_unknown_key_and_bad_mode_are_refused(self):
        self.run_splice("start")
        for args in (["answer", "colour", "blue"], ["answer", "mode", "boss"], ["skip", "nope"]):
            p = subprocess.run([sys.executable, str(SCRIPT), *args, "--project", str(self.proj)],
                               capture_output=True, text=True, env=self.env)
            self.assertNotEqual(p.returncode, 0, args)

    def test_brief_schema_markdown_and_brief_check(self):
        self.run_splice("start", "a", "birthday", "film")
        self.run_splice("answer", "people", "Ana; Leo")
        b = self.brief()
        self.assertEqual((b["schema"], b["kind"]), (1, "splice87/production-brief"))
        self.assertEqual(b["answers"]["what"]["value"], "a birthday film")
        md = (self.proj / "editing" / "brief.md").read_text()
        for heading in ("# Creative brief: Summer Film", "- **One-sentence story:**", "## Must-have moments",
                        "## Avoid", "## Music direction", "## Look and sound", "## Deliverables", "## Constraints",
                        "**Approved:** no"):
            self.assertIn(heading, md)
        self.assertIn("(default)", md)
        self.run_splice("answer", "events", "the cake")
        self.assertIn("- the cake", (self.proj / "editing" / "brief.md").read_text())     # regenerated
        plan = self.proj / "plan.json"
        plan.write_text(json.dumps({"video": [{"src": "a.mov", "t0": 0, "t1": 2, "people": ["Ana"],
                                               "experience": "the-cake"}]}))
        p = subprocess.run([sys.executable, str(SKILL / "scripts" / "brief_check.py"), "check", "--brief",
                            str(self.proj / "editing" / "brief.json"), "--plan", str(plan), "--json"],
                           capture_output=True, text=True, env=self.env)
        codes = {f["code"] for f in json.loads(p.stdout)["findings"]}
        self.assertIn("protagonist-missing", codes)          # Leo, from the director's own answer
        self.assertNotIn("experience-missing", codes)
        b["schema"] = 99
        (self.proj / "editing" / "brief.json").write_text(json.dumps(b))
        p = subprocess.run([sys.executable, str(SCRIPT), "start", "--project", str(self.proj)],
                           capture_output=True, text=True, env=self.env)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("newer", p.stdout + p.stderr)

    def test_autopilot_uses_discovered_material_without_asking(self):
        self.media()
        self.run_splice("start", "--mode", "autopilot", "our", "trip")
        self.run_splice("skip", "exclusions")
        b = self.brief()
        self.assertTrue(b["complete"])
        self.assertNotIn("sources", b["answers"])
        self.assertIn("footage/", splice.effective(b, "sources")[0])
        self.assertEqual(splice.effective(b, "sources")[1], "discovered")


class Modes(unittest.TestCase):
    def test_every_mode_keeps_the_same_safety_gates(self):
        for mode in splice.MODES:
            g = splice.gates(mode)
            self.assertEqual(g["safety"], list(splice.SAFETY_GATES), mode)
            self.assertIn("the final film", g["approvals"], mode)
            doc = splice.new_brief("/tmp/x", mode)
            self.assertIn("exclusions", [q["key"] for q in splice.asked(doc)], mode)   # privacy asked in every mode
        joined = " ".join(splice.SAFETY_GATES)
        for word in ("read-only", "storage", "lease", "factual integrity", "privacy", "QA", "deleted"):
            self.assertIn(word, joined)
        depth = [len(splice.asked(splice.new_brief("/tmp/x", m))) for m in splice.MODES]
        self.assertTrue(depth[0] < depth[1] < depth[2], depth)
        self.assertEqual(splice.gates("director")["approvals"],
                         ["the creative direction", "the rough cut", "the final film"])

    def test_brief_markdown_lists_the_safety_gates_in_every_mode(self):
        for mode in splice.MODES:
            doc = splice.new_brief("/tmp/x", mode)
            splice.derive(doc)
            md = splice.render_md(doc)
            for gate in splice.SAFETY_GATES:
                self.assertIn(gate, md, mode)


class StatusResume(Base):
    def test_status_without_a_production(self):
        out = self.run_splice("status")
        self.assertIn("No production", out)
        self.assertIn("splice.py start", out)
        self.assertEqual(json.loads(self.run_splice("status", "--json"))["production"], None)

    def test_status_dashboard_has_one_next_action(self):
        self.run_splice("start", "a", "trip")
        out = self.run_splice("status")
        self.assertEqual(sum(line.startswith("Next:") for line in out.splitlines()), 1)
        self.assertIn("open decisions: brief question", out)
        d = json.loads(self.run_splice("status", "--json"))
        for key in ("production", "lifecycle", "phases", "exports", "decisions", "resources", "blockers", "next"):
            self.assertIn(key, d)
        self.assertIn("brief", d["next"])

    def test_resume_skips_completed_phases(self):
        self.run_splice("start", "--mode", "autopilot", "a", "trip")
        self.run_splice("skip", "sources")
        self.run_splice("skip", "exclusions")
        (self.proj / ".film-editor" / "analysis").mkdir(parents=True)
        (self.proj / ".film-editor" / "analysis" / "catalogue.md").write_text("| clip |\n")
        (self.proj / "editing" / "paper-edit.md").write_text("# Paper edit\n")
        (self.proj / "exports").mkdir()
        (self.proj / "exports" / "Summer rough v01.mp4").write_bytes(b"0")
        out = self.run_splice("resume")
        self.assertIn("Already done, not repeated", out)
        self.assertIn("Discovery and analysis (.film-editor/analysis/catalogue.md)", out)
        self.assertIn("Story plan (paper edit) (editing/paper-edit.md)", out)
        self.assertIn("Creative direction: no record, but later work exists, so it is not redone", out)
        nxt = [line for line in out.splitlines() if line.startswith("Next:")][0]
        self.assertIn("session.py startup", nxt)
        self.assertNotIn("analyze_footage", nxt)
        self.assertIn("Summer rough v01.mp4", self.run_splice("status"))

    def test_task_ledger_counts_as_evidence(self):
        self.run_splice("start", "--mode", "autopilot", "a", "trip")
        self.run_splice("skip", "sources")
        self.run_splice("skip", "exclusions")
        (self.proj / ".film-editor").mkdir()
        (self.proj / ".film-editor" / "tasks.json").write_text(json.dumps(
            {"tasks": {"discovery": {"id": "discovery", "status": "done"}}}))
        out = self.run_splice("resume")
        self.assertIn("task ledger: discovery done", out)
        self.assertIn("creative_direction.py init", [line for line in out.splitlines() if line.startswith("Next:")][0])

    def test_a_lease_held_elsewhere_is_the_blocker_and_the_next_action(self):
        import session
        self.run_splice("start", "a", "trip")
        started = session.proc(os.getpid())[1]
        (self.data / "premiere-lease.json").write_text(json.dumps(
            {"holder": {"harness": "codex", "pid": os.getpid(), "pid_started": started}, "generation": 1}))
        out = self.run_splice("status")
        self.assertIn("BLOCKED: Premiere is held by another session", out)
        self.assertIn("Next: Premiere is held", out)
        rep = json.loads(self.run_splice("doctor", "--json", project=False))
        self.assertEqual(rep["adobe"]["premiere"]["lease"], "held")
        self.assertTrue(rep["blockers"])


class Doctor(Base):
    def test_doctor_without_adobe_or_browser(self):
        rep = json.loads(self.run_splice("doctor", "--json", project=False))
        for key in ("skill", "host", "tools", "adobe", "backends", "storage", "missing", "blockers"):
            self.assertIn(key, rep)
        self.assertFalse(rep["adobe"]["premiere"]["installed"])
        self.assertEqual(rep["adobe"]["premiere"]["lease"], "free")
        self.assertFalse(rep["backends"]["web_render"]["ok"])
        meanings = {m["what"]: m["meaning"] for m in rep["missing"]}
        self.assertIn("not cut a timeline", meanings["premiere"])
        self.assertIn("web_render", meanings)
        st = rep["storage"]
        self.assertEqual(st["roots"], [])
        self.assertEqual(st["proposal"]["kind"], "internal")     # no external volume in the fake /Volumes
        self.assertGreater(st["render_need_gib"], 0)
        self.assertEqual(rep["skill"]["version"], splice.install_report()["version"])
        out = self.run_splice("doctor", project=False)
        self.assertIn("without Premiere I can plan", out)
        self.assertIn("proposal: keep productions in", out)


if __name__ == "__main__":
    ENV.apply()
    try:
        unittest.main(verbosity=1)
    finally:
        ENV.restore()
