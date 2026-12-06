"""POST /api/commit and POST /api/rollback — persist staged assets to disk."""

from __future__ import annotations

import uuid
from collections import OrderedDict
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException

import engine
from server import deps
from server.schemas import CommitRequest, RollbackRequest

router = APIRouter(prefix="/api", tags=["commit"])

_XMP_TAGS = ["XMP-dc:Title", "XMP-dc:Description", "Microsoft:Category", "XMP-dc:Subject"]
_VIDEO_TAGS = [
    "QuickTime:Title",
    "QuickTime:Description",
    "QuickTime:Comment",
    "QuickTime:Keywords",
    "Keys:Description",
    "Keys:Keywords",
]
_OTHER_TAGS = ["EXIF:XPTitle", "EXIF:XPKeywords", "Description", "Comment", "Keywords"]


def _injected_tags(original_path: Path) -> list[str]:
    """Return the metadata keys the commit pipeline writes for this file type."""
    tags = list(_XMP_TAGS)
    if original_path.suffix.lower() in engine.VIDEO_EXTENSIONS:
        tags.extend(_VIDEO_TAGS)
    else:
        tags.extend(_OTHER_TAGS)
    return tags


def _destination_groups(
    prepared: list[dict], target_dir: str | None
) -> OrderedDict[Path, list[int]]:
    """Group asset indexes by destination root.

    An explicit ``target_dir`` commits everything into one directory (the
    previous behavior). Without one, each asset is committed in place next
    to its original file, matching the CLI.
    """
    groups: OrderedDict[Path, list[int]] = OrderedDict()
    if target_dir:
        groups[Path(target_dir)] = list(range(len(prepared)))
        return groups
    for index, asset in enumerate(prepared):
        groups.setdefault(asset["original_path"].parent, []).append(index)
    return groups


def _row_matches(asset: dict, row: dict) -> bool:
    """Match a request asset to an active-staging row by stable identity."""
    asset_id = asset.get("asset_id")
    if asset_id and row.get("asset_id") == asset_id:
        return True
    op = asset.get("original_path")
    row_op = row.get("original_path")
    if op and row_op:
        import os

        return os.path.normcase(str(op)) == os.path.normcase(str(row_op))
    # Legacy fallback only when neither row carries path or id.
    if not op and not asset_id and not row_op and not row.get("asset_id"):
        return asset.get("original_name") == row.get("original_name")
    return False


