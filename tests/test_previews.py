#!/usr/bin/env python3
"""Real synthetic browser-proxy cache and source preservation test."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import archive_previews as P


class PreviewTests(unittest.TestCase):
    def test_real_preview_cache_and_original_preservation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'source.mov'
            subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=320x180:rate=24:duration=1',
                            '-f', 'lavfi', '-i', 'sine=duration=1', '-c:v', 'mpeg4', '-c:a', 'pcm_s16le', str(source)], check=True)
            sha = P.digest(source)
            manifest = root / '.film-editor/archive/manifest.json'
            P.atomic_json(manifest, {'films': [{'id': 'fixture', 'local_path': 'source.mov', 'sha256': sha,
                                               'duration': 1, 'video_codec': 'mpeg4', 'audio_codec': 'pcm_s16le'}]})
            self.assertEqual(P.build(root), 1)
            doc = json.loads(manifest.read_text())
            film = doc['films'][0]
            preview = root / film['preview_path']
            before = preview.stat().st_mtime_ns
            self.assertEqual(film['preview_kind'], 'browser-proxy')
            self.assertEqual(P.build(root), 0)
            self.assertEqual(preview.stat().st_mtime_ns, before)
            self.assertEqual(P.digest(source), sha)
            source.write_bytes(b'changed externally')
            with self.assertRaisesRegex(ValueError, 'checksum'):
                P.build(root)


if __name__ == '__main__':
    unittest.main()
