import contextlib
from copy import deepcopy
from io import StringIO
import unittest
from unittest.mock import patch

import fablecut_driver as driver


class ProjectReadback(unittest.TestCase):
    def setUp(self):
        self.expected = {
            "media": [{"id": "m", "src": "/media/source.mp4"}],
            "tracks": [{"id": "V1", "kind": "video"}, {"id": "A1", "kind": "audio", "gain": -6}],
            "clips": [{"id": "c", "mediaId": "m", "track": "V1"}],
        }

    def test_native_order_and_editor_defaults_are_accepted(self):
        actual = deepcopy(self.expected)
        actual["tracks"].reverse()
        actual["clips"][0]["props"] = {"fit": "contain"}
        self.assertEqual(driver.compare_projects(self.expected, actual), [])

    def test_extra_clip_duplicate_and_track_drift_are_detected(self):
        actual = deepcopy(self.expected)
        actual["clips"].extend(({"id": "other"}, actual["clips"][0]))
        actual["tracks"][1]["gain"] = -7
        paths = {path for path, _, _ in driver.compare_projects(self.expected, actual)}
        self.assertTrue({"clips.ids", "clips", "tracks.A1.gain"} <= paths)


class Export(unittest.TestCase):
    @patch.object(driver.time, "sleep")
    @patch.object(driver, "rest")
    def test_readback_requires_the_requested_id_and_an_output(self, rest, sleep):
        request = (200, {"id": "x_ready", "status": "pending"})
        for reply in ((200, {"id": "x_other", "status": "done", "src": "/exports/test.mp4"}),
                      (200, {"id": "x_ready", "status": "done"}),
                      (404, {"error": "job missing"})):
            rest.side_effect = [request, reply]
            with self.assertRaises(driver.ExportError):
                driver.export_job("http://127.0.0.1:7788", {})
        done = {"id": "x_ready", "status": "done", "src": "/exports/test.mp4"}
        rest.side_effect = [request, (200, done)]
        self.assertEqual(driver.export_job("http://127.0.0.1:7788", {}), done)

    @patch.object(driver.time, "sleep")
    @patch.object(driver, "rest")
    def test_failed_or_cancelled_job_returns_nonzero_from_cli(self, rest, sleep):
        for result in ("failed", "cancelled"):
            rest.side_effect = [
                (200, {"id": "x_broken", "status": "pending"}),
                (200, {"id": "x_broken", "status": result}),
            ]
            with patch.object(driver.sys, "argv", ["fablecut_driver.py", "export"]):
                with contextlib.redirect_stderr(StringIO()) as err:
                    self.assertEqual(driver.main(), 1)
                    self.assertIn(f"x_broken {result}", err.getvalue())

    @patch.object(driver.time, "sleep")
    @patch.object(driver.time, "monotonic", side_effect=[100, 103])
    @patch.object(driver, "rest", return_value=(200, {"id": "x_slow", "status": "pending"}))
    def test_timeout_keeps_the_job_id_and_does_not_submit_again(self, rest, clock, sleep):
        with self.assertRaisesRegex(driver.ExportError, "x_slow timed out"):
            driver.export_job("http://127.0.0.1:7788", {}, timeout=3)
        rest.assert_called_once()


if __name__ == "__main__":
    unittest.main()
