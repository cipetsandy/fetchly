import logging
import re
import shutil
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

import instaloader
import yt_dlp
from instaloader import Post


logger = logging.getLogger(__name__)

INSTAGRAM_HOSTS = {"instagram.com", "www.instagram.com"}
SHORTCODE_PATTERN = re.compile(r"^[A-Za-z0-9_-]{5,20}$")
MAX_DOWNLOAD_BYTES = 100 * 1024 * 1024
DOWNLOAD_CHUNK_BYTES = 64 * 1024


class InstagramDownloadError(Exception):
    """A safe, user-facing Instagram download failure."""


def _download_with_ytdlp(shortcode: str, temp_dir: str) -> Path:
    """Try yt-dlp's anonymous public Reel extractor; never load cookies."""
    output_template = str(Path(temp_dir) / "%(id)s.%(ext)s")
    options = {
        "format": "best[ext=mp4]/best",
        "outtmpl": output_template,
        "max_filesize": MAX_DOWNLOAD_BYTES,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "retries": 1,
        "socket_timeout": 15,
    }
    reel_url = f"https://www.instagram.com/reel/{shortcode}/"
    with yt_dlp.YoutubeDL(options) as ydl:
        info = ydl.extract_info(reel_url, download=True)
        if not info:
            raise InstagramDownloadError("Instagram did not return a downloadable video.")
        downloads = info.get("requested_downloads") or []
        filename = downloads[0].get("filepath") if downloads else None
        video_path = Path(filename) if filename else Path(ydl.prepare_filename(info))

    # Do not allow an unexpected path, non-MP4 output, or oversized file.
    if video_path.resolve().parent != Path(temp_dir).resolve():
        raise InstagramDownloadError("The downloaded file path was not valid.")
    if video_path.suffix.lower() != ".mp4" or not video_path.is_file():
        raise InstagramDownloadError("Instagram did not provide an MP4 video.")
    if video_path.stat().st_size <= 0 or video_path.stat().st_size > MAX_DOWNLOAD_BYTES:
        raise InstagramDownloadError("The Reel is empty or exceeds the 100 MB limit.")
    return video_path


def _download_with_parthdl(shortcode: str, temp_dir: str) -> Path:
    """Try the independently tested anonymous parth-dl extractor; no cookies."""
    from parth_dl import InstagramDownloader

    reel_url = f"https://www.instagram.com/reel/{shortcode}/"
    extractor = InstagramDownloader(verbose=False, rate_limit=True, quiet=True)
    info = extractor.get_info(reel_url)
    video_entries = [
        entry for entry in (info.get("entries") or [])
        if entry.get("kind") == "video" and entry.get("formats")
    ]
    if not video_entries:
        raise InstagramDownloadError("No playable public Reel video was found.")

    result = extractor.download(
        reel_url,
        output_path=temp_dir,
        output_mode="directory",
        info=info,
    )
    results = result if isinstance(result, list) else [result]
    paths = [Path(item) for item in results if item]
    if len(paths) != 1:
        raise InstagramDownloadError("The extractor did not return exactly one video.")

    video_path = paths[0]
    if video_path.is_symlink() or not video_path.is_file():
        raise InstagramDownloadError("The downloaded file was not valid.")
    if video_path.resolve().parent != Path(temp_dir).resolve():
        raise InstagramDownloadError("The downloaded file path was not valid.")
    if video_path.suffix.lower() != ".mp4":
        raise InstagramDownloadError("The extractor did not provide an MP4 video.")
    size = video_path.stat().st_size
    if size <= 0 or size > MAX_DOWNLOAD_BYTES:
        raise InstagramDownloadError("The Reel is empty or exceeds the 100 MB limit.")
    return video_path


def download_public_reel(raw_url: str) -> tuple[Path, str]:
    """Download one public Reel without an Instagram login or saved session."""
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
            try:
                post = Post.from_shortcode(loader.context, shortcode)
            except Exception as exc:
                # Instaloader may require login even for public posts. Try a
                # separate anonymous extractor only for that specific failure.
                if type(exc).__name__ != "LoginRequiredException":
                    raise
                stage = "ytdlp_fallback"
                try:
                    video_path = _download_with_ytdlp(shortcode, temp_dir)
                except Exception:
                    stage = "parthdl_fallback"
                    video_path = _download_with_parthdl(shortcode, temp_dir)
                return video_path, temp_dir

            if not post.is_video or not post.video_url:
                raise InstagramDownloadError("This link does not point to an accessible video Reel.")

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
