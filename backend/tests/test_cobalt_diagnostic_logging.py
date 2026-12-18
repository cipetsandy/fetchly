import tempfile
import unittest
from unittest.mock import patch

from app import instagram_downloader as downloader
from app.cobalt_client import CobaltAPIError


class CobaltDiagnosticLoggingTests(unittest.TestCase):
    def test_logs_safe_cobalt_reason_without_secrets_or_media_urls(self):
        with tempfile.TemporaryDirectory() as temp_dir, \
             patch.object(downloader.tempfile, "mkdtemp", return_value=temp_dir), \
             patch.dict("os.environ", {
                 "COBALT_API_URL": "https://cobalt.example",
                 "COBALT_API_KEY": "do-not-log-this-key",
             }), \
             patch("app.cobalt_client.download_with_cobalt", side_effect=CobaltAPIError(
                 "The configured Cobalt service is rate-limited."
             )), \
             patch.object(downloader, "_download_with_parthdl", side_effect=RuntimeError("blocked")), \
             patch.object(downloader, "_download_with_ytdlp", side_effect=RuntimeError("blocked")):
            with self.assertLogs(downloader.logger, level="WARNING") as captured:
                with self.assertRaises(downloader.InstagramDownloadError):
                    downloader.download_public_reel(
                        "https://www.instagram.com/reel/AbCd12345/"
                    )

        log_output = "\n".join(captured.output)
        self.assertIn("stage=cobalt_primary", log_output)
        self.assertIn("The configured Cobalt service is rate-limited.", log_output)
        self.assertNotIn("do-not-log-this-key", log_output)
        self.assertNotIn("cobalt.example", log_output)
        self.assertNotIn("instagram.com", log_output)


if __name__ == "__main__":
    unittest.main(verbosity=2)
