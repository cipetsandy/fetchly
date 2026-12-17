import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException

from app import instagram_downloader as downloader
from app import routes


class FakeResponse:
    def __init__(self, chunks=(), headers=None):
        self.headers = headers or {}
        self.chunks = chunks
        self.closed = False

    def raise_for_status(self):
        pass

    def iter_content(self, chunk_size):
        yield from self.chunks

    def close(self):
        self.closed = True


class InstagramDownloaderTests(unittest.TestCase):
    def setUp(self):
        self.loader = MagicMock()
        self.loader.context = MagicMock()
        self.post = SimpleNamespace(
            is_video=True,
            video_url="https://cdn.example/video.mp4",
        )
        self.loader_patch = patch.object(
            downloader.instaloader, "Instaloader", return_value=self.loader
        )
        self.loader_patch.start()
        self.addCleanup(self.loader_patch.stop)

        self.post_patch = patch.object(
            downloader.Post, "from_shortcode", return_value=self.post
        )
        self.post_patch.start()
        self.addCleanup(self.post_patch.stop)

    def test_valid_public_reel_streams_mp4(self):
        response = FakeResponse([b"video-", b"bytes"])
        self.loader.context.get_raw.return_value = response

        path, temp_dir = downloader.download_public_reel(
            "https://www.instagram.com/reel/AbCd12345/"
        )
        self.addCleanup(lambda: shutil.rmtree(temp_dir, ignore_errors=True))

        self.assertEqual(path.read_bytes(), b"video-bytes")
        self.assertEqual(path.suffix, ".mp4")
        self.assertTrue(response.closed)
        self.loader.context.get_raw.assert_called_once_with(self.post.video_url)

    def test_login_required_uses_anonymous_ytdlp_fallback(self):
        login_error = type("LoginRequiredException", (Exception,), {})
        self.post_patch.stop()
        self.post_patch = patch.object(
            downloader.Post, "from_shortcode", side_effect=login_error("login required")
        )
        self.post_patch.start()
        self.addCleanup(self.post_patch.stop)

        with tempfile.TemporaryDirectory() as temp_dir:
            video_path = Path(temp_dir) / "AbCd12345.mp4"
            video_path.write_bytes(b"video")
            with patch.object(downloader.tempfile, "mkdtemp", return_value=temp_dir):
                with patch.object(downloader, "_download_with_ytdlp", return_value=video_path) as fallback:
                    path, returned_dir = downloader.download_public_reel(
                        "https://www.instagram.com/reel/AbCd12345/"
                    )
        self.assertEqual(path, video_path)
        self.assertEqual(returned_dir, temp_dir)
        fallback.assert_called_once_with("AbCd12345", temp_dir)

    def test_parthdl_is_used_when_ytdlp_fails(self):
        login_error = type("LoginRequiredException", (Exception,), {})
        self.post_patch.stop()
        self.post_patch = patch.object(
            downloader.Post, "from_shortcode", side_effect=login_error("login required")
        )
        self.post_patch.start()
        self.addCleanup(self.post_patch.stop)

        with tempfile.TemporaryDirectory() as temp_dir:
            video_path = Path(temp_dir) / "AbCd12345.mp4"
            video_path.write_bytes(b"video")
            with patch.object(downloader.tempfile, "mkdtemp", return_value=temp_dir):
                with patch.object(
                    downloader, "_download_with_ytdlp", side_effect=RuntimeError("blocked")
                ) as ytdlp:
                    with patch.object(
                        downloader, "_download_with_parthdl", return_value=video_path
                    ) as parthdl:
                        path, returned_dir = downloader.download_public_reel(
                            "https://www.instagram.com/reel/AbCd12345/"
                        )

        self.assertEqual(path, video_path)
        self.assertEqual(returned_dir, temp_dir)
        ytdlp.assert_called_once_with("AbCd12345", temp_dir)
        parthdl.assert_called_once_with("AbCd12345", temp_dir)

    def test_rejects_content_length_over_limit(self):
        response = FakeResponse(
            [], {"Content-Length": str(downloader.MAX_DOWNLOAD_BYTES + 1)}
        )
        self.loader.context.get_raw.return_value = response

        with self.assertRaises(downloader.InstagramDownloadError):
            downloader.download_public_reel(
                "https://www.instagram.com/reel/AbCd12345/"
            )
        self.assertTrue(response.closed)

    def test_rejects_stream_over_limit(self):
        response = FakeResponse([b"12345", b"67890"])
        self.loader.context.get_raw.return_value = response

        with patch.object(downloader, "MAX_DOWNLOAD_BYTES", 8):
            with self.assertRaises(downloader.InstagramDownloadError):
                downloader.download_public_reel(
                    "https://www.instagram.com/reel/AbCd12345/"
                )
        self.assertTrue(response.closed)

    def test_rejects_empty_video(self):
        response = FakeResponse([])
        self.loader.context.get_raw.return_value = response

        with self.assertRaises(downloader.InstagramDownloadError):
            downloader.download_public_reel(
                "https://www.instagram.com/reel/AbCd12345/"
            )
        self.assertTrue(response.closed)

    def test_rejects_non_instagram_host_before_network(self):
        with self.assertRaises(downloader.InstagramDownloadError):
            downloader.download_public_reel("https://example.com/reel/AbCd12345/")
        self.loader.context.get_raw.assert_not_called()

    def test_rejects_non_reel_path_before_network(self):
        with self.assertRaises(downloader.InstagramDownloadError):
            downloader.download_public_reel(
                "https://www.instagram.com/p/AbCd12345/"
            )
        self.loader.context.get_raw.assert_not_called()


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
