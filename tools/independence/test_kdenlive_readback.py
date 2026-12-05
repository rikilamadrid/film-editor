import tempfile
import unittest
from pathlib import Path

from kdenlive_readback import readback


PROJECT = """<mlt producer="project">
  <profile width="1920" height="1080" frame_rate_num="30000" frame_rate_den="1001"/>
  <producer id="black"><property name="resource">black</property></producer>
  <chain id="video"><property name="resource">media/a.mov</property></chain>
  <playlist id="lane">
    <blank length="6"/>
    <entry producer="video" in="4" out="9"/>
    <entry producer="video" in="13" out="13"/>
  </playlist>
  <playlist id="alternate"/>
  <tractor id="track">
    <property name="kdenlive:track_name">Video</property>
    <track producer="lane"/>
    <track producer="alternate"/>
    <filter><property name="mlt_service">affine</property></filter>
  </tractor>
  <tractor id="sequence" out="12">
    <track producer="black"/>
    <track producer="track"/>
    <transition><property name="mlt_service">qtblend</property></transition>
  </tractor>
  <tractor id="project">
    <property name="kdenlive:projectTractor">1</property>
    <track producer="sequence"/>
  </tractor>
</mlt>"""


class Readback(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "project.kdenlive"

    def test_persisted_tracks_gaps_inclusive_ranges_and_effects(self):
        self.path.write_text(PROJECT)
        project = readback(self.path)
        self.assertEqual(project["rate"], [30000, 1001])
        self.assertEqual(project["duration_frames"], 13)
        self.assertEqual(len(project["tracks"]), 1)
        track = project["tracks"][0]
        self.assertEqual(track["name"], "Video")
        self.assertEqual(track["filters"][0]["properties"]["mlt_service"], "affine")
        entries = track["lanes"][0]["entries"]
        self.assertEqual([(e["start_frame"], e["source_in_frame"], e["duration_frames"]) for e in entries],
                         [(6, 4, 6), (12, 13, 1)])
        self.assertEqual(entries[0]["properties"]["resource"], "media/a.mov")
        self.assertEqual(project["transitions"][0]["properties"]["mlt_service"], "qtblend")

    def test_reversed_range_and_non_frame_time_are_rejected(self):
        for from_value, to_value, message in (
            ('out="9"', 'out="3"', "reversed"),
            ('length="6"', 'length="00:00:00.2"', "frame number"),
        ):
            self.path.write_text(PROJECT.replace(from_value, to_value, 1))
            with self.assertRaisesRegex(ValueError, message):
                readback(self.path)

    def test_duplicate_and_dangling_native_objects_are_rejected(self):
        self.path.write_text(PROJECT.replace('id="alternate"', 'id="lane"'))
        with self.assertRaisesRegex(ValueError, "duplicate MLT object"):
            readback(self.path)
        self.path.write_text(PROJECT.replace('producer="video"', 'producer="missing"'))
        with self.assertRaises(KeyError):
            readback(self.path)


if __name__ == "__main__":
    unittest.main()
