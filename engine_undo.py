"""Undo log and rollback: persist commit batches and revert them later.

Leaf module of the engine package split. Nothing here reads engine module
globals: the undo directory and log file are passed in as explicit parameters
(``reload_config()`` rebinds them on the facade, and tests monkeypatch them),
and ExifTool is constructed through the ``exif_factory`` the caller supplies.

Re-exported from the engine facade so existing callers and tests keep working.
"""

from __future__ import annotations

import datetime
import json
import logging
import os
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

from engine_commit import _commit_move


def log_commit_batch(
    batch_id: str,
    target_dir: str,
    records: list[dict[str, Any]],
    *,
    undo_dir: Path,
    undo_log_file: Path,
) -> Path:
    """Write a commit batch to the undo log for potential rollback.

    Args:
        batch_id: Unique identifier for this commit batch (UUID).
        target_dir: Destination directory the files were committed to.
        records: List of per-asset dicts with original_path, new_path, category, tags.
        undo_dir: Directory holding the undo log (created when missing).
        undo_log_file: Undo log file to append the batch to.

    Returns:
        Path to the undo log file.
    """
    undo_dir.mkdir(parents=True, exist_ok=True)
    entry = {
        "batch_id": batch_id,
        "timestamp": datetime.datetime.now().isoformat(),
        "target_dir": str(target_dir),
        "records": records,
    }
    with open(undo_log_file, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
    return undo_log_file


def list_undo_batches(*, undo_log_file: Path) -> list[dict[str, Any]]:
    """Return a list of undoable commit batches (most recent first).

    Args:
        undo_log_file: Undo log file to read.
    """
    if not undo_log_file.exists():
        return []
    batches = []
    with open(undo_log_file, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    batches.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
    return list(reversed(batches))


def _rewrite_undo_log(
    batches_chronological: list[dict[str, Any]],
    *,
    undo_dir: Path,
    undo_log_file: Path,
) -> None:
    """Atomically rewrite the undo log from batches in chronological order.

    Writes to a temp file in the same directory and os.replace()s it, so a
    crash mid-rewrite cannot truncate the log (the old in-place "w" rewrite
    could lose every batch).

    Args:
        batches_chronological: Batches in oldest-first order.
        undo_dir: Directory holding the undo log (created when missing).
        undo_log_file: Undo log file to rewrite.
    """
    undo_dir.mkdir(parents=True, exist_ok=True)
    tmp = undo_log_file.with_name(undo_log_file.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        for b in batches_chronological:
            f.write(json.dumps(b) + "\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, undo_log_file)


def rollback_last_batch(
    batch_id: str | None = None,
    *,
    undo_dir: Path,
    undo_log_file: Path,
    exif_factory: Callable[[], Any],
    fs_path: Callable[[Any], Any] | None = None,
) -> dict[str, Any]:
    """Revert a commit batch (the most recent one, or ``batch_id`` if given).

    Moves files back to original paths and strips injected metadata.
    Per-record completion is persisted after every record, so a partial
    rollback retried later resumes where it left off instead of reporting
    the same failures forever. A recreated file at the original path is
    never overwritten: the restored file lands at a suffixed name instead.
    Batches written before per-record completion existed have no
    "completed" flags and are treated as entirely pending (as before).

    Args:
        batch_id: Batch to revert; the most recent batch when omitted.
        undo_dir: Directory holding the undo log.
        undo_log_file: Undo log file to read and rewrite.
        exif_factory: Callable returning an ExifTool session (constructed
            only when a pending record has injected tags to strip).
        fs_path: Optional adapter for the actual restore moves (e.g. the
            Windows long-path prefix); compared/reported paths stay ordinary.

    Returns:
        Dict with ok, restored, failed, errors, batch_id keys.
    """
    batches = list_undo_batches(undo_log_file=undo_log_file)  # newest first
    if not batches:
        return {"ok": False, "restored": 0, "failed": 0, "errors": ["No undo batches found"], "batch_id": batch_id}

    selected_index = 0
    if batch_id is not None:
        selected_index = next(
            (i for i, b in enumerate(batches) if b.get("batch_id") == batch_id), -1
        )
        if selected_index < 0:
            return {
                "ok": False, "restored": 0, "failed": 0,
                "errors": [f"Undo batch not found: {batch_id}"], "batch_id": batch_id,
            }

    batch = batches[selected_index]
    batch_id = batch["batch_id"]
    records = batch.get("records", [])

    restored = 0
    failed = 0
    errors: list[str] = []
    restored_paths: list[str] = []
    to_fs = fs_path or str

    pending = [rec for rec in records if not rec.get("completed")]
    # Only need ExifTool when there is metadata to strip. A commit made with
    # skip_metadata must be reversible even on a machine without ExifTool.
    exif = None
    if any(rec.get("injected_tags") for rec in pending):
        try:
            exif = exif_factory()
        except RuntimeError:
            # Never return exception text to the API client (it may carry
            # paths/internals); the detail goes to the log instead.
            logging.getLogger("video_renamer").exception(
                "rollback: ExifTool could not be started"
            )
            return {"ok": False, "restored": 0, "failed": len(pending),
                    "errors": ["Could not start ExifTool to strip metadata - details are in the app log."],
                    "batch_id": batch_id}

    def _persist() -> None:
        if failed == 0 and all(rec.get("completed") for rec in records):
            remaining = [b for i, b in enumerate(batches) if i != selected_index]
        else:
            remaining = list(batches)
        _rewrite_undo_log(
            list(reversed(remaining)),
            undo_dir=undo_dir,
            undo_log_file=undo_log_file,
        )

    try:
        for rec in records:
            if rec.get("completed"):
                continue
            orig = Path(rec["original_path"])
            new = Path(rec["new_path"])
            try:
                if new.exists():
                    dest = orig
                    if new != orig:
                        orig.parent.mkdir(parents=True, exist_ok=True)
                        if orig.exists():
                            # Never overwrite a recreated original: land at a
                            # suffixed sibling instead (same scheme as commit).
                            dest = _commit_move(
                                new, orig.parent, orig.stem, orig.suffix,
                                skip_rename=False, fs_path=fs_path,
                            )
                        else:
                            shutil.move(to_fs(new), to_fs(orig))

                    tag_names = rec.get("injected_tags", [])
                    if tag_names:
                        tag_args = [f"-{t}=" for t in tag_names]
                        tag_args.append(str(dest))
                        try:
                            if exif is not None:
                                exif.execute(tag_args)
                        except Exception:
                            pass

                    rec["completed"] = True
                    restored += 1
                    if dest == orig:
                        restored_paths.append(str(orig))
                    _persist()
                elif orig.exists():
                    # Already restored by an earlier attempt that crashed
                    # before persisting completion.
                    rec["completed"] = True
                    restored += 1
                    restored_paths.append(str(orig))
                    _persist()
                else:
                    failed += 1
                    errors.append(f"File not found: {new}")
            except Exception as e:
                failed += 1
                # The API returns this list: keep exception text out of it.
                logging.getLogger("video_renamer").exception(
                    "rollback failed for %s", orig
                )
                errors.append(
                    f"{orig.name}: rollback failed ({type(e).__name__}) - details are in the app log"
                )
    finally:
        if exif is not None:
            try:
                exif.close()
            except Exception:
                pass

    _persist()

    return {
        "ok": failed == 0,
        "restored": restored,
        "failed": failed,
        "errors": errors,
        "batch_id": batch_id,
        "restored_paths": restored_paths,
    }
