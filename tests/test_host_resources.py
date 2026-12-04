#!/usr/bin/env python3
"""Host-resource safety for native builds, entirely synthetic: the memory gate's policy, bounded batches, verified
checkpoints, pause and resume. Samples come from files; the connector is the fake MCP server. No Adobe application
is read, launched or touched.

    python3 tests/test_host_resources.py
"""
import json
import os
import sys
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(HERE))
import host_memory as hm  # noqa: E402
import test_build_resume as tb  # noqa: E402
from test_build_resume import setUpModule, tearDownModule  # noqa: E402,F401  (module environment)

PHYS = 64 * 1024                      # a 64 GB host, in MB


def sample(app_gb=4, pressure=1, swap_gb=0.0, **extra):
    return dict(pressure=pressure, swap_used_mb=swap_gb * 1024, swap_total_mb=8192, physical_mb=PHYS,
                apps={"Adobe Premiere Pro": app_gb * 1024}, **extra)


class Feed:
    """A sampler returning the given samples in order, the last one repeating."""

    def __init__(self, *rows):
        self.rows, self.i = list(rows), 0

    def __call__(self):
        row = self.rows[min(self.i, len(self.rows) - 1)]
        self.i += 1
        return dict(row, t=float(self.i))


class Parsing(unittest.TestCase):
    def test_swapusage(self):
        self.assertEqual(hm.parse_swapusage("total = 4096.00M  used = 1500.25M  free = 2595.75M  (encrypted)"),
                         (4096.0, 1500.25))
        self.assertEqual(hm.parse_swapusage("total = 2.00G  used = 0.50G"), (2048.0, 512.0))
        self.assertEqual(hm.parse_swapusage(""), (None, None))

    def test_process_table_sums_helpers_per_application(self):
        text = ("  2097152 /Applications/Adobe Premiere Pro 2026/Adobe Premiere Pro 2026.app/Contents/MacOS/Adobe Premiere Pro\n"
                "  1048576 /Applications/Adobe Premiere Pro 2026/Adobe Premiere Pro 2026.app/Contents/Frameworks/Adobe Premiere Pro Helper\n"
                "   512000 /usr/bin/other\n bad line\n")
        got = hm.parse_ps(text)
        self.assertEqual(list(got), ["Adobe Premiere Pro"])
        self.assertAlmostEqual(got["Adobe Premiere Pro"], 3072.0)

    def test_an_unreadable_host_is_unknown_not_zero(self):
        s = hm.sample_host(run=lambda cmd, timeout=5: "")
        self.assertIsNone(s["pressure"])
        self.assertIsNone(s["swap_used_mb"])
        self.assertEqual(s["apps"], {})


class GatePolicy(unittest.TestCase):
    def gate(self, *rows, **policy):
        return hm.MemoryGate(hm.Policy(**policy), Feed(*rows))

    def test_a_healthy_host_passes(self):
        v = self.gate(sample()).observe(0)
        self.assertEqual((v.level, v.reasons), ("ok", []))

    def test_critical_pressure_stops_even_with_a_small_footprint(self):
        v = self.gate(sample(app_gb=2, pressure=4)).observe(0)
        self.assertEqual(v.level, "stop")
        self.assertIn("critical", v.reasons[0])

    def test_warning_pressure_warns_but_does_not_stop(self):
        v = self.gate(sample(pressure=2)).observe(0)
        self.assertEqual(v.level, "warn")
        self.assertTrue(v.ok)

    def test_swap_ceiling_and_swap_growth_both_stop(self):
        self.assertEqual(self.gate(sample(swap_gb=5)).observe(0).level, "stop")
        g = self.gate(sample(swap_gb=0.5), sample(swap_gb=3.0))
        self.assertTrue(g.observe(0).ok)
        v = g.observe(10)
        self.assertEqual(v.level, "stop")
        self.assertIn("grew", v.reasons[0])

    def test_footprint_ceiling_is_a_fraction_of_physical_memory(self):
        g = self.gate(sample(app_gb=30), sample(app_gb=37))
        self.assertEqual(g.observe(0).level, "warn")                 # 0.35 * 64 GB = 22.4 GB
        v = g.observe(5)                                             # 0.55 * 64 GB = 35.2 GB
        self.assertEqual(v.level, "stop")
        self.assertIn("resident size", v.reasons[0])

    def test_growth_per_operation_stops_before_any_ceiling_and_projects_the_ceiling(self):
        g = self.gate(sample(app_gb=2), sample(app_gb=3), sample(app_gb=4), growth_mb_per_op=1000)
        g.observe(0)
        v = g.observe(1)
        self.assertEqual(v.level, "stop")                            # 1024 MB per operation >= 1000
        slow = self.gate(sample(app_gb=2), sample(app_gb=3), growth_mb_per_op=None)
        slow.observe(0)
        v = slow.observe(100)
        self.assertEqual(v.level, "ok")
        self.assertGreater(v.trend["ops_to_ceiling"], 0)

    def test_an_unreadable_signal_warns_instead_of_passing_silently(self):
        v = self.gate(dict(pressure=None, swap_used_mb=None, physical_mb=PHYS, apps={})).observe(0)
        self.assertEqual(v.level, "warn")
        self.assertEqual(len(v.reasons), 2)

    def test_recycle_needs_authorization_lease_project_and_a_saved_verified_checkpoint(self):
        good = {"verified": True, "saved": True}
        self.assertEqual(hm.recycle_blockers(True, True, True, good), [])
        self.assertEqual(len(hm.recycle_blockers(False, False, False, None)), 4)
        self.assertIn("not saved", hm.recycle_blockers(True, True, True, {"verified": True, "saved": False})[0])
        self.assertIn("not verified", hm.recycle_blockers(True, True, True, {"verified": False, "saved": True})[0])


