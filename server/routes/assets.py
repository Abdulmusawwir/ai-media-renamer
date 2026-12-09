"""GET/DELETE /api/assets — inspect and remove staged assets."""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException

import engine
from server import deps
from server.schemas import ThumbnailRequest

router = APIRouter(prefix="/api", tags=["assets"])


def _normalised(path: str | Path) -> str:
    """Case-normalised path for identity comparisons (Windows-safe).

    Pure string normalisation on purpose: resolving the request path would
    itself touch the filesystem before the staged-row check has run.
    """
    return os.path.normcase(os.path.normpath(str(path)))


def _staged_row(path: str) -> dict | None:
    """The staging row whose ``original_path`` matches ``path``, if any.

    The request path is used only as a lookup key: callers must take the
    filesystem path from the returned row (server-owned state), never from
    the request itself.
    """
    wanted = _normalised(path)
    for row in deps.get_active_staging():
        if row.get("original_path") and _normalised(row["original_path"]) == wanted:
            return row
    return None


@router.get("/assets", dependencies=[Depends(deps.require_auth)])
def get_assets() -> dict:
    """Return the current in-memory staging list."""
    return {"assets": deps.get_active_staging(), "count": len(deps.ACTIVE_STAGING)}


@router.post("/assets/thumbnail", dependencies=[Depends(deps.require_auth)])
def post_thumbnail(req: ThumbnailRequest) -> dict:
    """Regenerate a preview thumbnail for a staged file (e.g. after a
    backend restart dropped the cached base64 thumbnails from drafts).
    Returns an empty preview for document/audio kinds, which have none.

    Only files already in staging are accepted: the endpoint exists for the
    Staging page's hover previews, so serving arbitrary local files would be
    an unnecessary read-any-file surface (CodeQL py/path-injection on the
    unrestricted version was a fair warning).
    """
    if not req.path:
        raise HTTPException(status_code=404, detail="file not found")
    row = _staged_row(req.path)
    if row is None:
        raise HTTPException(
            status_code=403, detail="thumbnails are only served for files in staging"
        )
    # The request path only selected the row; the filesystem path below is
    # the server-owned staging value.
    path = Path(row["original_path"])
    if not path.exists() or not path.is_file():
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
