import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from app.instagram_media import (
    InstagramMediaError,
    _allowed_url,
    _extension,
    _validate_post_url,
    download_instagram_post_media,
)


class InstagramMediaValidationTests(unittest.TestCase):
    def test_accepts_public_post_and_reel_urls(self):
        self.assertEqual(
            _validate_post_url("https://www.instagram.com/p/AbCd12345/?utm_source=test"),
            "https://www.instagram.com/p/AbCd12345/",
        )
        self.assertEqual(
            _validate_post_url("https://www.instagram.com/reel/AbCd12345/"),
            "https://www.instagram.com/reel/AbCd12345/",
        )

    def test_rejects_non_instagram_private_or_profile_urls(self):
        for url in (
            "https://example.com/p/AbCd12345/",
            "https://www.instagram.com/stories/user/123/",
            "https://user:pass@www.instagram.com/p/AbCd12345/",
        ):
            with self.assertRaises(InstagramMediaError):
                _validate_post_url(url)

    def test_media_host_allowlist(self):
        self.assertTrue(_allowed_url("https://cobalt.example/tunnel?id=1", "cobalt.example"))
        self.assertTrue(_allowed_url("https://scontent.cdninstagram.com/file", "cobalt.example"))
        self.assertFalse(_allowed_url("https://evil.example/file", "cobalt.example"))
        self.assertFalse(_allowed_url("http://cobalt.example/file", "cobalt.example"))

    def test_detects_supported_media_extensions(self):
        self.assertEqual(_extension("photo", "image/jpeg", b"\xff\xd8\xffdata"), ".jpg")
        self.assertEqual(_extension("video", "video/mp4", b"0000ftypdata"), ".mp4")
        with self.assertRaises(InstagramMediaError):
            _extension("unknown", "text/html", b"<html>")

    def test_picker_response_is_downloaded_and_zipped(self):
        api_response = MagicMock()
        api_response.__enter__.return_value = api_response
        api_response.__exit__.return_value = False
        api_response.read.return_value = json.dumps({
            "status": "picker",
            "picker": [
                {"type": "photo", "url": "https://cobalt.example/tunnel?id=photo"},
                {"type": "video", "url": "https://cobalt.example/tunnel?id=video"},
            ],
        }).encode()

        def fake_open(request, timeout=30):
            if request.full_url.startswith("https://cobalt.example/"):
                return api_response
            response = MagicMock()
            response.__enter__.return_value = response
            response.__exit__.return_value = False
            response.geturl.return_value = request.full_url
            if "photo" in request.full_url:
                response.headers = {"Content-Type": "image/jpeg"}
                response.read.side_effect = [b"\xff\xd8\xffphoto", b""]
            else:
                response.headers = {"Content-Type": "video/mp4"}
                response.read.side_effect = [b"0000ftypvideo", b""]
            return response

        with tempfile.TemporaryDirectory() as temp_dir, \
             patch("app.instagram_media.urlopen", return_value=api_response), \
             patch("app.instagram_media.build_opener") as build_opener:
            opener = MagicMock()
            opener.open.side_effect = lambda request, timeout=30: fake_open(request, timeout)
            build_opener.return_value = opener
            archive_path, count = download_instagram_post_media(
                "https://www.instagram.com/p/AbCd12345/",
                temp_dir,
                "https://cobalt.example",
                "test-key",
            )
            self.assertEqual(count, 2)
            with zipfile.ZipFile(archive_path) as archive:
                self.assertEqual(len(archive.namelist()), 2)
                self.assertTrue(any(name.endswith(".jpg") for name in archive.namelist()))
                self.assertTrue(any(name.endswith(".mp4") for name in archive.namelist()))


if __name__ == "__main__":
    unittest.main(verbosity=2)