class NativeBuildPauses(tb.Base):
    def feed(self, *rows):
        path = self.tmp / f"memory{len(list(self.tmp.glob('memory*.jsonl')))}.jsonl"
        path.write_text("".join(json.dumps(r) + "\n" for r in rows))
        return {"FILM_EDITOR_MEMORY_SAMPLES": str(path)}

    def clean(self):
        rc, out, err = self.build()
        self.assertEqual(rc, 0, out + err)
        return self.timeline("Test v01")

    def events(self, kind, name="Test v01"):
        return [r for r in self.journal(name) if r["ev"] == kind]

    def test_growing_footprint_pauses_the_build_and_resume_finishes_it_on_a_healthy_host(self):
        want = self.clean()
        self.tearDown()
        self.setUp()
        rising = [sample(app_gb=gb) for gb in (4, 12, 20, 28, 36, 44)]
        rc, out, err = self.build("--checkpoint-every", "3", **self.feed(*rising))
        self.assertEqual(rc, 8, out + err)
        self.assertIn("paused (memory)", err)
        self.assertIn("--resume", err)
        self.assertEqual(self.events("pause")[-1]["reason"], "memory")
        self.assertTrue(self.events("memory"), "the trend is on the journal")
        sent = len(self.mutations())
        self.assertLess(sent, self.fake()["mutations"] + 1)
        rc, out, err = self.build("--resume", **self.feed(sample()))
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.timeline("Test v01"), want, "no duplicate and no missing clip after the resume")
        names = [v["name"] for v in self.fake()["items"].values() if v["type"] != "sequence"]
        self.assertEqual(len(names), len(set(names)), names)

    def test_pressure_at_the_start_sends_no_import_and_no_placement(self):
        rc, out, err = self.build(**self.feed(sample(pressure=4)))
        self.assertEqual(rc, 8, out + err)
        names = [r["name"] for r in self.mutations()]
        self.assertNotIn("import_media", names)
        self.assertNotIn("overwrite_clip", names)

    def test_a_host_that_is_still_unsafe_pauses_the_resume_again_without_sending_work(self):
        rc, *_ = self.build(**self.feed(sample(), sample(pressure=4)))
        self.assertEqual(rc, 8)
        rc, out, err = self.build("--resume", **self.feed(sample(swap_gb=6)))
        self.assertEqual(rc, 8, out + err)
        self.assertEqual([r["name"] for r in self.mutations() if r["name"] not in ("create_bin", "set_active_sequence")], [],
                         "a resume on an unsafe host must send no native work")

    def test_bounded_batches_checkpoint_verified_and_converge_to_the_same_timeline(self):
        want = self.clean()
        self.tearDown()
        self.setUp()
        runs, rc = 0, 8
        extra = ()
        while rc == 8 and runs < 30:
            runs += 1
            rc, out, err = self.build("--max-ops", "6", "--checkpoint-every", "4", *extra)
            extra = ("--resume",)
            if rc == 8:
                self.assertIn("paused (operation bound)", err)
        self.assertEqual(rc, 0, out + err)
        self.assertGreater(runs, 2, "the bound must have split the build into several batches")
        self.assertEqual(self.timeline("Test v01"), want)
        names = [v["name"] for v in self.fake()["items"].values() if v["type"] != "sequence"]
        self.assertEqual(len(names), len(set(names)), names)
        cps = self.events("checkpoint")
        self.assertTrue(cps)
        self.assertTrue(all(c["verified"] for c in cps))
        self.assertEqual([c["placed"] for c in cps], sorted(c["placed"] for c in cps), "checkpoints only advance")

    def test_checkpoints_save_only_when_the_run_may_save(self):
        rc, out, err = self.build("--max-ops", "14", "--checkpoint-every", "3")
        self.assertEqual(rc, 8, out + err)
        self.assertFalse([c for c in self.events("checkpoint") if c["saved"]])
        self.assertNotIn("save_project", [r["name"] for r in self.mutations()])
        self.tearDown()
        self.setUp()
        rc, out, err = self.build("--max-ops", "14", "--checkpoint-every", "3", "--save")
        self.assertEqual(rc, 8, out + err)
        self.assertTrue(self.events("checkpoint")[-1]["saved"])
        self.assertIn("save_project", [r["name"] for r in self.mutations()])

    def test_a_timeline_older_than_the_last_checkpoint_stops_the_resume(self):
        rc, out, err = self.build("--max-ops", "16", "--checkpoint-every", "4")
        self.assertEqual(rc, 8, out + err)
        cp = self.events("checkpoint")[-1]
        self.assertTrue(cp["clipIds"])
        state = self.fake()
        seq = next(q for q in state["sequences"] if q["name"] == "Test v01")
        seq["clips"] = [c for c in seq["clips"] if c["clipId"] != cp["clipIds"][0]]      # Premiere reopened older state
        self.state.write_text(json.dumps(state))
        before = self.timeline("Test v01")
        rc, out, err = self.build("--resume")
        self.assertEqual(rc, 2, out + err)
        self.assertIn("checkpoint mismatch", err)
        self.assertEqual(self.timeline("Test v01"), before, "a mismatch leaves the timeline as it was")
        self.assertFalse([r for r in self.mutations() if r["name"] in ("overwrite_clip", "remove_clip", "unlink_clip")])
        self.assertIn("build a new version", err)

    def test_a_failed_checkpoint_readback_stops_with_the_readback_exit_code(self):
        rc, out, err = self.build("--max-ops", "16", "--checkpoint-every", "4")
        self.assertEqual(rc, 8)
        state = self.fake()
        seq = next(q for q in state["sequences"] if q["name"] == "Test v01")
        cp = self.events("checkpoint")[-1]
        victim = next(c for c in seq["clips"] if str(c["clipId"]) == cp["clipIds"][0])
        victim["end"] = victim["end"] - 1                                           # a shortened end, found by readback
        self.state.write_text(json.dumps(state))
        rc, out, err = self.build("--resume", "--checkpoint-every", "1")
        self.assertIn(rc, (2, 6), out + err)
        self.assertNotEqual(rc, 0)



