import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import adobe_ame as ame
import adobe_delivery as delivery
from adobe_common import AdobeError


def clip(path, codec=('libx264', 'yuv420p')):
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc=size=160x90:rate=24:duration=1',
                    '-c:v', codec[0], '-pix_fmt', codec[1], str(path)], check=True)


class FileJobQaTests(unittest.TestCase):
    def setUp(self):
        # deterministic: the 60 GiB floor is tested in test_adobe_common, not against this machine's free space
        patcher = mock.patch.object(ame, 'storage_check', return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def folder(self, root):
        clip(root / 'source.mov', ('mpeg4', 'yuv420p'))
        (root / 'p.epr').write_text('preset')
        ame.prepare(str(root), 'job-v01', 'source.mov', 'p.epr')
        return root

    def test_qa_passes_and_records_hash(self):
        with tempfile.TemporaryDirectory() as d:
            root = self.folder(Path(d))
            clip(root / 'job-v01.mp4')
            result = ame.qa(str(root))
            self.assertEqual(result['codec'], 'h264')
            self.assertTrue((root / 'ame-output-qa.json').is_file())

    def test_changed_input_voids_the_output(self):
        with tempfile.TemporaryDirectory() as d:
            root = self.folder(Path(d))
            clip(root / 'job-v01.mp4')
            (root / 'p.epr').write_text('another preset')
            with self.assertRaises(AdobeError):
                ame.qa(str(root))

    def test_wrong_codec_or_missing_output_refused(self):
        with tempfile.TemporaryDirectory() as d:
            root = self.folder(Path(d))
            with self.assertRaises(AdobeError):
                ame.qa(str(root))
            clip(root / 'job-v01.mp4', ('mpeg4', 'yuv420p'))
            with self.assertRaises(AdobeError):
                ame.qa(str(root))

    def test_delivery_binding_requires_matching_job_id_and_rehashes_inputs(self):
        with tempfile.TemporaryDirectory() as d:
            root = self.folder(Path(d))
            request = json.loads((root / 'ame-request.json').read_text())
            (root / 'ame-authorization.json').write_text(json.dumps({'generation': 'g1', 'request': request}))
            event = {'kind': 'splice87/ame-observation', 'generation': 'g1', 'id': 'job-v01', 'state': 'submitted',
                     'job_id': 'host-1', 'detail': {}}
            (root / 'ame-event-000001.json').write_text(json.dumps(event))
            binding = delivery.ame_binding(str(root), 'host-1')
            self.assertEqual(binding['generation'], 'g1')
            with self.assertRaises(AdobeError):
                delivery.ame_binding(str(root), 'someone-else')
            delivery.check_ame_inputs(binding)
            (root / 'source.mov').write_bytes(b'changed')
            with self.assertRaises(AdobeError):
                delivery.check_ame_inputs(binding)


if __name__ == '__main__':
    unittest.main()
