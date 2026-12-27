import shutil
import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException

from app import instagram_downloader as downloader
from app import routes


def make_mp4(with_audio=True):
    def box(kind, payload):
        return struct.pack(">I4s", len(payload) + 8, kind) + payload

    tracks = []
    if with_audio:
        handler = b"\x00\x00\x00\x00" + b"\x00\x00\x00\x00" + b"soun" + b"\x00" * 12
        tracks.append(box(b"trak", box(b"mdia", box(b"hdlr", handler))))
    return box(b"ftyp", b"isom\x00\x00\x02\x00isom") + box(b"moov", b"".join(tracks))


class InstagramDownloaderTests(unittest.TestCase):
    def test_detects_audio_track_in_mp4(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            audio_file = Path(temp_dir) / "audio.mp4"
            silent_file = Path(temp_dir) / "silent.mp4"
            audio_file.write_bytes(make_mp4(with_audio=True))
            silent_file.write_bytes(make_mp4(with_audio=False))
            self.assertTrue(downloader._has_audio_track(audio_file))
            self.assertFalse(downloader._has_audio_track(silent_file))

    def test_rejects_valid_mp4_without_audio_track(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            silent_file = Path(temp_dir) / "silent.mp4"
            silent_file.write_bytes(make_mp4(with_audio=False))
            with self.assertRaisesRegex(
                downloader.InstagramDownloadError, "does not contain an audio track"
            ):
                downloader._validate_mp4(silent_file, temp_dir)

    def test_parthdl_is_primary_audio_preserving_extractor(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            video_path = Path(temp_dir) / "reel.mp4"
            video_path.write_bytes(make_mp4(with_audio=True))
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
            video_path.write_bytes(make_mp4(with_audio=True))
            fake_ydl = MagicMock()
            fake_ydl.__enter__.return_value = fake_ydl
            fake_ydl.__exit__.return_value = False
            fake_ydl.extract_info.return_value = {"filepath": str(video_path)}
            with patch.object(downloader.yt_dlp, "YoutubeDL", return_value=fake_ydl) as youtube_dl:
                result = downloader._download_with_ytdlp("AbCd12345", temp_dir)
            self.assertEqual(result, video_path)
            options = youtube_dl.call_args.args[0]
            self.assertEqual(options["format"], "best[acodec!=none]/bestvideo*+bestaudio")
            self.assertEqual(options["merge_output_format"], "mp4")

    def test_ytdlp_is_used_when_parthdl_fails(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            video_path = Path(temp_dir) / "reel.mp4"
            video_path.write_bytes(make_mp4(with_audio=True))
            with patch.object(downloader.tempfile, "mkdtemp", return_value=temp_dir), patch.object(
                downloader, "_download_with_parthdl", side_effect=RuntimeError("extractor unavailable")
            ), patch.object(downloader, "_download_with_ytdlp", return_value=video_path) as ytdlp:
                result, returned_dir = downloader.download_public_reel("https://www.instagram.com/reel/AbCd12345/")
            self.assertEqual(result, video_path)
            self.assertEqual(returned_dir, temp_dir)
            ytdlp.assert_called_once_with("AbCd12345", temp_dir)

    def test_identifies_common_anonymous_access_limits(self):
        self.assertTrue(downloader._is_anonymous_access_limited(
            RuntimeError("HTTP Error 429: Too Many Requests"),
            RuntimeError("redirected to the login page"),
        ))
        self.assertFalse(downloader._is_anonymous_access_limited(RuntimeError("unsupported media format")))

    def test_rate_limit_returns_clear_no_login_message(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.object(downloader.tempfile, "mkdtemp", return_value=temp_dir), patch.object(
                downloader, "_download_with_parthdl", side_effect=RuntimeError("HTTP Error 429: Too Many Requests")
            ), patch.object(downloader, "_download_with_ytdlp", side_effect=RuntimeError("redirected to the login page")):
                with self.assertRaises(downloader.InstagramDownloadError) as caught:
                    downloader.download_public_reel("https://www.instagram.com/reel/AbCd12345/")
            self.assertIn("limiting anonymous downloads", str(caught.exception))
            self.assertIn("does not require", str(caught.exception))

    def test_age_restricted_apify_result_still_tries_other_providers(self):
        from app.apify_client import ApifyAgeRestrictedError
        message = (
            "This Reel is age-restricted (18+) and cannot be downloaded anonymously. "
            "Please try another public Reel."
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            video_path = Path(temp_dir) / "reel.mp4"
            video_path.write_bytes(make_mp4(with_audio=True))
            with (
                patch.object(downloader.tempfile, "mkdtemp", return_value=temp_dir),
                patch.dict("os.environ", {"APIFY_API_TOKEN": "test-token", "COBALT_API_URL": "https://cobalt.example"}),
                patch("app.apify_client.download_with_apify", side_effect=ApifyAgeRestrictedError(message)),
                patch.object(downloader, "_download_with_cobalt_retry", return_value=video_path) as cobalt,
                patch.object(downloader, "_download_with_parthdl") as parthdl,
                patch.object(downloader, "_download_with_ytdlp") as ytdlp,
            ):
                result, returned_dir = downloader.download_public_reel(
                    "https://www.instagram.com/reel/AbCd12345/"
                )
        self.assertEqual(result, video_path)
        self.assertEqual(returned_dir, temp_dir)
        cobalt.assert_called_once()
        parthdl.assert_not_called()
        ytdlp.assert_not_called()

    def test_does_not_return_silent_instaloader_direct_video_fallback(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.object(downloader.tempfile, "mkdtemp", return_value=temp_dir), patch.object(
                downloader, "_download_with_parthdl", side_effect=RuntimeError("failed")
            ), patch.object(downloader, "_download_with_ytdlp", side_effect=RuntimeError("failed")):
                with self.assertRaises(downloader.InstagramDownloadError) as caught:
                    downloader.download_public_reel("https://www.instagram.com/reel/AbCd12345/")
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
            video_path.write_bytes(make_mp4(with_audio=True))
            with patch.object(routes, "run_in_threadpool", new=AsyncMock(return_value=(video_path, temp_dir))):
                response = await routes.instagram_download(
                    routes.InspectRequest(url="https://www.instagram.com/reel/AbCd12345/")
                )
            self.assertEqual(response.media_type, "video/mp4")
            self.assertEqual(response.filename, "fetchly-instagram-reel.mp4")
            self.assertIsNotNone(response.background)

    async def test_download_route_maps_download_error_to_422(self):
        with patch.object(routes, "run_in_threadpool", new=AsyncMock(
            side_effect=downloader.InstagramDownloadError("Unavailable Reel")
        )):
            with self.assertRaises(HTTPException) as caught:
                await routes.instagram_download(
                    routes.InspectRequest(url="https://www.instagram.com/reel/AbCd12345/")
                )
        self.assertEqual(caught.exception.status_code, 422)
        self.assertEqual(caught.exception.detail, "Unavailable Reel")


class CobaltClientTests(unittest.TestCase):
    def test_posts_audio_video_request_and_parses_tunnel_response(self):
        import json
        response = MagicMock()
        response.__enter__.return_value = response
        response.__exit__.return_value = False
        response.read.return_value = json.dumps({
            "status": "tunnel", "url": "https://cobalt.example/tunnel?id=abc", "filename": "reel.mp4",
        }).encode()
        with patch.object(downloader, "logger"):
            with patch("app.cobalt_client.urlopen", return_value=response) as open_url:
                from app import cobalt_client
                result = cobalt_client.request_cobalt_download(
                    "https://www.instagram.com/reel/AbCd12345/", "https://cobalt.example", "test-token"
                )
        self.assertEqual(result["status"], "tunnel")
        request = open_url.call_args.args[0]
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.get_header("Accept"), "application/json")
        self.assertEqual(request.get_header("Authorization"), "Api-Key test-token")
        body = json.loads(request.data.decode())
        self.assertEqual(body["downloadMode"], "auto")
        self.assertEqual(body["videoQuality"], "1080")

    def test_rejects_non_https_cobalt_api(self):
        from app import cobalt_client
        with self.assertRaises(cobalt_client.CobaltAPIError):
            cobalt_client.request_cobalt_download("https://www.instagram.com/reel/AbCd12345/", "http://cobalt.example")

    def test_rejects_non_instagram_reel_before_network_request(self):
        from app import cobalt_client
        with patch("app.cobalt_client.urlopen") as open_url:
            with self.assertRaises(cobalt_client.CobaltAPIError):
                cobalt_client.request_cobalt_download("https://example.com/reel/AbCd12345/", "https://cobalt.example")
        open_url.assert_not_called()

    def test_rejects_invalid_media_url_from_cobalt(self):
        import json
        from app import cobalt_client
        for media_url in ("file:///etc/passwd", "https://127.0.0.1/private", "https://evil.example/video.mp4"):
            response = MagicMock()
            response.__enter__.return_value = response
            response.__exit__.return_value = False
            response.read.return_value = json.dumps({"status": "redirect", "url": media_url}).encode()
            with patch("app.cobalt_client.urlopen", return_value=response):
                with self.assertRaises(cobalt_client.CobaltAPIError):
                    cobalt_client.request_cobalt_download("https://www.instagram.com/reel/AbCd12345/", "https://cobalt.example")

    def test_accepts_instagram_media_cdn_redirect(self):
        import json
        from app import cobalt_client
        response = MagicMock()
        response.__enter__.return_value = response
        response.__exit__.return_value = False
        response.read.return_value = json.dumps({
            "status": "redirect",
            "url": "https://scontent-den2-1.cdninstagram.com/video.mp4?token=test",
            "filename": "reel.mp4",
        }).encode()
        with patch("app.cobalt_client.urlopen", return_value=response):
            result = cobalt_client.request_cobalt_download("https://www.instagram.com/reel/AbCd12345/", "https://cobalt.example")
        self.assertEqual(result["status"], "redirect")

    def test_reports_picker_without_playable_video(self):
        import json
        from app import cobalt_client
        response = MagicMock()
        response.__enter__.return_value = response
        response.__exit__.return_value = False
        response.read.return_value = json.dumps({"status": "picker", "picker": []}).encode()
        with patch("app.cobalt_client.urlopen", return_value=response):
            with self.assertRaisesRegex(cobalt_client.CobaltAPIError, "no playable video item"):
                cobalt_client.request_cobalt_download("https://www.instagram.com/reel/AbCd12345/", "https://cobalt.example")


class CobaltFallbackIntegrationTests(unittest.TestCase):
    def test_cobalt_is_used_after_parthdl_and_ytdlp_fail(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            video_path = Path(temp_dir) / "reel.mp4"
            video_path.write_bytes(make_mp4(with_audio=True))
            with patch.object(downloader.tempfile, "mkdtemp", return_value=temp_dir), \
                 patch.object(downloader, "_download_with_parthdl", side_effect=RuntimeError("blocked")), \
                 patch.object(downloader, "_download_with_ytdlp", side_effect=RuntimeError("blocked")), \
                 patch.dict("os.environ", {"COBALT_API_URL": "https://cobalt.example", "COBALT_API_KEY": "private-test-key"}), \
                 patch("app.cobalt_client.download_with_cobalt", return_value=video_path) as cobalt:
                result, returned_dir = downloader.download_public_reel("https://www.instagram.com/reel/AbCd12345/")
            self.assertEqual(result, video_path)
            self.assertEqual(returned_dir, temp_dir)
            cobalt.assert_called_once_with("AbCd12345", temp_dir, "https://cobalt.example", "private-test-key")

    def test_cobalt_is_skipped_when_not_configured(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.object(downloader.tempfile, "mkdtemp", return_value=temp_dir), \
                 patch.object(downloader, "_download_with_parthdl", side_effect=RuntimeError("blocked")), \
                 patch.object(downloader, "_download_with_ytdlp", side_effect=RuntimeError("blocked")), \
                 patch.dict("os.environ", {}, clear=True), \
                 patch("app.cobalt_client.download_with_cobalt") as cobalt:
                with self.assertRaises(downloader.InstagramDownloadError):
                    downloader.download_public_reel("https://www.instagram.com/reel/AbCd12345/")
            cobalt.assert_not_called()

    def test_cobalt_download_rejects_image_preview_and_does_not_return_it(self):
        from app import cobalt_client
        response = MagicMock()
        response.__enter__.return_value = response
        response.__exit__.return_value = False
        response.geturl.return_value = "https://cobalt.example/tunnel?id=abc"
        response.headers = {"Content-Type": "image/jpeg"}
        response.read.return_value = b"not a video"
        opener = MagicMock()
        opener.open.return_value = response
        with tempfile.TemporaryDirectory() as temp_dir, \
             patch.object(cobalt_client, "request_cobalt_download", return_value={
                 "status": "tunnel", "url": "https://cobalt.example/tunnel?id=abc",
             }), \
             patch.object(cobalt_client, "build_opener", return_value=opener):
            with self.assertRaises(cobalt_client.CobaltAPIError):
                cobalt_client.download_with_cobalt("AbCd12345", temp_dir, "https://cobalt.example", "token")
            self.assertFalse((Path(temp_dir) / "AbCd12345.mp4").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
