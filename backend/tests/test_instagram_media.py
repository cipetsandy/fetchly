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
        class FakeResponse:
            def __init__(self, body, url, content_type="application/json"):
                self.body = body
                self.url = url
                self.headers = {"Content-Type": content_type}

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def geturl(self):
                return self.url

            def read(self, size=-1):
                if not self.body:
                    return b""
                chunk, self.body = self.body, b""
                return chunk

        picker = {
            "status": "picker",
            "picker": [
                {"type": "photo", "url": "https://cobalt.example/tunnel?id=photo"},
                {"type": "video", "url": "https://cobalt.example/tunnel?id=video"},
            ],
        }

        def api_open(request, timeout=30):
            return FakeResponse(json.dumps(picker).encode(), "https://cobalt.example/")

        def media_open(request, timeout=30):
            if "photo" in request.full_url:
                return FakeResponse(bytes.fromhex("ffd8ff") + b"photo", request.full_url, "image/jpeg")
            return FakeResponse(b"0000ftypvideo", request.full_url, "video/mp4")

        with (
            tempfile.TemporaryDirectory() as temp_dir,
            patch("app.instagram_media.urlopen", side_effect=api_open),
            patch("app.instagram_media.build_opener") as build_opener,
        ):
            opener = MagicMock()
            opener.open.side_effect = media_open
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
