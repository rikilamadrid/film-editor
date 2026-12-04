#!/usr/bin/env python3
"""Delivery package: frame candidates, composition with safe-area metadata, contact sheets and the package check.
Synthetic media made with ffmpeg; no personal material.

    python3 tests/test_delivery.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "tests"))
import delivery as D  # noqa: E402
from fe_testkit import make_delivery_package  # noqa: E402

HAVE_FF = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def ff(*args):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", *map(str, args)], check=True)


@unittest.skipUnless(HAVE_FF, "ffmpeg needed")
class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fe-delivery-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = self.tmp / "Synthetic Trip"
        self.root.mkdir()
        (self.root / "Synthetic Trip.prproj").write_bytes(b"synthetic")


class PackageCheck(Base):
    def setUp(self):
        super().setUp()
        self.pkg_path = make_delivery_package(self.root)

    def pkg(self):
        return json.loads(self.pkg_path.read_text())

    def write(self, pkg):
        self.pkg_path.write_text(json.dumps(pkg))

    def problems(self):
        r = D.check(self.root)
        return " | ".join(r["problems"]), r

    def test_complete_package_passes(self):
        text, r = self.problems()
        self.assertTrue(r["ok"], text)
        self.assertTrue(any("independent creative review" in v for v in r["verified"]))
        self.assertTrue(any("safe areas kept" in v for v in r["verified"]))

    def test_same_bytes_reuse_review_but_replaced_export_needs_its_own(self):
        pkg = self.pkg()
        export = self.root / pkg["exports"][0]["file"]
        copied = export.with_name("Copy.mp4")
        shutil.copyfile(export, copied)
        pkg["exports"][0]["file"] = str(copied.relative_to(self.root))
        self.write(pkg)
        self.assertTrue(self.problems()[1]["ok"])

        ff("-i", export, "-map", "0", "-c", "copy", "-metadata", "comment=replacement", copied)
        text, result = self.problems()
        self.assertFalse(result["ok"])
        self.assertIn("no current review for exports/Copy.mp4", text)

    def test_fingerprint_binds_and_records_observed_visual_problems(self):
        pkg = self.pkg()
        export = self.root / pkg["exports"][0]["file"]
        report = self.tmp / "review.json"
        notes = json.loads((self.root / pkg["creative_review"]["records"][0]).read_text())
        notes["observations"].extend([
            {"topic": "framing", "basis": "frames", "note": "The prop sits on the crop edge.", "time": 0.1,
             "detail_box": [100, 50, 40, 20], "visible_window": [0, 0, 120, 100]},
            {"topic": "titles", "basis": "frames", "note": "A graphic covers the title.", "time": 0.2,
             "title_box": [100, 50, 40, 20], "occluders": [[120, 55, 10, 10]]},
            {"topic": "titles", "basis": "frames", "note": "The title is still visible after the exit.",
             "time": 0.6, "intended_end": 0.5, "observed_end": 0.8},
        ])
        observations = self.tmp / "notes.json"
        observations.write_text(json.dumps(notes))
        call = subprocess.run([sys.executable, str(SKILL / "scripts/reference_fingerprint.py"), str(export),
                               str(self.tmp), "--review", "--label", "synthetic"], capture_output=True, text=True)
        self.assertEqual(call.returncode, 0, call.stdout + call.stderr)
        fingerprint = self.tmp / "synthetic.fingerprint.json"
        findings = D.write_review(export, fingerprint, observations, report)
        self.assertEqual(findings, ["0.1s: story detail is cropped", "0.2s: title is obstructed",
                                    "0.6s: graphic remains visible past its intended exit"])
        self.assertEqual(json.loads(report.read_text())["export_sha256"], D.sha(export))
        export.write_bytes(export.read_bytes() + b"changed")
        with self.assertRaisesRegex(D.DeliveryError, "fingerprint does not match"):
            D.write_review(export, fingerprint, observations, self.tmp / "stale.json")

    def test_listening_excerpt_extracts_only_the_requested_range(self):
        export = self.root / self.pkg()["master"]
        output = self.tmp / "excerpt.wav"
        D.listening_excerpt(export, 0.1, 0.3, output)
        with wave.open(str(output)) as audio:
            self.assertAlmostEqual(audio.getnframes() / audio.getframerate(), 0.2, places=2)
        original = output.read_bytes()
        with self.assertRaises(FileExistsError):
            D.listening_excerpt(export, 0.2, 0.4, output)
        self.assertEqual(output.read_bytes(), original)
        with self.assertRaisesRegex(D.DeliveryError, "inside the export"):
            D.listening_excerpt(export, 0.9, 1.5, output)

    def test_listening_excerpt_uses_the_default_stream_and_checks_its_coverage(self):
        export = self.tmp / "short-default-audio.mp4"
        ff("-f", "lavfi", "-i", "color=size=64x64:duration=1", "-f", "lavfi", "-i", "sine=duration=1",
           "-f", "lavfi", "-i", "sine=duration=0.25", "-map", "0:v", "-map", "1:a", "-map", "2:a",
           "-disposition:a:0", "0", "-disposition:a:1", "default", export)
        with self.assertRaisesRegex(D.DeliveryError, "does not cover"):
            D.listening_excerpt(export, 0.1, 0.9, self.tmp / "partial.wav")
        self.assertFalse((self.tmp / "partial.wav").exists())

    def test_review_findings_must_match_the_observations(self):
        entry = self.root / self.pkg()["creative_review"]["records"][0]
        record = json.loads(entry.read_text())
        record["observations"].append({"topic": "titles", "basis": "frames", "note": "An overlay hides the title.",
                                       "time": 0.2, "title_box": [20, 20, 60, 10], "occluders": [[25, 20, 10, 10]]})
        entry.write_text(json.dumps(record))
        text, result = self.problems()
        self.assertFalse(result["ok"])
        self.assertIn("recorded findings differ", text)

    def test_missing_package_and_template(self):
        self.pkg_path.unlink()
        text, r = self.problems()
        self.assertFalse(r["ok"])
        self.assertIn("delivery.py template", text)
        self.assertEqual(D.template(self.root)["kind"], D.KIND)

    def test_thumbnail_size_aspect_and_bytes(self):
        ff("-f", "lavfi", "-i", "color=size=1280x700", "-frames:v", "1", self.root / "exports/thumbnails/A.jpg")
        self.assertIn("needs at least 1280x720 at 16:9", self.problems()[0])
        old = D.YT_MAX_BYTES
        D.YT_MAX_BYTES = 10
        self.addCleanup(setattr, D, "YT_MAX_BYTES", old)
        self.assertIn("under 2 MB", self.problems()[0])

    def test_reel_cover_must_be_1080x1920(self):
        ff("-f", "lavfi", "-i", "color=size=1080x1350", "-frames:v", "1", self.root / "exports/thumbnails/Cover A.jpg")
        self.assertIn("needs 1080x1920", self.problems()[0])

    def test_options_recommendation_and_sources(self):
        p = self.pkg()
        p["youtube_thumbnail"]["options"] = p["youtube_thumbnail"]["options"][:1]
        self.write(p)
        self.assertIn("give 2 or 3 options", self.problems()[0])
        p = self.pkg()
        ff("-f", "lavfi", "-i", "color=c=red:size=1280x720", "-frames:v", "1", self.root / "exports/thumbnails/Other.jpg")
        (self.root / "exports/thumbnails/Other.jpg.json").write_text(json.dumps({"text_boxes": [[130, 220, 640, 100]]}))
        p["youtube_thumbnail"]["file"] = "exports/thumbnails/Other.jpg"
        p["youtube_thumbnail"]["options"] = ["exports/thumbnails/A.jpg", "exports/thumbnails/B.jpg"]
        self.write(p)
        self.assertIn("the recommended file is none of the options", self.problems()[0])
        for f in (self.root / "exports/thumbnails/source").iterdir():
            f.unlink()
        self.assertIn("editable sources", self.problems()[0])

    def test_safe_areas(self):
        side = self.root / "exports/thumbnails/Cover A.jpg.json"
        side.write_text(json.dumps({"text_boxes": [[100, 1600, 700, 200]]}))          # under the Reel caption
        self.assertIn("leaves the 3:4 grid centre crop and the Reel UI safe area", self.problems()[0])
        side.write_text(json.dumps({"text_boxes": [[100, 300, 700, 200]], "subject_boxes": [[900, 600, 170, 300]]}))
        self.assertIn("subject box [900, 600, 170, 300]", self.problems()[0])            # under the buttons
        side.unlink()
        self.assertIn("no safe-area sidecar", self.problems()[0])
        (self.root / "exports/thumbnails/A.jpg.json").write_text(json.dumps({"text_boxes": [[1080, 640, 150, 60]]}))
        self.assertIn("duration stamp", self.problems()[0])

    def test_metadata_credits_review_and_project(self):
        (self.root / "exports/publication/credits.md").write_text("## Music\nA song.\n")
        self.assertIn("rights assessment", self.problems()[0])
        (self.root / "exports/publication/title.txt").write_text("")
        self.assertIn("publication title", self.problems()[0])
        p = self.pkg()
        p["creative_review"]["reviewer"] = "Editor"
        self.write(p)
        self.assertIn("reviewer must not be the author", self.problems()[0])
        (self.root / "Synthetic Trip.prproj").unlink()
        self.assertIn("editable Premiere project", self.problems()[0])

    def test_video_integrity_and_qa(self):
        f = self.root / "exports/Synthetic Trip youtube.mp4"
        f.write_bytes(f.read_bytes()[: f.stat().st_size // 3])                          # truncated
        self.assertIn("youtube export", self.problems()[0])
        (self.root / "exports/qa/instagram.qa.json").write_text(json.dumps({"results": [{"level": "FAIL", "check": "true peak"}]}))
        self.assertIn("instagram technical QA fails: true peak", self.problems()[0])

    def test_paths_must_resolve_under_the_project_root(self):
        outside = self.tmp / "outside.mp4"
        outside.write_bytes((self.root / "exports/Synthetic Trip youtube.mp4").read_bytes())
        (self.root / "link.mp4").symlink_to(outside)
        for rel in (str(outside), "../outside.mp4", "link.mp4"):
            pkg = self.pkg()
            pkg["master"] = rel
            self.write(pkg)
            text, r = self.problems()
            self.assertFalse(r["ok"], rel)
            self.assertIn("resolves outside the project folder", text)

    def test_qa_sha256_is_verified_when_recorded(self):
        pkg = self.pkg()
        e = pkg["exports"][0]
        qa_path = self.root / e["qa"]
        qa = json.loads(qa_path.read_text())
        qa["sha256"] = D.sha(self.root / e["file"])
        qa_path.write_text(json.dumps(qa))
        text, r = self.problems()
        self.assertTrue(r["ok"], text)
        self.assertTrue(any("SHA-256 matches" in v for v in r["verified"]))
        qa["sha256"] = "0" * 64
        qa_path.write_text(json.dumps(qa))
        self.assertIn("different file", self.problems()[0])

    def test_not_applicable_and_platforms(self):
        p = self.pkg()
        p["reel_cover"] = {"not_applicable": "no Instagram version of this film"}
        self.write(p)
        text, r = self.problems()
        self.assertTrue(r["ok"], text)
        p["platforms"].append("tiktok")
        self.write(p)
        self.assertIn("no platform export for tiktok", self.problems()[0])
        p = self.pkg()
        del p["youtube_thumbnail"]
        self.write(p)
        self.assertIn("youtube_thumbnail: required for YouTube", self.problems()[0])

    def test_cli_check(self):
        run = lambda: subprocess.run([sys.executable, str(SKILL / "scripts/delivery.py"), "check", "--project", str(self.root)],
                                     capture_output=True, text=True)
        r = run()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("delivery    : COMPLETE", r.stdout)
        (self.root / "exports/publication/description.md").unlink()
        r = run()
        self.assertEqual(r.returncode, 2)
        self.assertIn("MISSING publication description", r.stdout)


class Candidates(Base):
    def test_sharp_frames_rank_above_soft_ones_one_per_item(self):
        sharp, soft, film = self.tmp / "sharp.mp4", self.tmp / "soft.mp4", self.tmp / "film.mp4"
        ff("-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=4", "-pix_fmt", "yuv420p", sharp)
        ff("-i", sharp, "-vf", "boxblur=12:4", "-pix_fmt", "yuv420p", soft)
        (self.tmp / "list.txt").write_text(f"file '{soft}'\nfile '{sharp}'\n")
        ff("-f", "concat", "-safe", "0", "-i", self.tmp / "list.txt", "-c", "copy", film)
        plan = {"video": [{"kind": "clip", "src": "a", "t0": 0, "t1": 4, "role": "picture"},
                          {"kind": "clip", "src": "b", "t0": 4, "t1": 8, "role": "picture"},
                          {"kind": "mov", "src": "title.mov", "t0": 0, "t1": 8}]}
        ranked = D.candidates(film, plan, every=1.0, count=5)
        self.assertEqual([c["item"] for c in ranked], [1, 0])                        # the sharp item first
        self.assertGreater(ranked[0]["sharpness"], ranked[1]["sharpness"] * 4)
        self.assertTrue(ranked[1]["soft"])
        self.assertGreaterEqual(ranked[0]["t"], 4.0)
        out = self.tmp / "cands"
        r = subprocess.run([sys.executable, str(SKILL / "scripts/delivery.py"), "candidates", "--video", str(film),
                            "--every", "1", "--count", "3", "--out", str(out)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        files = json.loads((out / "candidates.json").read_text())
        self.assertTrue(all(Path(c["file"]).is_file() for c in files))

    def test_laplacian_variance(self):
        flat = bytes([128]) * (20 * 20)
        edges = bytes([0 if (x // 2) % 2 else 255 for y in range(20) for x in range(20)])
        self.assertEqual(D.sharpness(20, 20, flat), 0.0)
        self.assertGreater(D.sharpness(20, 20, edges), 1000)


class Compose(Base):
    def frame(self, size="1920x1080"):
        f = self.tmp / "frame.png"
        ff("-f", "lavfi", "-i", f"testsrc2=size={size}", "-frames:v", "1", f)
        return f

    def spec(self, **kw):
        src = self.tmp / "source"
        src.mkdir(exist_ok=True)
        spec = {"name": "A", "kind": "youtube", "frame": str(self.frame()), "frame_time": 12.5, **kw}
        p = src / f"{spec['name']}.json"
        p.write_text(json.dumps(spec))
        return p

    def test_youtube_option_without_text(self):
        out, meta = D.compose(self.spec(), self.tmp)
        self.assertEqual(D.image_size(out), (1280, 720))
        self.assertTrue(meta["no_text"])
        self.assertEqual(meta["problems"], [])
        self.assertTrue((self.tmp / "A preview.jpg").is_file())
        self.assertGreater(D.image_size(self.tmp / "A preview.jpg")[0], 1280)
        with self.assertRaisesRegex(D.DeliveryError, "never overwritten"):
            D.compose(self.spec(), self.tmp)

    def test_reel_cover_with_title_records_boxes_and_flags_unsafe_text(self):
        stub = lambda ms, wd: json.loads(Path(ms).read_text())["layers"][0]["image"]     # no Swift here: the frame
        text = [{"text": "Night Ferry", "size": 120, "position": [0.5, 0.3], "box": [0.1, 0.25, 0.7, 0.1]},
                {"text": "Live", "size": 60, "position": [0.5, 0.92], "box": [0.3, 0.9, 0.4, 0.05]}]
        out, meta = D.compose(self.spec(name="Cover A", kind="reel", text=text, focus=[0.6, 0.5]), self.tmp, renderer=stub)
        self.assertEqual(D.image_size(out), (1080, 1920))
        self.assertEqual(meta["text_boxes"][0], [108, 480, 756, 192])
        self.assertEqual(len(meta["problems"]), 1)
        self.assertIn("leaves the 3:4 grid", meta["problems"][0])
        self.assertEqual(D.image_size(self.tmp / "Cover A preview.jpg"), (2160, 1920))

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("swift"), "titles render with Swift on macOS")
    def test_title_renders_with_motion_render(self):
        text = [{"text": "Night Ferry", "size": 110, "position": [0.4, 0.4], "box": [0.1, 0.32, 0.6, 0.16]}]
        out, meta = D.compose(self.spec(name="B", text=text, shapes=[{"rect": [0.08, 0.3, 0.64, 0.2], "color": "#00000099"}]), self.tmp)
        self.assertEqual(D.image_size(out), (1280, 720))
        self.assertEqual(meta["problems"], [])

    def test_sheet(self):
        opts = []
        for n in "ABC":
            o = self.tmp / f"{n}.jpg"
            ff("-f", "lavfi", "-i", "testsrc2=size=1280x720", "-frames:v", "1", o)
            opts.append(o)
        out = D.sheet(opts, self.tmp / "sheet.jpg")
        w, h = D.image_size(out)
        self.assertEqual(h, 380)
        self.assertGreater(w, 3 * 640)
        with self.assertRaises(D.DeliveryError):
            D.sheet(opts[:1], self.tmp / "one.jpg")


if __name__ == "__main__":
    unittest.main(verbosity=2)
