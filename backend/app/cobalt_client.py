"""Isolated client for a self-hosted or explicitly configured Cobalt API.

This module is intentionally not wired into the production Instagram fallback chain.
"""
import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


class CobaltAPIError(Exception):
    """Safe Cobalt API integration error."""


def _is_allowed_media_url(media_url: str, cobalt_host: str) -> bool:
    """Allow only this configured Cobalt host or Instagram's media CDN."""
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


def request_cobalt_download(reel_url: str, api_url: str, api_token: str | None = None) -> dict:
    """Ask a configured Cobalt API to process a public Reel; do not fetch returned media."""
    parsed_api = urlsplit(api_url.strip())
    if (
        parsed_api.scheme != "https"
        or not parsed_api.hostname
        or parsed_api.username
        or parsed_api.password
        or parsed_api.query
        or parsed_api.fragment
    ):
        raise CobaltAPIError("Cobalt API URL must be a valid HTTPS base URL.")

    parsed_reel = urlsplit(reel_url.strip())
    if (
        parsed_reel.scheme not in {"http", "https"}
        or parsed_reel.hostname not in {"instagram.com", "www.instagram.com"}
        or parsed_reel.username
        or parsed_reel.password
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
        with urlopen(request, timeout=20) as response:
            payload = json.loads(response.read(256_000).decode("utf-8"))
    except HTTPError as exc:
        if exc.code == 429:
            raise CobaltAPIError("The configured Cobalt service is rate-limited.") from exc
        raise CobaltAPIError("The configured Cobalt service rejected the request.") from exc
    except (URLError, TimeoutError, ValueError, UnicodeDecodeError) as exc:
        raise CobaltAPIError("The configured Cobalt service is temporarily unavailable.") from exc

    if not isinstance(payload, dict):
        raise CobaltAPIError("Cobalt returned an unsupported response.")

    status = payload.get("status")
    if status in {"tunnel", "redirect"}:
        media_url = payload.get("url")
        if not isinstance(media_url, str) or not _is_allowed_media_url(
            media_url, parsed_api.hostname.lower()
        ):
            raise CobaltAPIError("Cobalt returned a media URL outside the allowed hosts.")
        return {"status": status, "url": media_url, "filename": payload.get("filename")}

    if status == "local-processing":
        return {"status": status, "type": payload.get("type"), "service": payload.get("service")}

    if status == "picker":
        raise CobaltAPIError("Cobalt returned multiple media items; picker handling is not implemented.")

    if status == "error":
        raise CobaltAPIError("Cobalt could not process this public Reel.")

    raise CobaltAPIError("Cobalt returned an unsupported response status.")
