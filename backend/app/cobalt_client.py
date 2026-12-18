"""Client for Fetchly's configured, self-hosted Cobalt API."""
import json
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

MAX_MEDIA_BYTES = 100 * 1024 * 1024
REDIRECT_CODES = {301, 302, 303, 307, 308}


class CobaltAPIError(Exception):
    """Safe Cobalt integration error."""


def _is_allowed_media_url(media_url: str, cobalt_host: str) -> bool:
    try:
        parsed = urlsplit(media_url)
        host = (parsed.hostname or "").lower().rstrip(".")
        return (
            parsed.scheme == "https"
            and bool(host)
            and not parsed.username
            and not parsed.password
            and (host == cobalt_host or host.endswith(".cdninstagram.com"))
            and not parsed.fragment
        )
    except ValueError:
        return False


class _SafeMediaRedirectHandler(HTTPRedirectHandler):
    """Follow only HTTPS redirects to the configured Cobalt host or Instagram CDN."""
    def __init__(self, cobalt_host: str):
        super().__init__()
        self.cobalt_host = cobalt_host

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urljoin(req.full_url, newurl)
        if code not in REDIRECT_CODES or not _is_allowed_media_url(target, self.cobalt_host):
            raise CobaltAPIError("Cobalt returned a media redirect outside the allowed hosts.")
        return super().redirect_request(req, fp, code, msg, headers, target)


def request_cobalt_download(reel_url: str, api_url: str, api_token: str | None = None) -> dict:
    """Request a playable video for one public Instagram Reel."""
    parsed_api = urlsplit(api_url.strip())
    if (
        parsed_api.scheme != "https" or not parsed_api.hostname
        or parsed_api.username or parsed_api.password
        or parsed_api.query or parsed_api.fragment
    ):
        raise CobaltAPIError("Cobalt API URL must be a valid HTTPS base URL.")

    parsed_reel = urlsplit(reel_url.strip())
    if (
        parsed_reel.scheme not in {"http", "https"}
        or parsed_reel.hostname not in {"instagram.com", "www.instagram.com"}
        or parsed_reel.username or parsed_reel.password
        or not parsed_reel.path.strip("/").startswith("reel/")
    ):
        raise CobaltAPIError("Only public Instagram Reel URLs can be sent to Cobalt.")

    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "User-Agent": "Fetchly/0.3",
    }
    if api_token:
        headers["Authorization"] = f"Api-Key {api_token}"

    request = Request(
        api_url.rstrip("/") + "/",
        data=json.dumps({
            "url": reel_url.strip(),
            "downloadMode": "auto",
            "videoQuality": "1080",
            "filenameStyle": "basic",
        }).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urlopen(request, timeout=25) as response:
            payload = json.loads(response.read(256_000).decode("utf-8"))
    except HTTPError as exc:
        # Keep diagnostics deliberately narrow: never log response bodies, URLs,
        # request headers, API keys, or provider-supplied free-form messages.
        provider_code = None
        try:
            error_payload = json.loads(exc.read(64_000).decode("utf-8"))
            error_obj = error_payload.get("error") if isinstance(error_payload, dict) else None
            candidate = error_obj.get("code") if isinstance(error_obj, dict) else None
            if isinstance(candidate, str) and candidate.replace("_", "").replace("-", "").isalnum():
                provider_code = candidate[:64]
        except (ValueError, UnicodeDecodeError, AttributeError):
            pass
        if exc.code == 429:
            raise CobaltAPIError("The configured Cobalt service is rate-limited (HTTP 429).") from exc
        suffix = f" (HTTP {exc.code}" + (f", code={provider_code}" if provider_code else "") + ")"
        raise CobaltAPIError("The configured Cobalt service rejected the request" + suffix + ".") from exc
    except (URLError, TimeoutError, ValueError, UnicodeDecodeError) as exc:
        raise CobaltAPIError("The configured Cobalt service is temporarily unavailable.") from exc

    if not isinstance(payload, dict):
        raise CobaltAPIError("Cobalt returned an unsupported response.")

    status = payload.get("status")
    if status == "picker":
        # Cobalt can return a picker for posts containing multiple media items.
        # A Reel downloader must select an actual video, never a preview/photo.
        picker = payload.get("picker")
        if not isinstance(picker, list):
            raise CobaltAPIError("Cobalt returned an invalid media picker for this Reel.")
        video_items = [
            item for item in picker
            if isinstance(item, dict) and item.get("type") == "video"
            and isinstance(item.get("url"), str)
        ]
        for item in video_items:
            if _is_allowed_media_url(item["url"], parsed_api.hostname.lower()):
                return {"status": "picker", "url": item["url"], "filename": None}
        raise CobaltAPIError("Cobalt returned no playable video item for this Reel.")

    if status in {"tunnel", "redirect"}:
        media_url = payload.get("url")
        if not isinstance(media_url, str) or not _is_allowed_media_url(
            media_url, parsed_api.hostname.lower()
        ):
            raise CobaltAPIError("Cobalt returned a media URL outside the allowed hosts.")
        return {"status": status, "url": media_url, "filename": payload.get("filename")}
    if status == "local-processing":
        raise CobaltAPIError("Cobalt could not provide a direct media file for this Reel.")
    if status == "error":
        raise CobaltAPIError("Cobalt could not process this public Reel.")
    raise CobaltAPIError("Cobalt returned an unsupported response status.")


def download_with_cobalt(shortcode: str, temp_dir: str, api_url: str, api_token: str | None = None):
    """Download a Cobalt MP4, enforcing host, size, MP4, and audio checks."""
    from pathlib import Path
    from app.instagram_downloader import _validate_mp4

    reel_url = f"https://www.instagram.com/reel/{shortcode}/"
    result = request_cobalt_download(reel_url, api_url, api_token)
    media_url = result["url"]
    cobalt_host = urlsplit(api_url).hostname.lower()
    if not _is_allowed_media_url(media_url, cobalt_host):
        raise CobaltAPIError("Cobalt returned a media URL outside the allowed hosts.")

    media_request = Request(media_url, headers={"User-Agent": "Fetchly/0.3"}, method="GET")
    opener = build_opener(_SafeMediaRedirectHandler(cobalt_host))
    output_path = Path(temp_dir) / f"{shortcode}.mp4"
    total = 0
    try:
        with opener.open(media_request, timeout=30) as response, output_path.open("wb") as output:
            final_url = response.geturl()
            if not _is_allowed_media_url(final_url, cobalt_host):
                raise CobaltAPIError("Cobalt media response came from a disallowed host.")
            content_type = (response.headers.get("Content-Type") or "").lower()
            if "image/" in content_type or "text/html" in content_type:
                raise CobaltAPIError("Cobalt returned a preview image instead of a video.")
            while True:
                chunk = response.read(64 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_MEDIA_BYTES:
                    raise CobaltAPIError("The Reel exceeds Fetchly's 100 MB download limit.")
                output.write(chunk)
    except CobaltAPIError:
        output_path.unlink(missing_ok=True)
        raise
    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        output_path.unlink(missing_ok=True)
        raise CobaltAPIError("Cobalt media download failed.") from exc

    try:
        return _validate_mp4(output_path, temp_dir)
    except Exception as exc:
        output_path.unlink(missing_ok=True)
        raise CobaltAPIError("Cobalt did not return a valid MP4 containing an audio track.") from exc
