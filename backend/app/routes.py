from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException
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
