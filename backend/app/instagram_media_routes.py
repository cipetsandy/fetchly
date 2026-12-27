"""Temporary individual-file delivery for public Instagram posts and carousels.

The existing Cobalt extraction and file-signature validation remain unchanged.
Prepared files are held in a short-lived server-side directory and exposed only
through an unguessable token; no third-party media URL is sent to the browser.
"""
import os
import shutil
import tempfile
import threading
import time
import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from app.instagram_media import InstagramMediaError, download_instagram_post_media

router = APIRouter(tags=["media"])
SESSION_TTL_SECONDS = 30 * 60
MAX_ACTIVE_SESSIONS = 20
_sessions: dict[str, dict] = {}
_sessions_lock = threading.Lock()


class MediaItemsRequest(BaseModel):
    url: str = Field(min_length=8, max_length=2048)


def _cleanup_expired_sessions(now: float | None = None) -> None:
    current = now if now is not None else time.time()
    expired = [
        token for token, session in _sessions.items()
        if current - session["created_at"] > SESSION_TTL_SECONDS
    ]
    for token in expired:
        session = _sessions.pop(token, None)
        if session:
            shutil.rmtree(session["temp_dir"], ignore_errors=True)

    while len(_sessions) >= MAX_ACTIVE_SESSIONS:
        oldest_token = min(_sessions, key=lambda token: _sessions[token]["created_at"])
        oldest = _sessions.pop(oldest_token)
        shutil.rmtree(oldest["temp_dir"], ignore_errors=True)


@router.post("/instagram/media-items", summary="Prepare individual public Instagram post or carousel files")
async def prepare_instagram_media_items(payload: MediaItemsRequest):
    api_url = os.getenv("COBALT_API_URL", "").strip()
    if not api_url:
        raise HTTPException(status_code=503, detail="Instagram photo and carousel downloads are not configured yet.")

    temp_dir = tempfile.mkdtemp(prefix="fetchly-instagram-items-")
    try:
        archive_path, item_count = await run_in_threadpool(
            download_instagram_post_media,
            payload.url,
            temp_dir,
            api_url,
            os.getenv("COBALT_API_KEY"),
        )
        if archive_path:
            Path(archive_path).unlink(missing_ok=True)
        paths = sorted(Path(temp_dir).glob("fetchly-item-*"))
        if not paths or len(paths) != item_count:
            raise InstagramMediaError("Fetchly could not prepare every media item in this post.")

        items = []
        for index, path in enumerate(paths, start=1):
            extension = path.suffix.lower()
            kind = "video" if extension == ".mp4" else "photo"
            media_type = {
                ".jpg": "image/jpeg",
                ".png": "image/png",
                ".webp": "image/webp",
                ".gif": "image/gif",
                ".mp4": "video/mp4",
            }.get(extension, "application/octet-stream")
            items.append({
                "index": index,
                "kind": kind,
                "filename": path.name,
                "extension": extension.lstrip(".").upper(),
                "size_bytes": path.stat().st_size,
                "media_type": media_type,
            })

        token = uuid.uuid4().hex
        with _sessions_lock:
            _cleanup_expired_sessions()
            _sessions[token] = {
                "created_at": time.time(),
                "temp_dir": temp_dir,
                "items": items,
            }
        return {"token": token, "count": len(items), "items": items}
    except InstagramMediaError as exc:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise HTTPException(status_code=502, detail="The media items could not be prepared. Please try again.") from exc


@router.get("/instagram/media-items/{token}/{item_index}", summary="Download one prepared Instagram media item")
async def download_prepared_instagram_media_item(token: str, item_index: int):
    if not token.isalnum() or len(token) != 32 or item_index < 1:
        raise HTTPException(status_code=404, detail="This media download link is invalid or has expired.")

    with _sessions_lock:
        _cleanup_expired_sessions()
        session = _sessions.get(token)
        if not session or item_index > len(session["items"]):
            raise HTTPException(status_code=404, detail="This media download link has expired. Please prepare the post again.")
        item = session["items"][item_index - 1]
        path = Path(session["temp_dir"]) / item["filename"]
        if not path.is_file():
            raise HTTPException(status_code=404, detail="This media item is no longer available. Please prepare the post again.")

    return FileResponse(
        path=path,
        media_type=item["media_type"],
        filename=item["filename"],
    )
