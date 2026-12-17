import logging
import re
import shutil
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

import instaloader
from instaloader import Post


logger = logging.getLogger(__name__)

INSTAGRAM_HOSTS = {"instagram.com", "www.instagram.com"}
SHORTCODE_PATTERN = re.compile(r"^[A-Za-z0-9_-]{5,20}$")
MAX_DOWNLOAD_BYTES = 100 * 1024 * 1024
DOWNLOAD_CHUNK_BYTES = 64 * 1024


class InstagramDownloadError(Exception):
    """A safe, user-facing Instagram download failure."""


def download_public_reel(raw_url: str) -> tuple[Path, str]:
    """Stream one public Reel to a temporary MP4; no login/session is used."""
    stage = "url_validation"
    try:
        parsed = urlsplit(raw_url.strip())
        if (
            parsed.scheme not in {"http", "https"}
            or parsed.hostname not in INSTAGRAM_HOSTS
            or parsed.username
            or parsed.password
        ):
            raise InstagramDownloadError("Please provide a valid Instagram Reel link.")

        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) != 2 or parts[0].lower() != "reel":
            raise InstagramDownloadError("For now, only Instagram Reel links are supported.")

        shortcode = parts[1]
        if not SHORTCODE_PATTERN.fullmatch(shortcode):
            raise InstagramDownloadError("The Instagram Reel link is not valid.")

        temp_dir = tempfile.mkdtemp(prefix="fetchly-instagram-")
        try:
            loader = instaloader.Instaloader(
                download_pictures=False,
                download_videos=False,
                download_video_thumbnails=False,
                download_geotags=False,
                download_comments=False,
                save_metadata=False,
                compress_json=False,
                quiet=True,
            )
            loader.context.request_timeout = 15
            loader.context.max_connection_attempts = 1

            stage = "post_lookup"
            post = Post.from_shortcode(loader.context, shortcode)
            if not post.is_video or not post.video_url:
                raise InstagramDownloadError("This link does not point to an accessible video Reel.")

            # Stream in bounded chunks so oversized videos are rejected before
            # the complete file is written to disk.
            stage = "video_request"
            response = loader.context.get_raw(post.video_url)
            try:
                response.raise_for_status()
                content_length = response.headers.get("Content-Length")
                if content_length:
                    try:
                        if int(content_length) > MAX_DOWNLOAD_BYTES:
                            raise InstagramDownloadError(
                                "This Reel is too large to download (100 MB limit)."
                            )
                    except ValueError:
                        pass

                video_path = Path(temp_dir) / f"{shortcode}.mp4"
                total_bytes = 0
                stage = "video_stream"
                with video_path.open("wb") as output:
                    for chunk in response.iter_content(chunk_size=DOWNLOAD_CHUNK_BYTES):
                        if not chunk:
                            continue
                        total_bytes += len(chunk)
                        if total_bytes > MAX_DOWNLOAD_BYTES:
                            raise InstagramDownloadError(
                                "This Reel is too large to download (100 MB limit)."
                            )
                        output.write(chunk)

                if total_bytes <= 0:
                    raise InstagramDownloadError("Instagram returned an empty video file.")

                return video_path, temp_dir
            finally:
                response.close()
        except Exception:
            shutil.rmtree(temp_dir, ignore_errors=True)
            raise
    except InstagramDownloadError:
        raise
    except Exception as exc:
        # Log only a stage, exception class, and optional HTTP status. Never log
        # the supplied URL, shortcode, response body, or exception message.
        response = getattr(exc, "response", None)
        status_code = getattr(response, "status_code", None)
        logger.error(
            "Instagram Reel download failed: stage=%s exception_type=%s http_status=%s",
            stage,
            type(exc).__name__,
            status_code if status_code is not None else "unknown",
        )
        raise InstagramDownloadError(
            "Could not download this Reel. It may be private, unavailable, restricted, or temporarily rate-limited."
        ) from exc
