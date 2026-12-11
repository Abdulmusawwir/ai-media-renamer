"""POST /api/commit and POST /api/rollback — persist staged assets to disk."""

from __future__ import annotations

import logging
import os
import uuid
from collections import OrderedDict
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException

import engine
from server import deps
from server.schemas import (
    CommitPreviewRequest,
    CommitPreviewResponse,
    CommitRequest,
    CommitResponse,
    RollbackBatchesResponse,
    RollbackBatchSummary,
    RollbackRequest,
    RollbackResponse,
)

router = APIRouter(prefix="/api", tags=["commit"])
logger = logging.getLogger(__name__)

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


def _preview_destination(
    asset: dict,
    original: Path,
    final_folder: Path,
    allocated: set[str],
    skip_rename: bool,
) -> Path:
    """Mirror _commit_move's naming/collision choice without touching disk.

    Allocation is by case-insensitive full path (Windows filesystem), and a
    destination equal to the source is allocated too, matching the engine:
    a later duplicate staged name then correctly gets a suffix.
    """
    if skip_rename:
        stem = engine._safe_stem(original.stem)
        suffix = original.suffix
    else:
        stem = engine._safe_stem(asset.get("staged_name") or "")
        suffix = original.suffix.lower()
    counter = 0
    while True:
        name = f"{stem}{('_' + str(counter)) if counter else ''}{suffix}"
        candidate = final_folder / name
        key = os.path.normcase(str(candidate))
        if candidate == original:
            allocated.add(key)
            return candidate
        if key not in allocated and not candidate.exists():
            allocated.add(key)
            return candidate
        counter += 1


@router.post("/commit/preview", dependencies=[Depends(deps.require_auth)])
def commit_preview(req: CommitPreviewRequest) -> CommitPreviewResponse:
    """Preview commit destinations without moving anything.

    Destinations are computed server-side from the staging rows (the client
    sends only row identities/fields it already has from GET /staging):
    destination folder (explicit target or in-place parent, plus category
    subfolder when sort_folders), _safe_stem naming, and _N collision
    suffixes against both disk and earlier rows in this batch - mirroring
    _commit_move in group order. A file created between preview and commit
    can still shift a suffix; commit remains authoritative.
    """
    assets = req.assets if req.assets else deps.ACTIVE_STAGING
    entries: list[dict | None] = [None] * len(assets)
    valid: list[dict] = []
    valid_positions: dict[int, int] = {}
    for i, a in enumerate(assets):
        base = {
            "original_name": a.get("original_name", ""),
            "original_path": a.get("original_path") or "",
            "staged_name": a.get("staged_name", ""),
            "category": a.get("category", ""),
            "destination": None,
            "status": "invalid",
            "error": None,
        }
        if not a.get("original_path"):
            base["error"] = "missing original_path (path-less staging row cannot be committed)"
            entries[i] = base
            continue
        if a.get("commit_status") == "committed":
            base["status"] = "already_committed"
            base["destination"] = a.get("committed_path")
            entries[i] = base
            continue
        prepared = dict(a)
        prepared["original_path"] = Path(a["original_path"])
        valid_positions[i] = len(valid)
        valid.append(prepared)
        entries[i] = base

    allocated: set[str] = set()
    if valid:
        groups = _destination_groups(valid, req.target_dir)
        for group_target, indexes in groups.items():
            target = group_target.resolve()
            for vi in indexes:
                asset = valid[vi]
                original: Path = asset["original_path"]
                folder = target / asset.get("category", "") if req.sort_folders else target
                dest = _preview_destination(asset, original, folder, allocated, req.skip_rename)
                orig_index = next(i for i, v in valid_positions.items() if v == vi)
                entry = entries[orig_index]
                assert entry is not None
                entry["destination"] = str(dest)
                if original.exists():
                    entry["status"] = "ready"
                    stored_mtime = asset.get("source_mtime")
                    if isinstance(stored_mtime, (int, float)):
                        try:
                            if abs(original.stat().st_mtime - float(stored_mtime)) > 0.001:
                                entry["status"] = "source_changed"
                                entry["error"] = "source file changed since analysis"
                        except OSError:
                            pass
                else:
                    entry["status"] = "missing_source"
                    entry["error"] = "source file not found"

    counts = {
        "ready": 0,
        "already_committed": 0,
        "missing_source": 0,
        "invalid": 0,
        "source_changed": 0,
    }
    for entry in entries:
        assert entry is not None
        counts[entry["status"]] = counts.get(entry["status"], 0) + 1
    return CommitPreviewResponse.model_validate(
        {"assets": entries, "counts": counts, "total": len(entries)}
    )


