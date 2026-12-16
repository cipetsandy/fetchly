from io import BytesIO
from urllib.parse import urlsplit

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import Response
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, Field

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
    # A single non-reserved path segment is commonly a profile username.
    if len(parts) == 1:
        return "profile"
    return "other"


@router.post("/inspect", summary="Validate and identify a supported public media URL")
async def inspect_link(payload: InspectRequest):
    raw_url = payload.url.strip()

    try:
        parsed = urlsplit(raw_url)
        hostname = parsed.hostname
        # Accessing .port also validates malformed port values.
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

    content_type = (
        instagram_content_type(parsed.path)
        if platform == "Instagram"
        else "unknown"
    )
    return {
        "valid": True,
        "supported_platform": True,
        "platform": platform,
        "content_type": content_type,
        "download_available": False,
        "status": "integration_not_enabled",
        "message": (
            "The link and content type were identified. A permitted media integration "
            "is not enabled yet, so no download is available for this link at the moment."
        ),
    }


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
