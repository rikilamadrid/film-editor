"""Volume automation boundary and resume tests, with no Premiere connection."""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import native_build as nb  # noqa: E402


class VolumeHost:
    def __init__(self, start=12, end=16, interrupt_after=None):
        self.start, self.end = start, end
        self.interrupt_after = interrupt_after
        self.calls, self.keys = [], []
        self.gain = 0

    def call_json(self, tool, **args):
        self.calls.append((tool, args))
        if tool == "get_active_sequence":
            return {"fps": 30}
        if tool == "get_clip_volume":
            return {"keyframes": self.keys.copy()} if self.keys else {"volumeDb": self.gain}
        if tool != "set_clip_volume":
            raise AssertionError(f"unexpected volume operation {tool}")
        db = args["volumeDb"]
        if "time" in args:
            time = args["time"]
            if not self.start <= time < self.end:
                raise AssertionError(f"unsafe key time {time} outside {self.start}–{self.end}")
            self.keys.append({"time": round(time, 4), "value": round(db, 4)})
            if len(self.keys) == self.interrupt_after:
                self.interrupt_after = None
                raise nb.prc.ClientError("fake host stopped answering after a key write", 4)
            return {"keyframes": self.keys.copy()}
        if self.keys:
            raise AssertionError("untimed write would create a key at the playhead")
        self.gain = db
        return {"volumeDb": db}


class PlacedAudioBuilder(nb.Builder):
    def place(self, key, kind, item, track):
        return {"clipId": "clip-1", "actual_clip": {
            "start": round(self.s.start, 4), "end": round(self.s.end, 4), "clipId": "clip-1",
        }}


class NativeFades(unittest.TestCase):
    def apply(self, host, journal=None, resume=False, **audio):
        builder = PlacedAudioBuilder(host, {}, 30, [], [], SimpleNamespace(limiter_ceiling=None, resume=resume),
                                     journal=journal)
        item = {"src": "sound.wav", "t0": 12, "t1": 16, **audio}
        builder.place_audio("audio:0", item, 0)
        return builder.j

    def assert_curve(self, host, expected):
        writes = [args for tool, args in host.calls if tool == "set_clip_volume"]
        times = [point["time"] for point in writes]
        self.assertEqual(len(times), len(expected))
        self.assertEqual([point["volumeDb"] for point in writes], [db for _, db in expected])
        for observed, (time, _) in zip(times, expected):
            self.assertAlmostEqual(observed, time, delta=0.00011)
        self.assertTrue(all(b - a >= 2 / 30 - 1e-10 for a, b in zip(times, times[1:])))

    def test_ordinary_fades_and_envelope_share_one_curve(self):
        host = VolumeHost()
        self.apply(host, gain=-6, fin=0.5, fout=0.6, env=[[1, -12], [2, -9]])
        self.assert_curve(host, [(12, -96), (12.5, -6), (13, -12), (14, -9), (15.4, -6), (16 - 1 / 30, -96)])

    def test_true_butt_join_uses_static_gain(self):
        host = VolumeHost()
        self.apply(host, gain=-4, fin=0, fout=0)
        self.assertEqual(host.calls, [("set_clip_volume", {"clipId": "clip-1", "volumeDb": -4}),
                                      ("get_clip_volume", {"clipId": "clip-1"})])
        self.assertEqual(host.keys, [])

    def test_short_positive_fade_and_overlapping_fades_are_spaced(self):
        host = VolumeHost(end=12.2)
        self.apply(host, fin=0.015)
        self.assert_curve(host, [(12, -96), (12 + 2 / 30, 0)])
        host = VolumeHost(end=12.2)
        self.apply(host, fin=2, fout=2)
        self.assert_curve(host, [(12, -96), (12 + 3 / 30, 0), (12 + 5 / 30, -96)])

    def test_two_fades_that_cannot_fit_leave_a_short_clip_at_static_gain(self):
        host = VolumeHost(end=12.1)
        self.apply(host, gain=-4, fin=0.5, fout=0.5)
        self.assertEqual(host.gain, -4)
        self.assertEqual(host.keys, [])

    def test_envelope_uses_observed_clip_and_merges_time_collisions(self):
        host = VolumeHost(start=12.03334, end=13.03328)
        self.apply(host, env=[[-1, -80], [0, -8], [0, -6], [1 / 30, -20], [1, -10], [2, -90]])
        self.assert_curve(host, [(12.03334, -6), (12.03334 + 29 / 30, -10)])

    def test_resume_skips_the_key_the_host_applied_before_a_timeout(self):
        host = VolumeHost(interrupt_after=1)
        journal = nb.Journal(None)
        audio = {"gain": -6, "fin": 0.5, "fout": 0.6}
        with self.assertRaises(nb.prc.ClientError):
            self.apply(host, journal, **audio)
        self.assertIsNone(journal.state["audio:0:ax:clip-1"].get("done"))
        self.apply(host, journal, resume=True, **audio)
        self.assert_curve(host, [(12, -96), (12.5, -6), (15.4, -6), (16 - 1 / 30, -96)])
        self.assertEqual(journal.state["audio:0:ax:clip-1"]["done"]["volume_keyframes"], 4)

    def test_resume_stops_if_an_existing_key_differs(self):
        host = VolumeHost()
        host.keys.append({"time": 12.5, "value": -50})
        with self.assertRaisesRegex(nb.BuildError, "existing Volume keys differ"):
            self.apply(host, resume=True, gain=-6, fin=0.5)
        self.assertFalse(any(tool == "set_clip_volume" for tool, _ in host.calls))

    def test_resume_rechecks_a_completed_curve_without_rewriting_it(self):
        host = VolumeHost()
        audio = {"gain": -6, "fin": 0.5}
        journal = self.apply(host, **audio)
        host.keys.pop()
        host.calls.clear()
        with self.assertRaisesRegex(nb.BuildError, "missing planned keyframes"):
            self.apply(host, journal, resume=True, **audio)
        self.assertEqual(host.calls, [("get_clip_volume", {"clipId": "clip-1"})])

    def test_empty_animated_level_is_unsafe_for_an_untimed_gain_write(self):
        with self.assertRaisesRegex(nb.BuildError, "expected static Volume"):
            nb.completed_volume_keys({"keyframes": []}, [], "clip-1")

    def test_invalid_fades_or_levels_fail_validation(self):
        for bad in ({"fin": -0.02}, {"fout": float("inf")}, {"gain": 16}, {"env": [[float("nan"), 0]]},
                    {"env": [5]}, {"env": {}}, {"env": [[0, "bad"]]}):
            with self.subTest(bad=bad), self.assertRaises(nb.BuildError):
                nb.audio_automation_values({"src": "sound.wav", **bad})


if __name__ == "__main__":
    unittest.main()
