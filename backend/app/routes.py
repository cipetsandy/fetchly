from io import BytesIO
from urllib.parse import urlencode, urlsplit
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, Field

from app.instagram_downloader import InstagramDownloadError, download_public_reel
from app.instagram_rate_limit import (
    InstagramRateLimitActive,
    check_instagram_reel_cooldown,
    is_anonymous_rate_limit_error,
    start_instagram_reel_cooldown,
)
from app.instagram_media import InstagramMediaError, download_instagram_post_media
import os
import shutil
import tempfile

router = APIRouter(tags=["media"])

# Hostnames only. This endpoint classifies links; it does not fetch remote URLs.
PLATFORMS = {
    "instagram.com": "Instagram",
    "youtube.com": "YouTube",
    "youtu.be": "YouTube",
    "tiktok.com": "TikTok",
    "facebook.com": "Facebook",
    "fb.watch": "Facebook",
    "x.com": "X",
    "twitter.com": "X",
    "pinterest.com": "Pinterest",
}

MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_IMAGE_PIXELS = 20_000_000
ALLOWED_IMAGE_FORMATS = {"JPEG", "PNG", "WEBP"}


class InspectRequest(BaseModel):
    url: str = Field(min_length=8, max_length=2048)


def platform_for(hostname: str) -> str | None:
    host = hostname.lower().rstrip(".")
    for domain, platform in PLATFORMS.items():
        if host == domain or host.endswith("." + domain):
            return platform
    return None


def instagram_content_type(path: str) -> str:
    """Classify common Instagram URL paths without fetching or scraping content."""
    parts = [part for part in path.split("/") if part]
    if not parts:
        return "profile"
    first = parts[0].lower()
    if first in {"reel", "reels"}:
        return "reel"
    if first == "p":
        return "post"
    if first == "tv":
        return "igtv_video"
    if first == "stories":
        if len(parts) > 1 and parts[1].lower() == "highlights":
            return "highlight"
        return "story"
    if first in {"explore", "accounts", "direct"}:
        return "other"
    if len(parts) == 1:
        return "profile"
    return "other"


@router.post("/inspect", summary="Validate and identify a supported public media URL")
async def inspect_link(payload: InspectRequest):
    raw_url = payload.url.strip()

    try:
        parsed = urlsplit(raw_url)
        hostname = parsed.hostname
        _ = parsed.port
    except ValueError:
        raise HTTPException(status_code=422, detail="Please provide a valid URL.")

    if parsed.scheme not in {"http", "https"} or not hostname:
        raise HTTPException(
            status_code=422,
            detail="URL must start with http:// or https:// and include a hostname.",
        )

    if parsed.username or parsed.password:
        raise HTTPException(status_code=422, detail="URLs containing login credentials are not accepted.")

    platform = platform_for(hostname)
    if not platform:
        return {
            "valid": True,
            "supported_platform": False,
            "platform": None,
            "content_type": "unknown",
            "download_available": False,
            "status": "platform_not_supported",
            "message": "This platform is not supported yet.",
        }

    content_type = instagram_content_type(parsed.path) if platform == "Instagram" else "unknown"
    reel_download_supported = platform == "Instagram" and content_type == "reel"
    post_media_download_supported = platform == "Instagram" and content_type in {"post", "reel"}
    return {
        "valid": True,
        "supported_platform": True,
        "platform": platform,
        "content_type": content_type,
        "download_available": reel_download_supported,
        "media_download_available": post_media_download_supported,
        "status": "download_enabled" if reel_download_supported else "integration_not_enabled",
        "message": (
            "This public Instagram Reel or post can be submitted for download. Availability may still depend on Instagram access and rate limits."
            if post_media_download_supported
            else "The link and content type were identified. Downloads are not enabled for this content type yet."
        ),
    }


def fetch_instagram_oembed(post_url: str) -> dict:
    """Fetch Meta's official oEmbed response for front-end embedding only."""
    endpoint = "https://graph.facebook.com/v27.0/instagram_oembed"
    query = urlencode({"url": post_url, "omitscript": "false", "maxwidth": "500"})
    request = Request(
        f"{endpoint}?{query}",
        headers={"User-Agent": "Fetchly/0.3 (+https://www.fetchly.in)"},
        method="GET",
    )
    try:
        with urlopen(request, timeout=12) as response:
            import json
            data = json.loads(response.read(512_000).decode("utf-8"))
    except HTTPError as exc:
        raise HTTPException(
            status_code=422,
            detail="Instagram could not provide an embed for this link. It may be private, unavailable, or have embeds disabled.",
        ) from exc
    except (URLError, TimeoutError, ValueError, UnicodeDecodeError) as exc:
        raise HTTPException(
            status_code=502,
            detail="Instagram preview is temporarily unavailable. Please try again later.",
        ) from exc

    if not isinstance(data, dict) or not isinstance(data.get("html"), str):
        raise HTTPException(
            status_code=422,
            detail="Instagram did not return an embeddable preview for this link.",
        )

    return {
        "provider_name": data.get("provider_name", "Instagram"),
        "type": data.get("type", "rich"),
        "width": data.get("width"),
        "preview_url": f"https://www.instagram.com{urlsplit(post_url).path.rstrip('/')}/embed/",
        "preview_available": True,
        "download_available": False,
        "message": "Official Instagram preview is available. This is an embed, not a downloadable media file.",
    }