@router.post("/commit", dependencies=[Depends(deps.require_auth)])
def commit(req: CommitRequest) -> dict:
    """Commit the provided (or active) staging set.

    With ``target_dir`` the files are moved into that directory; without
    one they are renamed in place inside their original folders.

    Response keeps the legacy ``results`` strings for compatibility and adds
    structured per-asset ``assets`` entries (status committed /
    moved_metadata_failed / failed, new_path, error), counts, and batch_id.
    Every file actually moved - including metadata failures - is written to
    the undo log so rollback can restore it.
    """
    if deps.commit_running():
        raise HTTPException(status_code=409, detail="commit already running")
    assets = req.assets if req.assets else deps.ACTIVE_STAGING
    if not assets:
        raise HTTPException(status_code=400, detail="no assets to commit")

    # Validate paths up front: a path-less row is a per-row failure, not a
    # whole-request 500 from the grouping step.
    structured: list[dict | None] = [None] * len(assets)
    valid_positions: dict[int, int] = {}  # original index -> valid-list index
    valid_assets: list[dict] = []
    for i, a in enumerate(assets):
        op = a.get("original_path")
        if not op:
            structured[i] = {
                "status": "failed",
                "new_path": None,
                "error": "missing original_path (path-less staging row cannot be committed)",
            }
            continue
        prepared = dict(a)
        prepared["original_path"] = Path(op)
        valid_positions[i] = len(valid_assets)
        valid_assets.append(prepared)

    undo_records: list[dict] = []
    group_target_by_valid: dict[int, Path] = {}
    exif = None
    deps.set_commit_running(True)
    try:
        if valid_assets:
            exif = engine.ExifToolSession()
        groups = _destination_groups(valid_assets, req.target_dir)
        for group_target, indexes in groups.items():
            target = group_target.resolve()
            target.mkdir(parents=True, exist_ok=True)
            batch = [valid_assets[j] for j in indexes]
            results = engine._execute_commit_batch_structured(
                batch,
                target,
                req.sort_folders,
                exif,
                skip_rename=req.skip_rename,
                skip_metadata=req.skip_metadata,
            )
            for vi, result in zip(indexes, results):
                structured_valid = dict(result)
                structured_valid.pop("moved", None)
                new_path = result.get("new_path")
                if new_path is not None:
                    new_path = Path(new_path)
                    if not new_path.is_absolute():
                        new_path = target / new_path
                    structured_valid["new_path"] = new_path
                    group_target_by_valid[vi] = target
                # Map back to the original asset index.
                orig_index = next(i for i, v in valid_positions.items() if v == vi)
                structured[orig_index] = structured_valid
                if result["status"] == "failed":
                    continue
                asset = valid_assets[vi]
                undo_records.append(
                    {
                        "original_path": str(asset["original_path"]),
                        "new_path": str(Path(result["new_path"]).resolve()),
                        "original_name": asset.get("original_name") or asset["original_path"].name,
                        "new_name": asset.get("staged_name", ""),
                        "category": asset.get("category", ""),
                        "tags": asset.get("tags", []),
                        "injected_tags": [] if req.skip_metadata else _injected_tags(asset["original_path"]),
                        "completed": False,
                    }
                )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"commit failed: {exc}")
    finally:
        deps.set_commit_running(False)
        if exif is not None:
            try:
                exif.close()
            except Exception:
                pass

    batch_id = None
    if undo_records:
        batch_id = str(uuid.uuid4())[:12]
        engine.log_commit_batch(batch_id, str(req.target_dir or ""), undo_records)

    # Legacy result strings, aligned with the request order.
    result_strings: list[str] = []
    for i, result in enumerate(structured):
        assert result is not None
        if result["status"] == "committed":
            new_path = Path(result["new_path"])
            if req.skip_rename:
                result_strings.append(str(new_path))
            else:
                vi = valid_positions.get(i)
                result_strings.append(str(new_path.relative_to(group_target_by_valid[vi])))
        else:
            result_strings.append(f"ERROR:{result['error']}")

    # Reflect results onto the real active staging rows (matched by stable
    # identity), not onto the request copies - otherwise the UI refetch
    # loses every status this commit just produced.
    for asset, result in zip(assets, structured):
        assert result is not None
        for row in deps.ACTIVE_STAGING:
            if _row_matches(asset, row):
                row["commit_status"] = result["status"]
                if result["status"] == "committed":
                    row.pop("commit_error", None)
                    row["committed_path"] = str(result["new_path"])
                elif result["status"] == "moved_metadata_failed":
                    row["commit_error"] = result["error"]
                    row["committed_path"] = str(result["new_path"])
                else:
                    row["commit_error"] = result["error"]
                break

    deps.write_staging_draft()

    committed = sum(1 for r in structured if r and r["status"] == "committed")
    moved_metadata_failed = sum(1 for r in structured if r and r["status"] == "moved_metadata_failed")
    failed = sum(1 for r in structured if r and r["status"] == "failed")
    return {
        "committed": committed,
        "moved_metadata_failed": moved_metadata_failed,
        "failed": failed,
        "batch_id": batch_id,
        "results": result_strings,
        "assets": [
            {
                "status": r["status"],
                "new_path": str(r["new_path"]) if r.get("new_path") is not None else None,
                "error": r.get("error"),
            }
            for r in structured
        ],
    }


@router.post("/rollback", dependencies=[Depends(deps.require_auth)])
def rollback(req: RollbackRequest | None = None) -> dict:
    """Roll back a commit batch (the most recent, or ``batch_id`` if given)."""
    try:
        result = engine.rollback_last_batch(batch_id=req.batch_id if req else None)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"rollback failed: {exc}")
    return result
