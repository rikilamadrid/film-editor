"""One connector-free recovery flow on disposable synthetic media."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import adobe_handoff
import vault


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class OfflineRecovery(unittest.TestCase):
    def test_recovered_media_supports_analysis_xml_interchange_and_preview(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            old = root / "Offline Media"
            restored = root / "Restored #1"
            restored.mkdir()
            package = root / "alpha"
            package.mkdir()
            clip = restored / "clip 01.mp4"
            movie = package / "composition.mov"
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                            "testsrc2=size=96x64:rate=25:duration=2", "-c:v", "libx264", clip], check=True)
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                            "color=c=red@0.5:size=96x64:rate=25:duration=0.4,format=argb", "-c:v", "qtrle", movie], check=True)
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", movie, "-f", "null", "-"], check=True)

            digest = hashlib.sha256(movie.read_bytes()).hexdigest()
            (package / "render-evidence.json").write_text(json.dumps({
                "state": "rendered-and-decoded", "output_sha256": digest, "probe": adobe_handoff.probe_movie(movie)}))
            report = adobe_handoff.check(package, "25", (96, 64))
            self.assertEqual(report["status"], "ready", report)
            self.assertEqual(adobe_handoff.check(package, "30000/1001", (96, 64))["status"], "refused")

            project = root / "Offline.prproj"
            original = b'<PremiereData><Media><PathURL>file://' + str(old).encode() + b'/clip 01.mp4</PathURL></Media></PremiereData>'
            project.write_bytes(original)
            repaired = root / "Recovered v02.prproj"
            result = vault.relink(project, old, restored, repaired)
            self.assertEqual(project.read_bytes(), original)
            self.assertEqual(result["missing_after_rewrite"], [])
            self.assertEqual(vault.dependencies(repaired)["missing_count"], 0)
            self.assertIn(b"Restored%20%231/clip%2001.mp4", repaired.read_bytes())

            env = dict(os.environ, FILM_EDITOR_HOME=str(root / "test-home"),
                       FILM_EDITOR_STORAGE_POLICY=str(ROOT / "tests" / "fixtures" / "storage-policy-tests.json"))

            def invoke(script, *args):
                result = subprocess.run([sys.executable, ROOT / "scripts" / script, *args], env=env,
                                        capture_output=True, text=True, timeout=60)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

            analysis = root / "analysis"
            invoke("analyze_footage.py", restored, analysis, "--no-frames")
            self.assertEqual(len(json.loads((analysis / "catalogue.json").read_text())["clips"]), 1)
            intent = root / "intent.json"
            intent.write_text(json.dumps({"name": "Recovered", "size": [96, 64], "fps": 25,
                                          "media": {"A": str(clip)}, "chapters": [{"name": "Recovery", "items": [
                                              {"card": str(movie), "len": 0.32, "over": True, "delay": 0.04},
                                              {"clip": "A", "len": 1, "at": 0.3}]}]}))
            edit = root / "edit"
            invoke("edit_build.py", intent, edit)
            interchange = ET.parse(edit / "Recovered.xml")
            urls = [Path(unquote(urlsplit(p.text).path)) for p in interchange.findall(".//pathurl")]
            self.assertIn(clip, urls)
            self.assertIn(movie, urls)
            output = root / "fallback.mp4"
            invoke("plan_preview.py", edit / "Recovered.plan.json", output, "--no-label")
            picture = adobe_handoff.probe_movie(output)
            self.assertEqual(picture["streams"][0]["width"], 96)
            self.assertIn("not a Premiere export", picture["format"]["tags"]["comment"])

            def colour_at(time):
                result = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", time, "-i", output, "-frames:v", "1",
                                         "-vf", "scale=2:2,format=rgb24", "-f", "rawvideo", "-"],
                                        capture_output=True, check=True)
                self.assertEqual(len(result.stdout), 12)
                return sum(result.stdout[::3]) / 4

            self.assertGreater(colour_at("0.16"), colour_at("0.80") + 20)


if __name__ == "__main__":
    unittest.main()