@router.post("/instagram/preview", summary="Load an official Instagram post or Reel embed")
async def instagram_preview(payload: InspectRequest):
    raw_url = payload.url.strip()
    try:
        parsed = urlsplit(raw_url)
        hostname = parsed.hostname
        _ = parsed.port
    except ValueError:
        raise HTTPException(status_code=422, detail="Please provide a valid Instagram URL.")

    if (
        parsed.scheme not in {"http", "https"}
        or not hostname
        or platform_for(hostname) != "Instagram"
        or parsed.username
        or parsed.password
    ):
        raise HTTPException(status_code=422, detail="Please provide a valid Instagram post or Reel URL.")

    content_type = instagram_content_type(parsed.path)
    if content_type not in {"post", "reel", "igtv_video"}:
        raise HTTPException(
            status_code=422,
            detail="Official previews are currently supported for Instagram posts and Reels, not profiles or Stories.",
        )

    slug = parsed.path.rstrip("/")
    canonical_url = f"https://www.instagram.com{slug}/"
    return await run_in_threadpool(fetch_instagram_oembed, canonical_url)


@router.post("/instagram/download", summary="Download a public Instagram Reel video")
async def instagram_download(payload: InspectRequest):
    """Download a public Reel without account login; only use content you may download."""
    try:
        check_instagram_reel_cooldown()
    except InstagramRateLimitActive as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc

    try:
        video_path, temp_dir = await run_in_threadpool(download_public_reel, payload.url)
    except InstagramDownloadError as exc:
        if is_anonymous_rate_limit_error(exc):
            start_instagram_reel_cooldown()
            raise HTTPException(status_code=429, detail=str(exc)) from exc
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return FileResponse(
        path=video_path,
        media_type="video/mp4",
        filename="fetchly-instagram-reel.mp4",
        background=BackgroundTask(shutil.rmtree, temp_dir, ignore_errors=True),
    )


@router.post("/instagram/media-download", summary="Download public Instagram post or carousel media as ZIP")
async def instagram_media_download(payload: InspectRequest):
    """Package public post/carousel items returned by the configured Cobalt instance."""
    api_url = os.getenv("COBALT_API_URL", "").strip()
    if not api_url:
        raise HTTPException(status_code=503, detail="Instagram photo and carousel downloads are not configured yet.")
    temp_dir = None
    try:
        temp_dir = tempfile.mkdtemp(prefix="fetchly-instagram-media-")
        archive_path, item_count = await run_in_threadpool(
            download_instagram_post_media,
            payload.url,
            temp_dir,
            api_url,
            os.getenv("COBALT_API_KEY"),
        )
    except InstagramMediaError as exc:
        if temp_dir:
            shutil.rmtree(temp_dir, ignore_errors=True)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        if temp_dir:
            shutil.rmtree(temp_dir, ignore_errors=True)
        raise HTTPException(status_code=502, detail="The media download could not be completed. Please try again.") from exc

    return FileResponse(
        path=archive_path,
        media_type="application/zip",
        filename="fetchly-instagram-media.zip",
        headers={"X-Fetchly-Media-Count": str(item_count)},
        background=BackgroundTask(shutil.rmtree, temp_dir, ignore_errors=True),
    )


@router.post(
    "/media/image/compress",
    summary="Compress an image uploaded by the user",
    response_class=Response,
)
async def compress_image(file: UploadFile = File(...)):
    """Convert a user-owned/authorized JPEG, PNG, or WebP image to optimized WebP."""
    raw = await file.read(MAX_IMAGE_BYTES + 1)
    await file.close()

    if not raw:
        raise HTTPException(status_code=400, detail="Please choose an image file.")
    if len(raw) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image is too large. Maximum file size is 10 MB.")

    try:
        with Image.open(BytesIO(raw)) as source:
            if source.format not in ALLOWED_IMAGE_FORMATS:
                raise HTTPException(
                    status_code=415,
                    detail="Unsupported image format. Please upload JPEG, PNG, or WebP.",
                )
            if source.width * source.height > MAX_IMAGE_PIXELS:
                raise HTTPException(
                    status_code=413,
                    detail="Image dimensions are too large. Maximum is 20 megapixels.",
                )
            source.load()
            image = ImageOps.exif_transpose(source)
            has_alpha = "A" in image.getbands()
            image = image.convert("RGBA" if has_alpha else "RGB")
    except HTTPException:
        raise
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise HTTPException(status_code=400, detail="The uploaded file is not a valid supported image.")

    output = BytesIO()
    image.save(output, format="WEBP", quality=82, method=6)
    compressed = output.getvalue()
    saved_percent = max(0, round((1 - len(compressed) / len(raw)) * 100))

    return Response(
        content=compressed,
        media_type="image/webp",
        headers={
            "Content-Disposition": 'attachment; filename="fetchly-optimized.webp"',
            "X-Original-Size": str(len(raw)),
            "X-Processed-Size": str(len(compressed)),
            "X-Saved-Percent": str(saved_percent),
        },
    )
