"""Experimental anonymous public Instagram HTML extractor.

This module is intentionally isolated from production routes. It makes one
unauthenticated request to a public /p/ or /reel/ page and parses media URLs
already exposed in the returned HTML. It does not use cookies, login sessions,
private endpoints, or a third-party extraction API.

Instagram may change its page markup or restrict automated access at any time.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

MAX_PAGE_BYTES = 3 * 1024 * 1024
SHORTCODE_RE = re.compile(r"^[A-Za-z0-9_-]{5,20}$")
INSTAGRAM_HOSTS = {"instagram.com", "www.instagram.com"}
MEDIA_HOST_SUFFIXES = (".cdninstagram.com", ".fbcdn.net")


class PublicInstagramProbeError(Exception):
    """A safe, user-facing error from the experimental public-page probe."""


@dataclass(frozen=True)
class PublicMedia:
    kind: str
    url: str


class _MetaParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.meta: dict[str, str] = {}
        self.scripts: list[str] = []
        self._in_script = False
        self._script_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {key.lower(): value for key, value in attrs if value is not None}
        if tag.lower() == "meta":
            key = (values.get("property") or values.get("name") or "").lower()
            content = values.get("content")
            if key and content:
                self.meta[key] = content
        elif tag.lower() == "script":
            self._in_script = True
            self._script_parts = []

    def handle_data(self, data: str) -> None:
        if self._in_script:
            self._script_parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "script" and self._in_script:
            self.scripts.append("".join(self._script_parts))
            self._script_parts = []
            self._in_script = False


def canonical_public_url(raw_url: str) -> str:
    try:
        parsed = urlsplit(raw_url.strip())
        host = (parsed.hostname or "").lower().rstrip(".")
        _ = parsed.port
    except ValueError as exc:
        raise PublicInstagramProbeError("Please provide a valid Instagram link.") from exc
    if (
        parsed.scheme not in {"http", "https"}
        or host not in INSTAGRAM_HOSTS
        or parsed.username
        or parsed.password
    ):
        raise PublicInstagramProbeError("Only public Instagram post and Reel links are supported.")
    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) != 2 or parts[0].lower() not in {"p", "reel", "reels"}:
        raise PublicInstagramProbeError("Only public Instagram /p/ and /reel/ links are supported.")
    if not SHORTCODE_RE.fullmatch(parts[1]):
        raise PublicInstagramProbeError("The Instagram link contains an invalid post ID.")
    kind = "reel" if parts[0].lower() in {"reel", "reels"} else "p"
    return f"https://www.instagram.com/{kind}/{parts[1]}/"


def _safe_media_url(value: object) -> str | None:
    if not isinstance(value, str) or not value.startswith("https://"):
        return None
    try:
        parsed = urlsplit(value)
        host = (parsed.hostname or "").lower().rstrip(".")
        _ = parsed.port
    except ValueError:
        return None
    if parsed.username or parsed.password or parsed.fragment:
        return None
    if not any(host.endswith(suffix) for suffix in MEDIA_HOST_SUFFIXES):
        return None
    return value


def _first_url(value: object) -> str | None:
    if isinstance(value, list):
        for item in value:
            found = _first_url(item)
            if found:
                return found
    elif isinstance(value, dict):
        # Instagram nests image candidates under image_versions2.candidates.
        for key in ("url", "src", "candidates", "additional_candidates"):
            found = _first_url(value.get(key))
            if found:
                return found
    return _safe_media_url(value)


def _media_from_node(node: dict) -> PublicMedia | None:
    is_video = node.get("is_video") is True
    if is_video:
        video = _first_url(node.get("video_url")) or _first_url(node.get("video_versions"))
        if video:
            return PublicMedia("video", video)
        return None

    image = (
        _first_url(node.get("display_url"))
        or _first_url(node.get("image_versions2"))
        or _first_url(node.get("display_resources"))
        or _first_url(node.get("thumbnail_src"))
    )
    if image:
        return PublicMedia("photo", image)
    return None


def _walk_media(value: object, output: list[PublicMedia]) -> None:
    if isinstance(value, dict):
        # Carousel children are traversed in their original order.
        children = value.get("carousel_media")
        if isinstance(children, list):
            for child in children:
                if isinstance(child, dict):
                    media = _media_from_node(child)
                    if media:
                        output.append(media)
                    else:
                        _walk_media(child, output)

        sidecar = value.get("edge_sidecar_to_children")
        edges = sidecar.get("edges") if isinstance(sidecar, dict) else None
        if isinstance(edges, list):
            for edge in edges:
                node = edge.get("node") if isinstance(edge, dict) else None
                if isinstance(node, dict):
                    media = _media_from_node(node)
                    if media:
                        output.append(media)
                    else:
                        _walk_media(node, output)

        if not isinstance(children, list) and not isinstance(edges, list):
            media = _media_from_node(value)
            if media:
                output.append(media)

        for key, child in value.items():
            if key not in {"carousel_media", "edge_sidecar_to_children"}:
                _walk_media(child, output)
    elif isinstance(value, list):
        for child in value:
            _walk_media(child, output)


def parse_public_page(html: str, requested_url: str) -> list[PublicMedia]:
    """Extract ordered media candidates from public HTML without authentication."""
    canonical = canonical_public_url(requested_url)
    is_reel = "/reel/" in canonical
    parser = _MetaParser()
    parser.feed(html)

    media: list[PublicMedia] = []
    seen: set[tuple[str, str]] = set()
    for script in parser.scripts:
        if not script.strip():
            continue
        try:
            payload = json.loads(script)
        except (json.JSONDecodeError, TypeError):
            continue
        found: list[PublicMedia] = []
        _walk_media(payload, found)
        for item in found:
            key = (item.kind, item.url)
            if key not in seen:
                media.append(item)
                seen.add(key)

    if is_reel:
        # A Reel cover image is not a playable Reel. Never report it as a success.
        media = [item for item in media if item.kind == "video"]

    if not media:
        video = _safe_media_url(
            parser.meta.get("og:video:secure_url") or parser.meta.get("og:video")
        )
        if video:
            media.append(PublicMedia("video", video))
        elif not is_reel:
            image = _safe_media_url(
                parser.meta.get("og:image") or parser.meta.get("twitter:image")
            )
            if image:
                media.append(PublicMedia("photo", image))

    if not media:
        if is_reel:
            raise PublicInstagramProbeError(
                "Instagram exposed no playable Reel video URL; a cover image alone is not a successful extraction."
            )
        raise PublicInstagramProbeError(
            "Instagram did not expose public media in this page response. It may require login or be temporarily unavailable."
        )
    return media


class _InstagramRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        resolved_url = urljoin(req.full_url, newurl)
        target = urlsplit(resolved_url)
        host = (target.hostname or "").lower().rstrip(".")
        if target.scheme != "https" or host not in INSTAGRAM_HOSTS:
            raise PublicInstagramProbeError("Instagram redirected the public-page request to an unsupported host.")
        return super().redirect_request(req, fp, code, msg, headers, resolved_url)


def probe_public_instagram(raw_url: str, timeout: int = 15) -> list[PublicMedia]:
    """Fetch and parse a public page with no cookies or account credentials."""
    canonical = canonical_public_url(raw_url)
    request = Request(
        canonical,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; FetchlyPublicProbe/0.1)",
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "en-US,en;q=0.8",
        },
        method="GET",
    )
    opener = build_opener(_InstagramRedirects())
    try:
        with opener.open(request, timeout=timeout) as response:
            final = urlsplit(response.geturl())
            if final.scheme != "https" or (final.hostname or "").lower() not in INSTAGRAM_HOSTS:
                raise PublicInstagramProbeError("Instagram returned an unsupported page redirect.")
            body = response.read(MAX_PAGE_BYTES + 1)
    except PublicInstagramProbeError:
        raise
    except HTTPError as exc:
        if exc.code in {401, 403, 429}:
            raise PublicInstagramProbeError(
                "Instagram did not allow anonymous access to this public page."
            ) from exc
        raise PublicInstagramProbeError("Instagram could not return this public page.") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise PublicInstagramProbeError("Instagram is temporarily unreachable. Please try again later.") from exc

    if len(body) > MAX_PAGE_BYTES:
        raise PublicInstagramProbeError("Instagram's page response exceeded the prototype size limit.")
    try:
        html = body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise PublicInstagramProbeError("Instagram returned an unreadable page response.") from exc
    return parse_public_page(html, canonical)
