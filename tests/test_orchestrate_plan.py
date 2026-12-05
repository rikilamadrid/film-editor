#!/usr/bin/env python3
"""Orchestration planning: specialists, model tier, effort, order, concurrency, deduplication. Pure planning on
synthetic tasks and workstations; nothing is spawned.

    python3 tests/test_orchestrate_plan.py
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
import orchestrate_plan as op  # noqa: E402

CALM = dict(pressure=1, swap_gb=0.0, cpus=10, observed=True)


def task(id_, **kw):
    return dict(id=id_, title=id_, **kw)


class Routing(unittest.TestCase):
    def a(self, t, ws=CALM):
        return op.plan([t], ws)["assignments"][t["id"]]

    def test_routine_work_is_the_routine_tier_at_medium(self):
        x = self.a(task("t", kind="implement", files=2))
        self.assertEqual((x["tier"], x["model"], x["effort"], x["strategy"]), ("routine", "sonnet", "medium", "subagent"))

    def test_only_genuinely_complex_work_gets_the_complex_tier(self):
        self.assertEqual(self.a(task("t", kind="implement", files=5, novel=True))["tier"], "complex")
        self.assertEqual(self.a(task("t", kind="implement", files=1, novel=True))["tier"], "routine")
        self.assertEqual(self.a(task("t", kind="review", files=6))["tier"], "routine", "size alone is not complexity")
        self.assertEqual(self.a(task("t", kind="implement", deep_reasoning=True))["tier"], "complex")
        self.assertEqual(self.a(task("t", kind="implement", files=5, risk=True))["effort"], "medium", "never above medium by inference")

    def test_mechanical_work_is_low_effort(self):
        x = self.a(task("t", kind="mechanical"))
        self.assertEqual((x["tier"], x["effort"]), ("mechanical", "low"))

    def test_premiere_work_is_inline_for_the_orchestrator_and_never_delegated(self):
        for t in (task("p", kind="premiere"), task("q", kind="implement", needs_premiere=True)):
            x = self.a(t)
            self.assertEqual((x["strategy"], x["model"]), ("inline", "orchestrator"))

    def test_small_tasks_run_in_place(self):
        self.assertEqual(self.a(task("t", kind="docs", tokens=800))["strategy"], "inline")
        self.assertEqual(self.a(task("t", kind="docs", tokens=60000))["strategy"], "subagent")

    def test_delegated_workers_get_a_bounded_context(self):
        c = self.a(task("t", kind="research"))["context"]
        self.assertEqual((c["files_max"], c["paste_logs"]), (8, False))


class Concurrency(unittest.TestCase):
    def n(self, **ws):
        return op.concurrency(dict(CALM, **ws), op.policy_with())

    def test_three_workers_on_a_calm_workstation(self):
        self.assertEqual(self.n()[0], 3)

    def test_the_workstation_shrinks_it(self):
        self.assertEqual(self.n(pressure=2)[0], 2)
        self.assertEqual(self.n(pressure=4)[0], 0)
        self.assertEqual(self.n(swap_gb=5.0)[0], 0)
        self.assertEqual(self.n(cpus=4)[0], 2)
        self.assertEqual(self.n(observed=False, pressure=None)[0], 1)

    def test_no_workers_means_everything_runs_in_place_and_says_why(self):
        got = op.plan([task("a", kind="research")], dict(CALM, pressure=4))
        self.assertEqual(got["assignments"]["a"]["strategy"], "inline")
        self.assertIn("cannot carry a worker", got["assignments"]["a"]["why"])

    def test_batches_never_exceed_the_limit(self):
        tasks = [task(f"t{i}", kind="research") for i in range(7)]
        got = op.plan(tasks, CALM)
        self.assertTrue(all(len(b) <= 3 for w in got["waves"] for b in w["delegated_batches"]))
        self.assertEqual(sum(len(b) for w in got["waves"] for b in w["delegated_batches"]), 7)


class Order(unittest.TestCase):
    def test_dependencies_make_waves_and_cycles_are_refused(self):
        got = op.plan([task("a", kind="research"), task("b", kind="implement", depends_on=["a"]),
                       task("c", kind="test", depends_on=["b"])], CALM)
        flat = [[i for b in w["delegated_batches"] for i in b] + w["inline_first"] for w in got["waves"]]
        self.assertEqual(flat, [["a"], ["b"], ["c"]])
        with self.assertRaisesRegex(op.PlanError, "cycle"):
            op.plan([task("a", depends_on=["b"]), task("b", depends_on=["a"])], CALM)
        with self.assertRaisesRegex(op.PlanError, "not in the plan"):
            op.plan([task("a", depends_on=["zzz"])], CALM)


class NoDuplicatedWork(unittest.TestCase):
    def test_same_key_is_one_task_and_current_outputs_are_skipped(self):
        got = op.plan([task("a", key="survey"), task("b", key="survey"),
                       task("c", output="x.json", inputs_hash="h1", output_hash="h1"),
                       task("d", output="y.json", inputs_hash="h2", output_hash="old", depends_on=["c"])], CALM)
        self.assertEqual(sorted(s["id"] for s in got["skipped"]), ["b", "c"])
        self.assertEqual(sorted(got["assignments"]), ["a", "d"], "a skipped dependency is satisfied, not missing")

    def test_waiting_never_polls(self):
        w = op.plan([task("a")], CALM)["waiting"]
        self.assertFalse(w["poll"])
        self.assertGreaterEqual(w["heartbeat_seconds"], 1200)


class Cli(unittest.TestCase):
    def test_plan_and_limits_and_errors(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "t.json"
            f.write_text(json.dumps([task("a", kind="research")]))
            run = lambda *a: subprocess.run([sys.executable, str(HERE.parent / "scripts/orchestrate_plan.py"), *a], capture_output=True, text=True)  # noqa: E731
            r = run("plan", str(f), "--json")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("a", json.loads(r.stdout)["assignments"])
            self.assertEqual(run("limits").returncode, 0)
            f.write_text(json.dumps([task("a", depends_on=["a"])]))
            self.assertEqual(run("plan", str(f)).returncode, 2)


class Dispatch(unittest.TestCase):
    TASKS = [task("r1", kind="research", tokens=9000), task("r2", kind="research", tokens=9000),
             task("impl", kind="implement", depends_on=["r1", "r2"], tokens=9000),
             task("pp", kind="premiere", needs_premiere=True, depends_on=["impl"])]
    WS = dict(cpus=8, pressure=1, swap_used_mb=0, observed=True)

    def make(self, host):
        return op.dispatch([dict(t) for t in self.TASKS], host=host, ws=None)

    def test_a_claude_code_host_delegates_through_the_agent_tool_with_bounded_prompts(self):
        st = self.make("claude-code")
        self.assertEqual(st["host_call"]["mechanism"], "Agent tool")
        r1 = st["items"]["r1"]
        if r1["mode"] == "delegate":
            self.assertIn("Do not touch Premiere", r1["prompt"])
        self.assertEqual(st["items"]["pp"]["mode"], "inline", "Premiere work is never delegated")

    def test_no_host_means_everything_sequential_in_dependency_order_one_at_a_time(self):
        st = self.make("none")
        self.assertEqual(st["max_concurrent"], 1)
        self.assertTrue(st["fallback"])
        self.assertTrue(all(i["mode"] == "inline" for i in st["items"].values()))
        order = []
        while True:
            nxt = op.runnable(st)
            if not nxt:
                break
            self.assertEqual(len(nxt), 1)
            order.append(nxt[0])
            op.mark(st, nxt[0], "running")
            op.mark(st, nxt[0], "done")
        self.assertEqual(order[-2:], ["impl", "pp"])
        self.assertTrue(op.status(st)["complete"])

    def test_a_failed_dependency_blocks_its_dependants_and_nothing_else_starts_them(self):
        st = self.make("none")
        op.mark(st, "r1", "failed")
        self.assertNotIn("impl", op.runnable(st))
        self.assertIn("impl", op.status(st)["blocked"])

    def test_illegal_transitions_are_refused(self):
        st = self.make("none")
        op.mark(st, "r1", "done")
        with self.assertRaises(op.PlanError):
            op.mark(st, "r1", "running")

    def test_host_detection_from_the_environment(self):
        self.assertEqual(op.detect_host({"CLAUDECODE": "1"}), "claude-code")
        self.assertEqual(op.detect_host({"CODEX_HOME": "/x"}), "codex")
        self.assertEqual(op.detect_host({}), "none")

    def test_the_cli_round_trip_writes_a_state_file_status_reads(self):
        with tempfile.TemporaryDirectory() as d:
            f, state = Path(d) / "t.json", Path(d) / "s.json"
            f.write_text(json.dumps(self.TASKS))
            run = lambda *a: subprocess.run([sys.executable, str(HERE.parent / "scripts/orchestrate_plan.py"), *a], capture_output=True, text=True)  # noqa: E731
            r = run("dispatch", str(f), "--state", str(state), "--host", "none")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(json.loads(r.stdout)["schema"], "orchestration/1")
            nxt = json.loads(run("next", "--state", str(state)).stdout)
            self.assertEqual(len(nxt), 1)
            self.assertEqual(run("done", "--state", str(state), nxt[0]["id"], "--summary", "ok").returncode, 0)
            self.assertEqual(json.loads(run("status", "--state", str(state)).stdout)["counts"]["done"], 1)


if __name__ == "__main__":
    unittest.main()