class Durability(tb.Base):
    """A production build saves and verifies at bounded intervals whether or not --save was given."""

    def prod(self, *extra, **env):
        return self.build("--force-production", *extra, **env)

    def cps(self):
        return [r for r in self.journal("Test v01") if r["ev"] == "checkpoint"]

    def test_a_production_build_saves_at_every_checkpoint_without_save(self):
        rc, out, err = self.prod("--checkpoint-every", "6")
        self.assertEqual(rc, 0, out + err)
        cps = self.cps()
        self.assertGreater(len(cps), 2)
        self.assertEqual(cps[0]["placed"], 0, "the imports are saved before the first placement")
        self.assertTrue(all(c["saved"] and c["save"]["bytes"] > 0 for c in cps), cps)
        self.assertEqual(self.fake()["saves"], len(cps) + 1, "one save per checkpoint plus the final one")
        self.assertTrue(report(out)["saved"])
        self.assertEqual(report(out)["last_verified_save"]["path"], str(self.project / "Sandbox.prproj"))

    def test_a_disposable_build_needs_its_marker_and_then_saves_only_on_request(self):
        rc, out, err = self.build("--disposable", "--checkpoint-every", "10")
        self.assertEqual(rc, 1, out + err)
        self.assertIn("DISPOSABLE", err)
        (self.project / ".film-editor").mkdir(exist_ok=True)
        (self.project / ".film-editor" / "DISPOSABLE").write_text("")
        rc, out, err = self.build("--disposable", "--checkpoint-every", "10")
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.fake().get("saves", 0), 0)

    def test_production_refuses_to_run_unbounded_between_saves(self):
        for bad in ("0", "500"):
            rc, out, err = self.prod("--checkpoint-every", bad)
            self.assertEqual(rc, 1, out + err)
            self.assertIn("at least every 200", err)
        self.assertEqual(self.requests(), [])

    def test_a_save_that_did_not_reach_the_disk_stops_the_build(self):
        stale = self.project / "Sandbox.prproj"
        stale.write_text("old")
        os.utime(stale, (time.time() - 3600, time.time() - 3600))
        rc, out, err = self.prod("--checkpoint-every", "10", FAKE_SAVE_NOOP="1")
        self.assertIn(rc, (2, 6), out + err)
        self.assertIn("not written by the save", err)
        self.assertFalse([r for r in self.mutations() if r["name"] == "overwrite_clip"],
                         "the first save is verified before anything is placed")

    def test_an_empty_project_file_after_a_save_stops_the_build(self):
        rc, out, err = self.prod("--checkpoint-every", "10", FAKE_SAVE_EMPTY="1")
        self.assertEqual(rc, 2, out + err)
        self.assertIn("is empty", err)

    def test_a_journal_that_disagrees_with_the_run_stops_the_build(self):
        import native_build as nb
        j = nb.Journal(self.tmp / "j.jsonl")
        j.intent("k")
        b = nb.Builder(None, {}, 30.0, [], [], tb.argparse.Namespace(), journal=j)
        b.check_journal_on_disk()
        with open(j.path, "a") as f:
            f.write(json.dumps({"ev": "done", "key": "other"}) + "\n")        # another writer
        with self.assertRaises(nb.BuildError) as cm:
            b.check_journal_on_disk()
        self.assertIn("does not match", str(cm.exception))


