"""Canonical independent project construction and readback regressions."""

from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from backends import Unsupported, fablecut, kdenlive_mlt


class IndependentAdapters(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.root = Path(home.name)
        (self.root / "source.mov").touch()
        self.doc = {
            "width": 640, "height": 360, "rate": {"numerator": 30, "denominator": 1},
            "tracks": [{"id": "V1", "kind": "video"}],
            "media": [{"id": "camera", "file": "source.mov", "kind": "video", "sha256": sha256(b"").hexdigest()}],
            "clips": [{"id": "first", "track": "V1", "media": "camera", "start_frame": 0,
                       "duration_frames": 30, "in_frame": 15}],
        }

    @patch.object(fablecut.mapper, "probe", return_value={"duration": 3.0})
    def test_fablecut_reads_frames_and_detects_one_frame_of_drift(self, probe):
        native = fablecut.compile_plan(self.doc, self.root)
        self.assertEqual(native["clips"][0]["in"], 0.5)
        self.assertEqual(native["clips"][0]["duration"], 1)
        before = {"saved": native, "sources": self.root}
        self.assertTrue(fablecut.verify(self.doc, before)["ok"])
        changed = deepcopy(native)
        changed["clips"][0]["start"] = 1 / 30
        result = fablecut.verify(self.doc, before | {"saved": changed})
        self.assertFalse(result["ok"])
        self.assertTrue(result["placement"]["misplaced"])

    @patch.object(kdenlive_mlt.mapper, "probe", return_value=(True, True, 3.0))
    def test_mlt_checks_persisted_source_and_timeline_frames(self, probe):
        result = kdenlive_mlt.build(self.doc, sources=self.root, project=self.root, artifacts=self.root,
                                   kdenlive_version="26.08.3", mlt_version="7.43.0")
        self.assertTrue(result["ok"], result)
        actual = kdenlive_mlt.read_native(result["artifacts"][0])
        track = next(t for t in actual["tracks"] if t["name"] == "V1")
        track["lanes"][0]["entries"][0]["source_in_frame"] += 1
        self.assertFalse(kdenlive_mlt.verify(self.doc, {"saved": actual, "sources": self.root})["ok"])

    def test_differing_backend_choice_prevents_fablecut_build(self):
        with patch.object(fablecut, "read_choice", return_value={"backend": "premiere-native"}):
            result = fablecut.build(self.doc, sources=self.root, project=self.root, artifacts=self.root, app=self.root)
        self.assertIsInstance(result, Unsupported)
        self.assertEqual(list(self.root.iterdir()), [self.root / "source.mov"])


if __name__ == "__main__":
    unittest.main()
