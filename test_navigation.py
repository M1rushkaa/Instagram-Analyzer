import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from analyzer import Analyzer, Archive, activity_actions, profile_url, post_url


class NavigationTests(unittest.TestCase):
    def test_profile_and_post_urls(self):
        self.assertEqual(profile_url('@Example.User'), 'https://www.instagram.com/example.user/')
        self.assertIsNone(profile_url('../bad'))
        self.assertEqual(post_url('https://instagram.com/reel/AbC_123/?igsh=x'), 'https://www.instagram.com/reel/AbC_123/')
        self.assertIsNone(post_url('https://instagram.com.evil.example/p/abc/'))

    def test_activity_actions(self):
        record = {'media_list_data': [{'uri': ''}], 'string_map_data': {'Comment': {'value': 'https://instagram.com/p/NotThePost/'}, 'Media Owner': {'value': 'example_user'}}}
        self.assertEqual(activity_actions(record), ([], 'example_user', 'https://instagram.com/p/NotThePost/'))
        record['media_list_data'][0]['uri'] = 'https://instagram.com/p/RealPost/'
        self.assertEqual(activity_actions(record)[0], ['https://www.instagram.com/p/RealPost/'])

    def test_media_dates(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td)/'export.zip'
            base = 'your_instagram_activity/messages/inbox/demo'
            media = base+'/photos/one.jpg'
            with zipfile.ZipFile(path, 'w') as z:
                z.writestr(media, b'photo')
                z.writestr('media/unknown.jpg', b'photo')
                z.writestr(base+'/message_1.json', json.dumps({'messages': [{'timestamp_ms': 1700000000000, 'photos': [{'uri': media, 'creation_timestamp': 1600000000}]}]}))
            ar = Archive([path])
            try:
                self.assertEqual(ar.media_date(media), 1700000000)
                self.assertIsNone(ar.media_date('media/unknown.jpg'))
            finally:
                ar.close()

    def test_original_and_zip_media_location(self):
        with tempfile.TemporaryDirectory() as td, tempfile.TemporaryDirectory() as cache:
            root = Path(td)/'export'; root.mkdir()
            photo = root/'photo.webp'; photo.write_bytes(b'photo')
            archive = Archive([root])
            app = SimpleNamespace(archive=archive, temp=SimpleNamespace(name=cache), temporary_files={})
            self.assertEqual(Analyzer.media_location_path(app, 'photo.webp'), photo.resolve())
            archive.close()
            path = Path(td)/'export.zip'
            with zipfile.ZipFile(path, 'w') as z:
                z.writestr('media/photo.webp', b'photo')
            app.archive = Archive([path])
            app.copy_media = lambda n, p: Analyzer.copy_media(app, n, p)
            app.temporary_media_path = lambda n: Analyzer.temporary_media_path(app, n)
            try:
                p = Analyzer.media_location_path(app, 'media/photo.webp')
                self.assertEqual(p.name, 'photo.webp')
                self.assertEqual(p.read_bytes(), b'photo')
                self.assertTrue(p.is_relative_to(Path(cache)))
                self.assertEqual(Analyzer.media_location_path(app, 'media/photo.webp'), p)
            finally:
                app.archive.close()


if __name__ == '__main__':
    unittest.main()
