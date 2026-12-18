import json
import unittest
from unittest.mock import patch

from app.cobalt_client import CobaltAPIError, request_cobalt_download


class FakeResponse:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, _limit=-1):
        return self.payload


class CobaltPickerResponseTests(unittest.TestCase):
    def test_selects_video_item_from_picker_and_ignores_photo(self):
        payload = {
            "status": "picker",
            "picker": [
                {"type": "photo", "url": "https://cdninstagram.com/photo.jpg"},
                {"type": "video", "url": "https://cdninstagram.com/video.mp4"},
            ],
        }
        with patch("app.cobalt_client.urlopen", return_value=FakeResponse(payload)):
            result = request_cobalt_download(
                "https://www.instagram.com/reel/AbCd12345/",
                "https://cobalt.example",
            )

        self.assertEqual(result["status"], "picker")
        self.assertEqual(result["url"], "https://cdninstagram.com/video.mp4")

    def test_rejects_picker_without_video_instead_of_using_preview_photo(self):
        payload = {
            "status": "picker",
            "picker": [
                {"type": "photo", "url": "https://cdninstagram.com/preview.jpg"},
            ],
        }
        with patch("app.cobalt_client.urlopen", return_value=FakeResponse(payload)):
            with self.assertRaisesRegex(
                CobaltAPIError, "no playable video item"
            ):
                request_cobalt_download(
                    "https://www.instagram.com/reel/AbCd12345/",
                    "https://cobalt.example",
                )

    def test_rejects_video_picker_url_outside_allowed_hosts(self):
        payload = {
            "status": "picker",
            "picker": [
                {"type": "video", "url": "https://attacker.example/video.mp4"},
            ],
        }
        with patch("app.cobalt_client.urlopen", return_value=FakeResponse(payload)):
            with self.assertRaisesRegex(
                CobaltAPIError, "no playable video item"
            ):
                request_cobalt_download(
                    "https://www.instagram.com/reel/AbCd12345/",
                    "https://cobalt.example",
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
