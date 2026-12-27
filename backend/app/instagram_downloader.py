import logging
import os
import re
import struct
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

import yt_dlp


logger = logging.getLogger(__name__)

INSTAGRAM_HOSTS = {"instagram.com", "www.instagram.com"}
SHORTCODE_PATTERN = re.compile(r"^[A-Za-z0-9_-]{5,20}$")
MAX_DOWNLOAD_BYTES = 100 * 1024 * 1024


class InstagramDownloadError(Exception):
    """A safe, user-facing Instagram download failure."""


def _iter_mp4_boxes(data: bytes):
    """Yield MP4 box type and payload, rejecting malformed box boundaries."""
    offset = 0
    while offset + 8 <= len(data):
        size, box_type = struct.unpack(">I4s", data[offset:offset + 8])
        header_size = 8
        if size == 1:
            if offset + 16 > len(data):
                return
            size = struct.unpack(">Q", data[offset + 8:offset + 16])[0]
            header_size = 16
        elif size == 0:
            size = len(data) - offset
        if size < header_size or offset + size > len(data):
            return
        yield box_type, data[offset + header_size:offset + size]
        offset += size


def _has_audio_track(video_path: Path) -> bool:
    """Inspect MP4 track metadata and return whether a sound track exists."""
    try:
        data = video_path.read_bytes()
    except OSError:
        return False

    for box_type, moov_payload in _iter_mp4_boxes(data):
        if box_type != b"moov":
            continue
        for child_type, trak_payload in _iter_mp4_boxes(moov_payload):
            if child_type != b"trak":
                continue
            for mdia_type, mdia_payload in _iter_mp4_boxes(trak_payload):
                if mdia_type != b"mdia":
                    continue
                for hdlr_type, hdlr_payload in _iter_mp4_boxes(mdia_payload):
                    if hdlr_type == b"hdlr" and len(hdlr_payload) >= 12:
                        if hdlr_payload[8:12] == b"soun":
                            return True
    return False


def _validate_mp4(video_path: Path, temp_dir: str) -> Path:
    """Reject unexpected, empty, or oversized output files."""
    if video_path.is_symlink() or not video_path.is_file():
        raise InstagramDownloadError("The downloaded file was not valid.")
    if video_path.resolve().parent != Path(temp_dir).resolve():
        raise InstagramDownloadError("The downloaded file path was not valid.")
    if video_path.suffix.lower() != ".mp4":
        raise InstagramDownloadError("The extractor did not provide an MP4 video.")
    size = video_path.stat().st_size
    if size <= 0 or size > MAX_DOWNLOAD_BYTES:
        raise InstagramDownloadError("The Reel is empty or exceeds the 100 MB limit.")
    if not _has_audio_track(video_path):
        raise InstagramDownloadError("The downloaded Reel does not contain an audio track.")
    return video_path


def _download_with_parthdl(shortcode: str, temp_dir: str) -> Path:
    """Prefer parth-dl's combined H.264/AAC public Reel renditions; no login."""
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
    return _validate_mp4(paths[0], temp_dir)


