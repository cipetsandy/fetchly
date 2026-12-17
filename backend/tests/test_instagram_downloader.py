import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException

from app import instagram_downloader as downloader
from app import routes


class InstagramDownloaderTests(unittest.TestCase):
    def test_parthdl_is_primary_audio_preserving_extractor(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            video_path = Path(temp_dir) / "reel.mp4"
            video_path.write_bytes(b"video-with-audio")

            fake_extractor = MagicMock()
            fake_extractor.get_info.return_value = {
                "entries": [{"kind": "video", "formats": [{"url": "https://cdn.example/reel"}]}]
            }
            fake_extractor.download.return_value = str(video_path)
            fake_module = SimpleNamespace(InstagramDownloader=MagicMock(return_value=fake_extractor))

            with patch.dict("sys.modules", {"parth_dl": fake_module}):
                result = downloader._download_with_parthdl("AbCd12345", temp_dir)

            self.assertEqual(result, video_path)
            fake_extractor.download.assert_called_once()

    def test_ytdlp_selects_audio_and_video_and_merges_mp4(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            video_path = Path(temp_dir) / "AbCd12345.mp4"
            video_path.write_bytes(b"merged-video-and-audio")

            fake_ydl = MagicMock()
            fake_ydl.__enter__.return_value = fake_ydl
            fake_ydl.__exit__.return_value = False
            fake_ydl.extract_info.return_value = {"filepath": str(video_path)}

            with patch.object(
                downloader.yt_dlp, "YoutubeDL", return_value=fake_ydl
            ) as youtube_dl:
                result = downloader._download_with_ytdlp("AbCd12345", temp_dir)

            self.assertEqual(result, video_path)
            options = youtube_dl.call_args.args[0]
            self.assertEqual(options["format"], "bestvideo*+bestaudio/best[acodec!=none]")
            self.assertEqual(options["merge_output_format"], "mp4")

    def test_ytdlp_is_used_when_parthdl_fails(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            video_path = Path(temp_dir) / "reel.mp4"
            video_path.write_bytes(b"video-with-audio")

            with patch.object(
                downloader.tempfile, "mkdtemp", return_value=temp_dir
            ), patch.object(
                downloader, "_download_with_parthdl", side_effect=RuntimeError("extractor unavailable")
            ), patch.object(
                downloader, "_download_with_ytdlp", return_value=video_path
            ) as ytdlp:
                result, returned_dir = downloader.download_public_reel(
                    "https://www.instagram.com/reel/AbCd12345/"
                )

            self.assertEqual(result, video_path)
            self.assertEqual(returned_dir, temp_dir)
            ytdlp.assert_called_once_with("AbCd12345", temp_dir)

    def test_does_not_return_silent_instaloader_direct_video_fallback(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.object(
                downloader.tempfile, "mkdtemp", return_value=temp_dir
            ), patch.object(
                downloader, "_download_with_parthdl", side_effect=RuntimeError("failed")
            ), patch.object(
                downloader, "_download_with_ytdlp", side_effect=RuntimeError("failed")
            ):
                with self.assertRaises(downloader.InstagramDownloadError) as caught:
                    downloader.download_public_reel(
                        "https://www.instagram.com/reel/AbCd12345/"
                    )

            self.assertIn("with its audio", str(caught.exception))

    def test_rejects_non_instagram_host_before_extraction(self):
        with patch.object(downloader, "_download_with_parthdl") as parthdl:
            with self.assertRaises(downloader.InstagramDownloadError):
                downloader.download_public_reel("https://example.com/reel/AbCd12345/")
        parthdl.assert_not_called()

    def test_rejects_non_reel_path_before_extraction(self):
        with patch.object(downloader, "_download_with_parthdl") as parthdl:
            with self.assertRaises(downloader.InstagramDownloadError):
                downloader.download_public_reel("https://www.instagram.com/p/AbCd12345/")
        parthdl.assert_not_called()

    def test_rejects_oversized_output(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            video_path = Path(temp_dir) / "reel.mp4"
            video_path.write_bytes(b"123456789")
            with patch.object(downloader, "MAX_DOWNLOAD_BYTES", 8):
                with self.assertRaises(downloader.InstagramDownloadError):
                    downloader._validate_mp4(video_path, temp_dir)


class InstagramRouteTests(unittest.IsolatedAsyncioTestCase):
    async def test_download_route_returns_mp4_with_cleanup_task(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            video_path = Path(temp_dir) / "sample.mp4"
            video_path.write_bytes(b"video")

            with patch.object(
                routes,
                "run_in_threadpool",
                new=AsyncMock(return_value=(video_path, temp_dir)),
            ):
                response = await routes.instagram_download(
                    routes.InspectRequest(
                        url="https://www.instagram.com/reel/AbCd12345/"
                    )
                )

            self.assertEqual(response.media_type, "video/mp4")
            self.assertEqual(response.filename, "fetchly-instagram-reel.mp4")
            self.assertIsNotNone(response.background)

    async def test_download_route_maps_download_error_to_422(self):
        with patch.object(
            routes,
            "run_in_threadpool",
            new=AsyncMock(
                side_effect=downloader.InstagramDownloadError("Unavailable Reel")
            ),
        ):
            with self.assertRaises(HTTPException) as caught:
                await routes.instagram_download(
                    routes.InspectRequest(
                        url="https://www.instagram.com/reel/AbCd12345/"
                    )
                )

        self.assertEqual(caught.exception.status_code, 422)
        self.assertEqual(caught.exception.detail, "Unavailable Reel")


if __name__ == "__main__":
    unittest.main(verbosity=2)
