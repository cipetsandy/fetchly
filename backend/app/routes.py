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
            "status": "platform_not_supported",
            "message": "This platform is not supported yet.",
        }

    return {
        "valid": True,
        "supported_platform": True,
        "platform": platform,
        "status": "integration_not_enabled",
        "message": (
            "This link was identified. Media processing is not enabled yet; "
            "only public or user-authorized content may be supported in a future release."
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
