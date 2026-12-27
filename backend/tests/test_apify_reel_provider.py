import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.instagram_downloader import download_public_reel


class ApifyProviderOrderTests(unittest.TestCase):
    def test_apify_is_tried_before_cobalt_when_configured(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            expected = Path(temp_dir) / "reel.mp4"
            with patch.dict(os.environ, {
                "APIFY_API_TOKEN": "test-token",
                "COBALT_API_URL": "https://cobalt.example",
            }), patch("tempfile.mkdtemp", return_value=temp_dir), \
                 patch("app.apify_client.download_with_apify", return_value=expected) as apify, \
                 patch("app.cobalt_client.download_with_cobalt") as cobalt, \
                 patch("app.instagram_downloader._download_with_parthdl") as parthdl, \
                 patch("app.instagram_downloader._download_with_ytdlp") as ytdlp:
                video_path, returned_dir = download_public_reel(
                    "https://www.instagram.com/reel/AbCd12345/"
                )

        self.assertEqual(video_path, expected)
        self.assertEqual(returned_dir, temp_dir)
        apify.assert_called_once()
        cobalt.assert_not_called()
        parthdl.assert_not_called()
        ytdlp.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