@router.post("/commit", dependencies=[Depends(deps.require_auth)])
def commit(req: CommitRequest) -> CommitResponse:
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
        if a.get("commit_status") == "committed":
            cp = a.get("committed_path")
            structured[i] = {
                "status": "already_committed",
                "new_path": Path(cp) if cp else None,
                "error": None,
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
        logger.exception("commit failed")
        raise HTTPException(
            status_code=500,
            detail=f"commit failed ({type(exc).__name__}) - details are in the app log",
        ) from exc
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
        if result["status"] == "already_committed":
            result_strings.append(
                str(result["new_path"]) if result.get("new_path") else "ERROR:already committed (skipped)"
            )
        elif result["status"] == "committed":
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
                row["commit_status"] = (
                    "committed" if result["status"] == "already_committed" else result["status"]
                )
                if result["status"] in ("committed", "already_committed"):
                    row.pop("commit_error", None)
                    if result.get("new_path") is not None:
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
    already_committed = sum(1 for r in structured if r and r["status"] == "already_committed")
    failed = sum(1 for r in structured if r and r["status"] == "failed")
    return CommitResponse.model_validate(
        {
            "committed": committed,
            "moved_metadata_failed": moved_metadata_failed,
            "already_committed": already_committed,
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
    )


@router.get("/rollback/batches", dependencies=[Depends(deps.require_auth)])
def list_rollback_batches() -> RollbackBatchesResponse:
    """List undoable commit batches (newest first) for the history UI."""
    return RollbackBatchesResponse(
        batches=[
            RollbackBatchSummary(
                batch_id=str(b.get("batch_id") or ""),
                timestamp=str(b.get("timestamp") or ""),
                target_dir=str(b.get("target_dir") or ""),
                count=len(b.get("records", [])),
            )
            for b in engine.list_undo_batches()
        ]
    )


@router.post("/rollback", dependencies=[Depends(deps.require_auth)])
def rollback(req: RollbackRequest | None = None) -> RollbackResponse:
    """Roll back a commit batch (the most recent, or ``batch_id`` if given).

    On success, staging rows from that batch revert to pending (their files
    are back at the original paths), and the draft is rewritten.
    """
    try:
        batch_id = req.batch_id if req else None
        result = engine.rollback_last_batch(batch_id=batch_id)
    except Exception as exc:
        # Keep the detail in the log: raw exception text can leak paths and
        # internals over the API (CodeQL py/stack-trace-exposure).
        logger.exception("rollback failed")
        raise HTTPException(
            status_code=500,
            detail=f"rollback failed ({type(exc).__name__}) - details are in the app log",
        ) from exc
    restored_paths = {
        os.path.normcase(str(p)) for p in (result.get("restored_paths") or [])
    }
    if restored_paths:
        for row in deps.ACTIVE_STAGING:
            op = row.get("original_path") or ""
            if op and os.path.normcase(str(op)) in restored_paths:
                row["commit_status"] = "pending"
                row.pop("committed_path", None)
                row.pop("commit_error", None)
        deps.write_staging_draft()
    # Early engine returns (no batch, unknown batch, ExifTool unavailable) omit
    # this key; the response contract always carries it.
    result.setdefault("restored_paths", [])
    return RollbackResponse.model_validate(result)
