"""GET/DELETE /api/assets — inspect and remove staged assets."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException

import engine
from server import deps
from server.schemas import ThumbnailRequest

router = APIRouter(prefix="/api", tags=["assets"])


@router.get("/assets", dependencies=[Depends(deps.require_auth)])
def get_assets() -> dict:
    """Return the current in-memory staging list."""
    return {"assets": deps.get_active_staging(), "count": len(deps.ACTIVE_STAGING)}


@router.post("/assets/thumbnail", dependencies=[Depends(deps.require_auth)])
def post_thumbnail(req: ThumbnailRequest) -> dict:
    """Regenerate a preview thumbnail for a staged file (e.g. after a
    backend restart dropped the cached base64 thumbnails from drafts).
    Returns an empty preview for document/audio kinds, which have none.
    """
    path = Path(req.path or "")
    if not req.path or not path.exists() or not path.is_file():
        raise HTTPException(status_code=404, detail="file not found")
    kind = engine.asset_kind(path)
    try:
        if kind == "video":
            preview = engine.process_video_to_base64(path, engine.detect_hw_accel())
        elif kind == "image":
            preview = engine.process_image_to_base64(path)
        else:
            preview = ""
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"thumbnail extraction failed: {exc}") from exc
    return {"path": str(path), "base64_data": preview or ""}


@router.delete("/assets/{name}", dependencies=[Depends(deps.require_auth)])
def delete_asset(name: str) -> dict:
    """Remove a single staged asset by its ``original_name``."""
    before = len(deps.ACTIVE_STAGING)
    kept = [a for a in deps.ACTIVE_STAGING if a.get("original_name") != name]
    if len(kept) == before:
        raise HTTPException(status_code=404, detail="asset not found in staging")
    deps.set_active_staging(kept)
    return {"removed": name, "count": len(deps.ACTIVE_STAGING)}
