import re
import shutil
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

import instaloader
from instaloader import Post


INSTAGRAM_HOSTS = {"instagram.com", "www.instagram.com"}
SHORTCODE_PATTERN = re.compile(r"^[A-Za-z0-9_-]{5,20}$")
MAX_DOWNLOAD_BYTES = 100 * 1024 * 1024


class InstagramDownloadError(Exception):
    """A safe, user-facing Instagram download failure."""


def download_public_reel(raw_url: str) -> tuple[Path, str]:
    """Download one public Reel to a temporary folder; no login/session is used."""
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
                dirname_pattern=str(Path(temp_dir) / "{target}"),
                filename_pattern="{shortcode}",
                download_pictures=False,
                download_videos=True,
                download_video_thumbnails=False,
                download_geotags=False,
                download_comments=False,
                save_metadata=False,
                compress_json=False,
                post_metadata_txt_pattern="",
                quiet=True,
            )
            loader.context.request_timeout = 15
            loader.context.max_connection_attempts = 1

            post = Post.from_shortcode(loader.context, shortcode)
            if not post.is_video:
                raise InstagramDownloadError("This link does not point to a video Reel.")

            loader.download_post(post, target="fetchly-download")
            candidates = [
                item for item in Path(temp_dir, "fetchly-download").rglob("*")
                if item.is_file() and item.suffix.lower() in {".mp4", ".mov"}
            ]
            if not candidates:
                raise InstagramDownloadError("Instagram did not provide a downloadable video for this Reel.")

            video_path = max(candidates, key=lambda item: item.stat().st_size)
            size = video_path.stat().st_size
            if size <= 0:
                raise InstagramDownloadError("The downloaded video file is empty.")
            if size > MAX_DOWNLOAD_BYTES:
                raise InstagramDownloadError("This Reel is too large to download right now (100 MB limit).")

            return video_path, temp_dir
        except Exception:
            shutil.rmtree(temp_dir, ignore_errors=True)
            raise
    except InstagramDownloadError:
        raise
    except Exception as exc:
        # Do not expose internal library/network details to public API callers.
        raise InstagramDownloadError(
            "Could not download this Reel. It may be private, unavailable, restricted, or temporarily rate-limited."
        ) from exc