def _download_with_ytdlp(shortcode: str, temp_dir: str) -> Path:
    """Prefer a combined audio/video rendition; mux separate streams only as fallback."""
    output_template = str(Path(temp_dir) / "%(id)s.%(ext)s")
    options = {
        "format": "best[acodec!=none]/bestvideo*+bestaudio",
        "merge_output_format": "mp4",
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
        filename = info.get("filepath") or info.get("_filename")
        if not filename:
            downloads = info.get("requested_downloads") or []
            filename = downloads[0].get("filepath") if downloads else None
        if not filename:
            filename = ydl.prepare_filename(info)
        video_path = Path(filename)
        if video_path.suffix.lower() != ".mp4":
            candidate = video_path.with_suffix(".mp4")
            if candidate.is_file():
                video_path = candidate
    return _validate_mp4(video_path, temp_dir)


def _is_anonymous_access_limited(*errors: Exception) -> bool:
    """Identify common anonymous-access blocks without exposing provider details."""
    indicators = ("rate-limit", "rate limit", "too many requests", "http error 429",
                  "status code 429", "redirected to the login page")
    combined = " ".join(str(error).lower() for error in errors)
    return any(indicator in combined for indicator in indicators)


def _download_with_cobalt_retry(shortcode: str, temp_dir: str, api_url: str, api_key: str | None) -> Path:
    """Retry only transient Cobalt wake-up/network failures, never rate limits or bad links."""
    from app.cobalt_client import CobaltAPIError, download_with_cobalt

    retryable_markers = (
        "temporarily unavailable",
        "media download failed",
        "HTTP 502",
        "HTTP 503",
        "HTTP 504",
    )
    for attempt in range(3):
        try:
            return download_with_cobalt(shortcode, temp_dir, api_url, api_key)
        except CobaltAPIError as exc:
            is_retryable = any(marker in str(exc) for marker in retryable_markers)
            if not is_retryable or attempt == 2:
                raise
            # A sleeping Render instance may need a moment to finish starting.
            time.sleep(2 * (attempt + 1))
    raise InstagramDownloadError("Cobalt could not complete this Reel download.")


def download_public_reel(raw_url: str) -> tuple[Path, str]:
    """Download one public Reel without login; use configured Cobalt as final fallback."""
    stage = "url_validation"
    temp_dir = None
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
        errors = []
        # Apify is tried first when configured. It extracts a public Reel URL
        # and returns a CDN MP4; Fetchly still validates the MP4 and audio track.
        apify_token = os.getenv("APIFY_API_TOKEN", "").strip()
        if apify_token:
            stage = "apify_primary"
            try:
                from app.apify_client import ApifyAgeRestrictedError, download_with_apify
                video_path = download_with_apify(
                    shortcode,
                    temp_dir,
                    apify_token,
                    os.getenv("APIFY_ACTOR_ID", "apify~instagram-reel-scraper").strip(),
                )
                return video_path, temp_dir
            except ApifyAgeRestrictedError as exc:
                # An age-restricted result from Apify describes that provider's
                # access only. Continue through the other configured public-media
                # providers; another provider may still return a valid public MP4.
                errors.append(exc)
                logger.warning(
                    "Instagram Reel provider failed: stage=%s error_type=%s",
                    stage,
                    type(exc).__name__,
                )
            except Exception as exc:
                errors.append(exc)
                # ApifyAPIError messages are generated by our own client and are
                # deliberately sanitized; log only this known-safe exception text.
                # Never log arbitrary provider exceptions or request/media URLs.
                if type(exc).__name__ == "ApifyAPIError":
                    logger.warning(
                        "Instagram Reel provider failed: stage=%s error_type=%s reason=%s",
                        stage,
                        type(exc).__name__,
                        str(exc),
                    )
                else:
                    logger.warning(
                        "Instagram Reel provider failed: stage=%s error_type=%s",
                        stage,
                        type(exc).__name__,
                    )

        # Cobalt remains the next provider, followed by the existing extractors.
        # and avoids sending multiple sequential anonymous requests from this API
        # process before trying the same Reel through the other extractors.
        cobalt_api_url = os.getenv("COBALT_API_URL", "").strip()
        if cobalt_api_url:
            stage = "cobalt_primary"
            try:
                video_path = _download_with_cobalt_retry(
                    shortcode,
                    temp_dir,
                    cobalt_api_url,
                    os.getenv("COBALT_API_KEY"),
                )
                return video_path, temp_dir
            except Exception as exc:
                errors.append(exc)
                # CobaltAPIError messages are authored by our own client and contain
                # only fixed diagnostic text (never request headers, keys, or media URLs).
                # Do not log arbitrary exception strings from third-party extractors.
                if type(exc).__name__ == "CobaltAPIError":
                    logger.warning(
                        "Instagram Reel provider failed: stage=%s error_type=%s reason=%s",
                        stage,
                        type(exc).__name__,
                        str(exc),
                    )
                else:
                    logger.warning(
                        "Instagram Reel provider failed: stage=%s error_type=%s",
                        stage,
                        type(exc).__name__,
                    )

        stage = "parthdl_fallback"
        try:
            video_path = _download_with_parthdl(shortcode, temp_dir)
            return video_path, temp_dir
        except Exception as exc:
            errors.append(exc)

        stage = "ytdlp_fallback"
        try:
            video_path = _download_with_ytdlp(shortcode, temp_dir)
            return video_path, temp_dir
        except Exception as exc:
            errors.append(exc)

        logger.error(
            "Instagram Reel download failed: stage=%s exception_types=%s",
            stage,
            ",".join(type(error).__name__ for error in errors),
        )
        if _is_anonymous_access_limited(*errors):
            message = (
                "Instagram is temporarily limiting anonymous downloads from Fetchly's server. "
                "Please try again later; Fetchly does not require or accept your Instagram login."
            )
        else:
            message = (
                "Could not download this Reel with its audio. It may be private, unavailable, "
                "restricted, or temporarily rate-limited."
            )
        raise InstagramDownloadError(message)
    except InstagramDownloadError:
        if temp_dir:
            import shutil
            shutil.rmtree(temp_dir, ignore_errors=True)
        raise
    except Exception as exc:
        if temp_dir:
            import shutil
            shutil.rmtree(temp_dir, ignore_errors=True)
        logger.error(
            "Instagram Reel download failed: stage=%s exception_type=%s",
            stage,
            type(exc).__name__,
        )
        raise InstagramDownloadError(
            "Could not download this Reel. It may be private, unavailable, restricted, or temporarily rate-limited."
        ) from exc