def report(out):
    return json.loads(out[out.index("\n{\n") + 1:])


class Repair(tb.Base):
    """One damaged or missing placed item is repaired in place; nothing else is touched, and nothing foreign is overwritten."""

    def setUp(self):
        super().setUp()
        rc, out, err = self.build()
        self.assertEqual(rc, 0, out + err)
        self.want = self.timeline("Test v01")

    def edit(self, fn):
        state = self.fake()
        seq = next(q for q in state["sequences"] if q["name"] == "Test v01")
        fn(seq)
        self.state.write_text(json.dumps(state))

    def clip(self, seq, name, kind="video"):
        return next(c for c in seq["clips"] if c["name"] == name and c["trackType"] == kind)

    def test_a_missing_item_is_repaired_without_a_new_version_or_a_rebuild(self):
        self.edit(lambda seq: seq["clips"].remove(self.clip(seq, "B002.mov")))
        rc, out, err = self.build("--resume")
        self.assertEqual(rc, 2, "without --repair a vanished journaled clip still stops the resume: " + out + err)
        rc, out, err = self.build("--resume", "--repair")
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.timeline("Test v01"), self.want)
        self.assertEqual(len([r for r in self.mutations() if r["name"] == "overwrite_clip"]), 1,
                         "exactly the damaged item is placed again")
        self.assertEqual([r["item"] for r in report(out)["repaired"]], ["b"])

    def test_a_shortened_clip_is_replaced_and_its_neighbours_stay_byte_identical(self):
        def shorten(seq):
            self.clip(seq, "A001.mov")["end"] -= 1
        self.edit(shorten)
        before = {c["clipId"]: dict(c) for c in self.fake()["sequences"][0]["clips"] if c["name"] != "A001.mov"}
        rc, out, err = self.build("--resume", "--repair")
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.timeline("Test v01"), self.want)
        after = {c["clipId"]: c for c in self.fake()["sequences"][0]["clips"]}
        for cid, c in before.items():
            if c["trackType"] == "video" or c["name"] != "song.wav":
                self.assertEqual(after[cid], c, "an unrelated clip changed")

    def test_a_slot_taken_by_another_edit_is_refused_and_nothing_is_overwritten(self):
        def swap(seq):
            gone = self.clip(seq, "B002.mov")
            seq["clips"].remove(gone)
            seq["clips"].append(dict(gone, clipId="hand-edit", name="g9.png", projectItemId="n99"))
        self.edit(swap)
        snapshot = self.fake()["sequences"][0]["clips"]
        rc, out, err = self.build("--resume", "--repair")
        self.assertIn(rc, (2, 6), out + err)
        self.assertIn("did not place", err)
        self.assertEqual(self.fake()["sequences"][0]["clips"], snapshot)
        self.assertEqual([r for r in self.mutations() if r["name"] in ("overwrite_clip", "remove_clip")], [])

    def test_repair_needs_resume(self):
        rc, out, err = self.build("--repair", name="Other v01")
        self.assertEqual(rc, 1, out + err)
        self.assertIn("--resume", err)

    def test_an_unrelated_foreign_clip_survives_a_repair(self):
        def extra(seq):
            seq["clips"].append({"clipId": "foreign", "name": "keep-me.mov", "trackType": "video", "trackIndex": 3,
                                 "start": 0.0, "end": 1.0, "sourceIn": 0.0, "projectItemId": "n77"})
            seq["videoTracks"] = max(seq["videoTracks"], 4)
            seq["clips"].remove(self.clip(seq, "B002.mov"))
        self.edit(extra)
        rc, out, err = self.build("--resume", "--repair")
        self.assertIn(rc, (0, 6), out + err)       # the final count check may flag the extra clip; it must still be there
        self.assertIn("foreign", [c["clipId"] for c in self.fake()["sequences"][0]["clips"]])


