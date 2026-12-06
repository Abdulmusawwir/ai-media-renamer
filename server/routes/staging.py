"""Staging CRUD + bulk edit + CSV export/import."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse

import engine
from server import deps
from server.schemas import StagingBulkRequest, StagingImportRequest

router = APIRouter(prefix="/api", tags=["staging"])


@router.get("/staging", dependencies=[Depends(deps.require_auth)])
def get_staging() -> dict:
    """Return the current staging list."""
    return {"assets": deps.get_active_staging(), "count": len(deps.ACTIVE_STAGING)}


@router.put("/staging", dependencies=[Depends(deps.require_auth)])
def put_staging(assets: list[dict]) -> dict:
    """Replace the entire staging list."""
    if not isinstance(assets, list):
        raise HTTPException(status_code=400, detail="assets must be a list")
    # Ensure original_path strings are preserved as-is (engine expects str/Path).
    deps.set_active_staging(assets)
    return {"count": len(deps.ACTIVE_STAGING)}


@router.post("/staging/bulk", dependencies=[Depends(deps.require_auth)])
def bulk_edit(req: StagingBulkRequest) -> dict:
    """Apply ``updates`` to the staged assets identified by ``selected``.

    Entries are matched against BOTH stable identities (full original path -
    compared case-insensitively via os.path.normcase, so Windows casing
    differences still match - and the server-assigned ``asset_id``), so
    same-named files in different folders stay distinct (DESIGN.md rule 10).
    A bare ``original_name`` entry matches only rows that carry neither a
    path nor an asset_id (legacy path-less rows); it can never hit a pathed
    or id-stamped row, so duplicates cannot be bulk-edited by basename.
    """
    if not req.selected:
        raise HTTPException(status_code=400, detail="no rows selected")
    import os

    selected = set(req.selected)
    selected_paths = {os.path.normcase(s) for s in selected}
    applied = 0
    for asset in deps.ACTIVE_STAGING:
        path = asset.get("original_path") or ""
        asset_id = asset.get("asset_id") or ""
        matched = bool(
            (path and os.path.normcase(str(path)) in selected_paths)
            or (asset_id and asset_id in selected)
            or (not path and not asset_id and asset.get("original_name") in selected)
        )
        if matched:
            for ukey, value in req.updates.items():
                if ukey in asset:
                    asset[ukey] = value
            applied += 1
    return {"applied": applied}


@router.get("/staging/export", dependencies=[Depends(deps.require_auth)])
def export_staging() -> PlainTextResponse:
    """Return the staging list serialized as CSV text."""
    csv_text = engine.export_staging_csv(deps.ACTIVE_STAGING)
    return PlainTextResponse(csv_text, media_type="text/csv")


@router.post("/staging/import", dependencies=[Depends(deps.require_auth)])
def import_staging(req: StagingImportRequest) -> dict:
    """Import staging from CSV text (``{csv: "..."}``)."""
    csv_text = req.csv
    if not csv_text:
        raise HTTPException(status_code=400, detail="missing csv field")
    imported, warnings = engine.import_staging_csv(csv_text, engine.ALLOWED_CATEGORIES)
    if not imported:
        # Never replace the current staging set with nothing on a garbage or
        # headers-only CSV: surface the warnings and leave staging untouched.
        detail = "; ".join(warnings) if warnings else "no assets found in CSV"
        raise HTTPException(status_code=400, detail=detail)
    staged = []
    for a in imported:
        staged.append(
            {
                # Preserve the CSV's original_path when present (newer
                # exports); legacy CSVs have none. asset_id gives every
                # imported row a unique identity while staged, so
                # duplicate basenames stay distinct for selection/bulk
                # (DESIGN.md rule 10) even without a path.
                "original_path": a.get("original_path", ""),
                "asset_id": f"csv-{uuid.uuid4().hex}",
                "original_name": a["original_name"],
                "staged_name": a["staged_name"],
                "category": a["category"],
                "tags": a["tags"],
                "summary": a.get("summary", ""),
                "topic": "",
                "description": "",
                "base64_data": "",
                "audio_transcription": "",
                "commit_status": "pending",
            }
        )
    deps.set_active_staging(staged)
    return {"imported": len(staged), "warnings": warnings}
