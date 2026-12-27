"""Apify Instagram Reel scraper client.

Uses the actor only for public Reel URLs. The API token is read from the
server environment and is never logged or returned to clients.
"""
import json
import logging
import re
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

logger = logging.getLogger(__name__)

MAX_MEDIA_BYTES = 100 * 1024 * 1024
CHUNK_SIZE = 64 * 1024


class ApifyAPIError(Exception):
    """Safe Apify provider error."""


class ApifyAgeRestrictedError(ApifyAPIError):
    """The requested Reel is explicitly marked as age-restricted."""


def _safe_actor_error_details(raw: bytes, api_token: str, shortcode: str) -> tuple[str, str]:
    """Extract only short, sanitized error fields from an Apify error response."""
    try:
        payload = json.loads(raw[:8192].decode("utf-8", errors="replace"))
    except (ValueError, UnicodeDecodeError):
        return "non_json_response", "Apify returned a non-JSON error response."

    if not isinstance(payload, dict):
        return "unknown", "Apify returned an error response."

    error = payload.get("error")
    if isinstance(error, dict):
        error_type = error.get("type") or error.get("name") or "unknown"
        message = error.get("message") or payload.get("message") or ""
    else:
        error_type = payload.get("type") or payload.get("name") or "unknown"
        message = payload.get("message") or ""

    def clean(value: object, fallback: str) -> str:
        text = str(value or fallback)
        text = text.replace(api_token, "[redacted-token]") if api_token else text
        text = text.replace(shortcode, "[redacted-shortcode]") if shortcode else text
        text = re.sub(r"(?i)bearer\s+\S+", "Bearer [redacted]", text)
        text = re.sub(r"https?://\S+", "[redacted-url]", text)
        text = re.sub(r"[\r\n\t]+", " ", text)
        text = re.sub(r"[^a-zA-Z0-9 _.,:;(){}\[\]/-]", "?", text)
        return text[:240]

    return clean(error_type, "unknown"), clean(message, "No provider message supplied.")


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
            "username": [reel_url],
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
        try:
            error_body = exc.read(8192)
        except OSError:
            error_body = b""
        error_type, error_message = _safe_actor_error_details(
            error_body, api_token, shortcode
        )
        logger.warning(
            "Apify actor request failed: http_status=%s actor_error_type=%s actor_message=%s",
            exc.code,
            error_type,
            error_message,
        )
        if exc.code == 429:
            raise ApifyAPIError("Apify usage limit reached.") from exc
        raise ApifyAPIError(f"Apify actor request failed (HTTP {exc.code}).") from exc
    except (URLError, TimeoutError, ValueError, UnicodeDecodeError, OSError) as exc:
        logger.warning(
            "Apify actor request failed: failure_type=%s",
            type(exc).__name__,
        )
        raise ApifyAPIError("Apify actor is temporarily unavailable.") from exc

    if not isinstance(items, list) or not items:
        logger.warning(
            "Apify actor returned no dataset items: result_type=%s item_count=%s",
            type(items).__name__,
            len(items) if isinstance(items, list) else "not_a_list",
        )
        raise ApifyAPIError("Apify did not return a public Reel result.")
    return items


def download_with_apify(shortcode: str, temp_dir: str, api_token: str, actor_id: str):
    """Fetch the actor's MP4 URL and download it to Fetchly's temporary directory."""
    items = _actor_items(shortcode, api_token, actor_id)
    item = next((entry for entry in items if isinstance(entry, dict)), None)
    if not item:
        raise ApifyAPIError("Apify returned an invalid Reel result.")

    try:
        restricted_age = int(item.get("restricted_age") or 0)
    except (TypeError, ValueError):
        restricted_age = 0
    if item.get("error") == "restricted_page" and restricted_age >= 18:
        raise ApifyAgeRestrictedError(
            "This Reel is age-restricted (18+) and cannot be downloaded anonymously. "
            "Please try another public Reel."
        )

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
        logger.warning(
            "Apify media download failed: failure_type=%s",
            type(exc).__name__,
        )
        raise ApifyAPIError("Apify media download failed.") from exc

    from app.instagram_downloader import _validate_mp4
    try:
        return _validate_mp4(output_path, temp_dir)
    except Exception as exc:
        output_path.unlink(missing_ok=True)
        logger.warning(
            "Apify MP4 validation failed: failure_type=%s",
            type(exc).__name__,
        )
        raise ApifyAPIError("Apify did not return a valid MP4 containing an audio track.") from exc