def report(out):
    return json.loads(out[out.index("\n{\n") + 1:])


class ProgressReporting(tb.Base):
    def test_updates_are_rate_limited_but_phase_changes_and_blockers_always_print(self):
        import io
        import native_build as nb
        now = [0.0]
        out = io.StringIO()
        p = nb.Progress(None, 100, every=30, stream=out, clock=lambda: now[0])
        host = {"sample": {"pressure": 2, "swap_used_mb": 1536}, "swap_growth_gb": 0.5}
        save = {"ops": 40, "placed": 12, "t": "t"}
        for i in range(1, 60):
            now[0] += 1
            p.update(done=i, ops=i * 3, last_save=save, host=host)
        self.assertEqual(len(out.getvalue().splitlines()), 2, out.getvalue())           # first, then one at 30 s
        p.update(phase="final readback", done=59)
        p.update(done=60, blocker="memory: swap grew 2.1 GB")
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 4)
        self.assertIn("final readback 59/100", lines[2])
        self.assertIn("BLOCKED: memory: swap grew", lines[3])
        for want in ("save @12 items", "/min", "pressure 2", "swap 1.5 GB", "(+0.5)"):
            self.assertIn(want, lines[1])

    def test_a_paused_build_leaves_a_progress_record_a_harness_can_poll(self):
        rows = [sample(app_gb=4), sample(app_gb=4), sample(app_gb=4, swap_gb=0.5), sample(pressure=4, swap_gb=3.0)]
        path = self.tmp / "m.jsonl"
        path.write_text("".join(json.dumps(r) + "\n" for r in rows))
        rc, out, err = self.build("--checkpoint-every", "4", FILM_EDITOR_MEMORY_SAMPLES=str(path))
        self.assertEqual(rc, 8, out + err)
        rec = json.loads((self.project / ".film-editor" / "builds" / "Test v01.progress.json").read_text())
        self.assertIn("critical", rec["blocker"])
        self.assertEqual(rec["items_total"], 6)
        self.assertEqual(rec["memory_pressure"], 4)
        self.assertAlmostEqual(rec["swap_growth_gb"], 3.0, delta=0.6)
        self.assertIn("BLOCKED", err)
        self.assertLess(len([l for l in err.splitlines() if l.startswith("[build]")]), 12, "output stays concise")


if __name__ == "__main__":
    unittest.main()
