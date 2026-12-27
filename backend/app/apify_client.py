"""Apify Instagram Reel scraper client.

Uses the actor only for public Reel URLs. The API token is read from the
server environment and is never logged or returned to clients.
"""
import json
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

MAX_MEDIA_BYTES = 100 * 1024 * 1024
CHUNK_SIZE = 64 * 1024


class ApifyAPIError(Exception):
    """Safe Apify provider error."""


def _allowed_cdn_url(value: str) -> bool:
    try:
        parsed = urlsplit(value)
        host = (parsed.hostname or "").lower().rstrip(".")
        return (
            parsed.scheme == "https"
            and host.endswith(".cdninstagram.com")
            and not parsed.username
            and not parsed.password
            and not parsed.fragment
        )
    except ValueError:
        return False


class _InstagramCDNRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        from urllib.parse import urljoin
        target = urljoin(req.full_url, newurl)
        if not _allowed_cdn_url(target):
            raise ApifyAPIError("Apify media redirected outside Instagram's CDN.")
        return super().redirect_request(req, fp, code, msg, headers, target)


def _actor_items(shortcode: str, api_token: str, actor_id: str) -> list:
    actor = quote(actor_id.replace("/", "~"), safe="~")
    endpoint = (
        f"https://api.apify.com/v2/acts/{actor}/run-sync-get-dataset-items"
        "?waitForFinish=120&timeout=120&memory=256"
    )
    reel_url = f"https://www.instagram.com/reel/{shortcode}/"
    request = Request(
        endpoint,
        data=json.dumps({
            "directUrls": [reel_url],
            "resultsLimit": 1,
        }).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "Fetchly/0.3",
        },
        method="POST",
    )
    try:
        from urllib.request import urlopen
        with urlopen(request, timeout=135) as response:
            raw = response.read(2 * 1024 * 1024 + 1)
        if len(raw) > 2 * 1024 * 1024:
            raise ApifyAPIError("Apify returned an unexpectedly large result.")
        items = json.loads(raw.decode("utf-8"))
    except HTTPError as exc:
        if exc.code == 429:
            raise ApifyAPIError("Apify usage limit reached.") from exc
        raise ApifyAPIError(f"Apify actor request failed (HTTP {exc.code}).") from exc
    except (URLError, TimeoutError, ValueError, UnicodeDecodeError, OSError) as exc:
        raise ApifyAPIError("Apify actor is temporarily unavailable.") from exc

    if not isinstance(items, list) or not items:
        raise ApifyAPIError("Apify did not return a public Reel result.")
    return items


def download_with_apify(shortcode: str, temp_dir: str, api_token: str, actor_id: str):
    """Fetch the actor's MP4 URL and download it to Fetchly's temporary directory."""
    items = _actor_items(shortcode, api_token, actor_id)
    item = next((entry for entry in items if isinstance(entry, dict)), None)
    if not item:
        raise ApifyAPIError("Apify returned an invalid Reel result.")

    media_url = item.get("videoUrl") or item.get("video_url")
    if not isinstance(media_url, str) or not _allowed_cdn_url(media_url):
        raise ApifyAPIError("Apify did not return a valid Instagram video URL.")

    output_path = Path(temp_dir) / f"{shortcode}.mp4"
    total = 0
    request = Request(media_url, headers={"User-Agent": "Fetchly/0.3"}, method="GET")
    opener = build_opener(_InstagramCDNRedirectHandler())
    try:
        with opener.open(request, timeout=45) as response, output_path.open("wb") as output:
            if not _allowed_cdn_url(response.geturl()):
                raise ApifyAPIError("Apify media response came from a disallowed host.")
            content_type = (response.headers.get("Content-Type") or "").lower()
            if "text/html" in content_type or "image/" in content_type:
                raise ApifyAPIError("Apify returned a preview instead of a video.")
            while True:
                chunk = response.read(CHUNK_SIZE)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_MEDIA_BYTES:
                    raise ApifyAPIError("The Reel exceeds Fetchly's 100 MB download limit.")
                output.write(chunk)
    except ApifyAPIError:
        output_path.unlink(missing_ok=True)
        raise
    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        output_path.unlink(missing_ok=True)
        raise ApifyAPIError("Apify media download failed.") from exc

    from app.instagram_downloader import _validate_mp4
    try:
        return _validate_mp4(output_path, temp_dir)
    except Exception as exc:
        output_path.unlink(missing_ok=True)
        raise ApifyAPIError("Apify did not return a valid MP4 containing an audio track.") from exc
