"""Anonymous public Instagram post media bundle via the configured Cobalt instance.

Only public /p and /reel URLs are accepted. Media URLs are restricted to the
configured Cobalt host and Instagram CDN; downloads are bounded and packaged
as a ZIP so carousel items remain individually selectable.
"""
import json
import re
import zipfile
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

MAX_ITEMS = 20
MAX_TOTAL_BYTES = 100 * 1024 * 1024
CHUNK_SIZE = 64 * 1024
SHORTCODE_RE = re.compile(r"^[A-Za-z0-9_-]{5,20}$")


class InstagramMediaError(Exception):
    """Safe error for public Instagram post media downloads."""

class _MediaRedirectHandler(HTTPRedirectHandler):
    """Validate every redirect before following it."""
    def __init__(self, cobalt_host: str):
        super().__init__()
        self.cobalt_host = cobalt_host

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urljoin(req.full_url, newurl)
        if code not in {301, 302, 303, 307, 308} or not _allowed_url(target, self.cobalt_host):
            raise InstagramMediaError("The media provider redirected to a disallowed host.")
        return super().redirect_request(req, fp, code, msg, headers, target)



def _allowed_url(value: str, cobalt_host: str) -> bool:
    try:
        parsed = urlsplit(value)
        host = (parsed.hostname or "").lower().rstrip(".")
        return (
            parsed.scheme == "https" and bool(host)
            and not parsed.username and not parsed.password
            and (host == cobalt_host or host.endswith(".cdninstagram.com"))
            and not parsed.fragment
        )
    except ValueError:
        return False


def _validate_post_url(raw_url: str) -> str:
    try:
        parsed = urlsplit(raw_url.strip())
        host = (parsed.hostname or "").lower()
        _ = parsed.port
    except ValueError as exc:
        raise InstagramMediaError("Please provide a valid Instagram post link.") from exc
    if (
        parsed.scheme not in {"http", "https"}
        or host not in {"instagram.com", "www.instagram.com"}
        or parsed.username or parsed.password
    ):
        raise InstagramMediaError("Please provide a valid public Instagram post link.")
    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) != 2 or parts[0].lower() not in {"p", "reel"} or not SHORTCODE_RE.fullmatch(parts[1]):
        raise InstagramMediaError("Only public Instagram post and Reel links are supported here.")
    return f"https://www.instagram.com/{parts[0].lower()}/{parts[1]}/"


def _extension(media_type: str, content_type: str, data: bytes) -> str:
    mime = content_type.split(";", 1)[0].strip().lower()
    if data.startswith(b"\\xff\\xd8\\xff") or mime == "image/jpeg":
        return ".jpg"
    if data.startswith(b"\\x89PNG\\r\\n\\x1a\\n") or mime == "image/png":
        return ".png"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP" or mime == "image/webp":
        return ".webp"
    if data[4:8] == b"ftyp" or mime in {"video/mp4", "application/mp4"}:
        return ".mp4"
    if media_type == "gif" and (data.startswith(b"GIF87a") or data.startswith(b"GIF89a")):
        return ".gif"
    raise InstagramMediaError("Instagram returned an unsupported or invalid media file.")


def _download_item(media_url: str, cobalt_host: str, temp_dir: Path, index: int,
                   media_type: str, remaining: int) -> tuple[Path, int]:
    if not _allowed_url(media_url, cobalt_host):
        raise InstagramMediaError("The media provider returned a disallowed download URL.")
    request = Request(media_url, headers={"User-Agent": "Fetchly/0.3"}, method="GET")
    total = 0
    chunks = []
    opener = build_opener(_MediaRedirectHandler(cobalt_host))
    try:
        with opener.open(request, timeout=30) as response:
            final_url = response.geturl()
            if not _allowed_url(final_url, cobalt_host):
                raise InstagramMediaError("The media provider redirected to a disallowed host.")
            content_type = (response.headers.get("Content-Type") or "").lower()
            if "text/html" in content_type or "application/json" in content_type:
                raise InstagramMediaError("The provider returned a webpage instead of media.")
            while True:
                chunk = response.read(CHUNK_SIZE)
                if not chunk:
                    break
                total += len(chunk)
                if total > remaining:
                    raise InstagramMediaError("The post exceeds Fetchly's 100 MB total download limit.")
                chunks.append(chunk)
    except InstagramMediaError:
        raise
    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        raise InstagramMediaError("A media item could not be downloaded. Please try again.") from exc
    data = b"".join(chunks)
    if not data:
        raise InstagramMediaError("The provider returned an empty media item.")
    ext = _extension(media_type, content_type, data)
    path = temp_dir / f"fetchly-item-{index:02d}{ext}"
    path.write_bytes(data)
    return path, total


