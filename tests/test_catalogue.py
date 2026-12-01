#!/usr/bin/env python3
"""Offline catalogue and privacy regression tests; synthetic metadata only."""
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parent))
from fe_testkit import ModuleEnv  # noqa: E402
# applied while this module's tests run (setUpModule), never at import: see fe_testkit
ENV = ModuleEnv.temp_home()  # never the real journal
ENV.install(globals())
import base64
import hashlib
import importlib.util
import json
import re
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("archive_catalogue", ROOT / "scripts/archive_catalogue.py")
C = importlib.util.module_from_spec(spec)
spec.loader.exec_module(C)


class CatalogueTests(unittest.TestCase):
    def make_project(self, folder, films=None):
        project = Path(folder)
        manifest = project / ".film-editor/archive/manifest.json"
        manifest.parent.mkdir(parents=True)
        manifest.write_text(json.dumps({"films": films or []}))
        return project, manifest

    def data(self, output):
        html = output.read_text()
        raw = re.search(r'<script id="archive-data" type="application/json">(.*?)</script>', html, re.S).group(1)
        return json.loads(raw), html

    def test_empty_truthful_and_standalone(self):
        with tempfile.TemporaryDirectory() as folder:
            project, _ = self.make_project(folder)
            output, count = C.build(project)
            data, html = self.data(output)
            self.assertEqual(count, 0)
            self.assertEqual(data['films'], [])
            self.assertIn('Your collection starts here.', html)
            self.assertNotRegex(html, r'<(?:script|link)[^>]*(?:src|href)="https?://')
            self.assertIn("connect-src 'none'", html)
            script = re.search(r'<script>(.*?)</script>', html, re.S).group(1)
            digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
            self.assertIn("script-src 'sha256-" + digest + "'", html)

    def test_injection_and_unsafe_local_paths(self):
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as outside:
            evil = '</script><img src=x onerror=alert(1)>'
            films = [{'id':evil,'title':evil,'description':evil,'url':'javascript:alert(1)',
                      'local_path':'../../etc/passwd', 'thumbnail_path':'https://example.com/private.jpg'},
                     {'local_path':'file:///etc/passwd'}, {'local_path':'//host/secret'},
                     {'local_path':'escape.mp4'}]
            project, _ = self.make_project(folder, films)
            secret = Path(outside)/'outside.mp4'
            secret.write_bytes(b'outside')
            (project/'escape.mp4').symlink_to(secret)
            output, _ = C.build(project)
            data, html = self.data(output)
            self.assertNotIn(evil, html)
            self.assertEqual(data['films'][0]['title'], evil)
            self.assertTrue(all(f['media'] is None for f in data['films']))
            self.assertIsNone(data['films'][0]['thumb'])
            self.assertIsNone(data['films'][0]['url'])
            self.assertNotIn('innerHTML', html)
            self.assertIn('el.textContent = text', html)

    def test_media_urls_metadata_and_filename_year_are_distinct(self):
        with tempfile.TemporaryDirectory() as folder:
            film={'id':'one','title':'Synthetic film','year':2016,'year_evidence':'filename',
                  'local_path':'00 - Source/takeout/test #é.mp4','thumbnail_path':'.film-editor/archive/thumbs/test.jpg',
                  'video_id':'ABCDEFGHIJ1','width':1920,'height':1080,'duration':125,'categories':['Travel'],
                  'editions':[{'id':'one-v01'}]}
            project, _ = self.make_project(folder,[film])
            for key in ['local_path','thumbnail_path']:
                path=project/film[key]
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(b'synthetic')
            output, count = C.build(project)
            data,_ = self.data(output)
            result=data['films'][0]
            self.assertEqual(result['media'],'../00%20-%20Source/takeout/test%20%23%C3%A9.mp4')
            self.assertEqual(result['thumb'],'../.film-editor/archive/thumbs/test.jpg')
            self.assertEqual(result['url'],'https://www.youtube.com/watch?v=ABCDEFGHIJ1')
            self.assertEqual(result['published'],'')
            self.assertEqual(result['year'],'2016')
            self.assertEqual(result['year_evidence'],'filename')
            self.assertEqual(result['quality'],'HD')
            self.assertEqual(result['editions'],1)
            self.assertEqual(count,1)

    def test_no_symlink_output_overwrite(self):
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as outside:
            project,_=self.make_project(folder)
            (project/'catalogue').symlink_to(outside,target_is_directory=True)
            with self.assertRaises(ValueError):C.build(project)
            self.assertFalse((Path(outside)/'index.html').exists())

    def test_youtube_link_is_canonical_not_untrusted_url(self):
        self.assertIsNone(C.youtube_url({'url':'https://youtube.com.evil.test/watch?v=ABCDEFGHIJ1'}))
        self.assertIsNone(C.youtube_url({'url':'https://me' + '@youtube.com/watch?v=ABCDEFGHIJ1'}))
        self.assertIsNone(C.youtube_url({'url':'https://youtube.com:443/watch?v=ABCDEFGHIJ1'}))
        self.assertEqual(C.youtube_url({'url':'https://youtu.be/ABCDEFGHIJ1?tracking=discard'}),'https://www.youtube.com/watch?v=ABCDEFGHIJ1')

    def test_progress_unknown_values_and_recommendation_evidence(self):
        with tempfile.TemporaryDirectory() as folder:
            project,manifest=self.make_project(folder,[{'id':'one','height':float('nan'),'duration':-1,'published':'2020-01-01','year':1999}])
            data=json.loads(manifest.read_text());data['editorial_recommendations']=[{'film_id':'one','reason':'Reason','evidence':'Thumbnail'}];manifest.write_text(json.dumps(data))
            output,_=C.build(project)
            normalized,_=self.data(output)
            film=normalized['films'][0]
            self.assertEqual(film['year'],'2020')
            self.assertEqual(film['year_evidence'],'publication metadata')
            self.assertEqual(film['quality'],'Unknown quality')
            self.assertIsNone(film['duration'])
            self.assertEqual(normalized['recommendations'][0]['evidence'],'Thumbnail')


if __name__ == '__main__':
    unittest.main()