def download_instagram_post_media(raw_url: str, temp_dir: str,
                                  api_url: str, api_key: str | None = None) -> tuple[Path, int]:
    """Download public post/carousel media from Cobalt into a bounded ZIP archive."""
    canonical_url = _validate_post_url(raw_url)
    try:
        parsed_api = urlsplit(api_url.strip())
    except ValueError as exc:
        raise InstagramMediaError("Fetchly's media service is not configured correctly.") from exc
    if (
        parsed_api.scheme != "https" or not parsed_api.hostname
        or parsed_api.username or parsed_api.password
        or parsed_api.query or parsed_api.fragment
    ):
        raise InstagramMediaError("Fetchly's media service is not configured correctly.")
    cobalt_host = parsed_api.hostname.lower()
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "User-Agent": "Fetchly/0.3",
    }
    if api_key:
        headers["Authorization"] = f"Api-Key {api_key}"
    request = Request(
        api_url.rstrip("/") + "/",
        data=json.dumps({
            "url": canonical_url,
            "downloadMode": "auto",
            "videoQuality": "1080",
            "filenameStyle": "basic",
        }).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urlopen(request, timeout=30) as response:
            payload = json.loads(response.read(256_000).decode("utf-8"))
    except HTTPError as exc:
        if exc.code == 429:
            raise InstagramMediaError("Instagram or the media service is temporarily rate-limited.") from exc
        raise InstagramMediaError("The media service could not process this public post.") from exc
    except (URLError, TimeoutError, ValueError, UnicodeDecodeError) as exc:
        raise InstagramMediaError("The media service is temporarily unavailable.") from exc
    if not isinstance(payload, dict):
        raise InstagramMediaError("The media service returned an unsupported response.")

    status = payload.get("status")
    if status == "picker":
        raw_items = payload.get("picker")
        if not isinstance(raw_items, list) or not raw_items:
            raise InstagramMediaError("No downloadable media items were found in this post.")
        if len(raw_items) > MAX_ITEMS:
            raise InstagramMediaError("This post has too many items for one Fetchly download.")
        items = raw_items
    elif status in {"tunnel", "redirect"}:
        items = [{"type": "unknown", "url": payload.get("url")}]
    elif status == "error":
        raise InstagramMediaError("Instagram could not provide this public post's media.")
    elif status == "local-processing":
        raise InstagramMediaError("This post needs a media format that Fetchly does not support yet.")
    else:
        raise InstagramMediaError("The media service returned an unsupported response.")

    directory = Path(temp_dir)
    downloaded = []
    total_bytes = 0
    for index, item in enumerate(items, start=1):
        if not isinstance(item, dict) or not isinstance(item.get("url"), str):
            raise InstagramMediaError("The media service returned an invalid item.")
        media_path, size = _download_item(
            item["url"], cobalt_host, directory, index,
            str(item.get("type") or "unknown"), MAX_TOTAL_BYTES - total_bytes,
        )
        total_bytes += size
        downloaded.append(media_path)

    archive_path = directory / "fetchly-instagram-media.zip"
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for media_path in downloaded:
            archive.write(media_path, arcname=media_path.name)
    return archive_path, len(downloaded)
