"""Commit pipeline: move staged files into place and write their metadata.

Leaf module of the engine package split. Nothing here reads engine module
globals: the extension sets ``_build_commit_args`` needs are passed in as
explicit parameters, so the ``engine`` facade can supply the current values at
call time (``reload_config()`` rebinds them there, and tests monkeypatch them).
The ExifTool session is supplied by the caller as before.

Re-exported from the engine facade so existing callers and tests keep working.
"""

from __future__ import annotations

import os
import re
import shutil
from collections.abc import Collection
from pathlib import Path
from typing import Any

# -----------------------------------------------------------------------------
# PER-FORMAT DOCUMENT METADATA
# -----------------------------------------------------------------------------


def _write_docx_metadata(target_file: Path, title: str, summary: str, tags: list[str]) -> None:
    """Write metadata to a DOCX file via python-docx core properties.

    Args:
        target_file: Path to the DOCX file.
        title: Title string to write.
        summary: Description/subject string to write.
        tags: List of keyword strings to write.
    """
    try:
        from docx import Document
        doc = Document(str(target_file))
        doc.core_properties.title = title
        doc.core_properties.subject = summary
        doc.core_properties.keywords = ", ".join(tags)
        doc.save(str(target_file))
    except Exception:
        pass


def _write_xlsx_metadata(target_file: Path, title: str, summary: str, tags: list[str]) -> None:
    """Write metadata to an XLSX file via openpyxl document properties.

    Args:
        target_file: Path to the XLSX file.
        title: Title string to write.
        summary: Description/subject string to write.
        tags: List of keyword strings to write.
    """
    try:
        from openpyxl import load_workbook
        wb = load_workbook(str(target_file))
        wb.properties.title = title
        wb.properties.subject = summary
        wb.properties.keywords = ", ".join(tags)
        wb.save(str(target_file))
    except Exception:
        pass


def _write_document_metadata(target_file: Path, asset: dict[str, Any]) -> bool:
    """Write metadata to a document file using the appropriate format handler.

    Routes to per-format writers (DOCX, XLSX) or skips for formats with
    no standard metadata support (TXT, MD, RTF).

    Args:
        target_file: Path to the committed document file.
        asset: Staged asset dict with tags, summary, staged_name.

    Returns:
        True if metadata was written, False if skipped or failed.
    """
    suffix = target_file.suffix.lower()
    title = asset['staged_name'].replace("_", " ").replace("-", " ").title()

    if suffix == '.docx':
        _write_docx_metadata(target_file, title, asset['summary'], asset['tags'])
        return True
    if suffix == '.xlsx':
        _write_xlsx_metadata(target_file, title, asset['summary'], asset['tags'])
        return True
    if suffix in ('.txt', '.md', '.rtf', '.csv', '.pptx'):
        return False
    return False


def _sanitize_metadata_value(value: Any) -> str:
    """Sanitize an AI-controlled metadata value before building ExifTool args.

    ExifTool reads one argument per line from ``-@`` stdin, so any ``\\n`` in a
    tag/summary/title value would inject an extra argument (e.g. ``-o evil`` or
    ``-delete_original!``). Strip control chars, collapse whitespace, forbid a
    leading ``-`` (option look-alike), and cap the length.
    """
    s = str(value if value is not None else "")
    s = s.replace("\x00", "").replace("\r", " ").replace("\n", " ")
    s = " ".join(s.split())
    s = s.lstrip("-")
    return s[:2048]


def _build_commit_args(
    asset: dict[str, Any],
    target_file: Path,
    *,
    document_extensions: Collection[str],
    audio_extensions: Collection[str],
    video_extensions: Collection[str],
) -> list[str]:
    """Build ExifTool argument list for a single asset's metadata.

    Returns an empty list for documents handled by native Python libraries
    (DOCX, XLSX) or formats with no metadata support (TXT, MD, RTF).

    Args:
        asset: Staged asset dict with tags, summary, staged_name.
        target_file: Resolved path to the committed file.
        document_extensions: Current document extension set.
        audio_extensions: Current audio extension set.
        video_extensions: Current video extension set.

    Returns:
        List of ExifTool CLI arguments (flags + file path as last element),
        or empty list if ExifTool should not be used for this file.
    """
    sanitized_tags = [_sanitize_metadata_value(t) for t in asset['tags']]
    tag_string = ", ".join(sanitized_tags)
    summary = _sanitize_metadata_value(asset['summary'])
    title = _sanitize_metadata_value(asset['staged_name'].replace("_", " ").replace("-", " ").title())
    suffix = target_file.suffix.lower()

    if suffix in document_extensions and suffix != '.pdf':
        return []

    if suffix in audio_extensions:
        if suffix == '.mp3':
            args = [
                "-overwrite_original",
                f"-ID3:TIT2={title}",
                f"-ID3:TALB={summary}",
                f"-ID3:TCOM={summary}",
            ]
            for t in sanitized_tags:
                args.append(f"-ID3:TSRC={t}")
            args.append(str(target_file))
            return args
        if suffix in ('.aiff', '.ape'):
            args = [
                "-overwrite_original",
                f"-ID3:TIT2={title}",
                f"-ID3:TALB={summary}",
            ]
            for t in sanitized_tags:
                args.append(f"-ID3:TSRC={t}")
            args.append(str(target_file))
            return args
        if suffix in ('.wav', '.flac', '.ogg', '.wv'):
            args = [
                "-overwrite_original",
                f"-XMP-dc:Title={title}",
                f"-XMP-dc:Description={summary}",
            ]
            for t in sanitized_tags:
                args.append(f"-XMP-dc:Subject={t}")
            args.append(str(target_file))
            return args
        if suffix in ('.m4a', '.aac'):
            args = [
                "-overwrite_original",
                f"-QuickTime:Title={title}",
                f"-QuickTime:Comment={summary}",
                f"-QuickTime:Keywords={tag_string}",
                str(target_file),
            ]
            return args
        return []

    is_video = suffix in video_extensions

    args = [
        "-overwrite_original",
        "-api", "LargeFileSupport=1",
        f"-XMP-dc:Title={title}",
        f"-XMP-dc:Description={summary}",
        f"-Microsoft:Category={tag_string}",
    ]
    for t in sanitized_tags:
        args.append(f"-XMP-dc:Subject={t}")

    if is_video:
        args.extend([
            f"-QuickTime:Title={title}",
            f"-QuickTime:Description={summary}",
            f"-QuickTime:Comment={summary}",
            f"-QuickTime:Keywords={tag_string}",
            f"-Keys:Description={summary}",
            f"-Keys:Keywords={tag_string}",
        ])
    else:
        args.extend([
            f"-EXIF:XPTitle={title}",
            f"-EXIF:XPKeywords={tag_string}",
            f"-Description={summary}",
            f"-Comment={summary}",
        ] + [f"-Keywords={t}" for t in sanitized_tags])

    args.append(str(target_file))
    return args


# -----------------------------------------------------------------------------
# MOVE / COMMIT
# -----------------------------------------------------------------------------


def _safe_stem(raw: str) -> str:
    """Strip path separators and traversal components from a filename stem.

    Defense against directory traversal: a staged name like ``..\\..\\evil``
    must never escape ``final_folder`` when joined with ``/``.
    """
    cleaned = str(raw).replace("\\", "/")
    parts = [p for p in cleaned.split("/") if p not in ("", ".", "..")]
    cleaned = "_".join(parts)
    cleaned = cleaned.replace(":", "_")
    return cleaned or "unnamed"


def _remove_partial_copy(old_path: Path, target: Path, fs_path: Any = None) -> None:
    """Delete ``target`` when it is only a leftover copy of ``old_path``.

    Called after a failed move/copy: the source still existing proves the
    move never completed, so the destination is ours to clean up. Errors
    are swallowed - the original failure is the one worth reporting.
    """
    to_fs = fs_path or str
    try:
        if old_path.exists() and target.exists() and target != old_path:
            os.unlink(to_fs(target))
    except OSError:
        pass


def _commit_move(
    old_path: Path,
    final_folder: Path,
    base_stem: str,
    suffix: str,
    skip_rename: bool,
    *,
    fs_path: Any = None,
) -> Path:
    """Move (or copy) ``old_path`` into ``final_folder`` using an unused name.

    Uses ``os.rename`` with a copy+delete fallback instead of ``Path.rename``,
    which fails across Windows drives (AGENTS.md rule). When a destination name
    is already taken - including races from parallel CLI commit workers - it
    retries with an incrementing ``_N`` suffix. Returns the resolved target path.

    ``fs_path`` is an optional adapter applied only to the actual move/copy
    calls (e.g. the Windows long-path prefix); returned and compared paths stay
    ordinary.
    """
    to_fs = fs_path or str
    base_stem = _safe_stem(base_stem)
    counter = 0
    final_folder.mkdir(parents=True, exist_ok=True)
    while True:
        name = f"{base_stem}{('_' + str(counter)) if counter else ''}{suffix}"
        target = final_folder / name
        if target == old_path:
            return target
        if not target.exists():
            try:
                if skip_rename:
                    try:
                        shutil.copy2(to_fs(old_path), to_fs(target))
                    except OSError:
                        _remove_partial_copy(old_path, target, fs_path)
                        raise
                else:
                    try:
                        os.rename(to_fs(old_path), to_fs(target))
                    except OSError:
                        # Cross-drive / filesystem-dependent rename failure:
                        # fall back to copy + delete the source.
                        if target.exists():
                            raise FileExistsError(str(target))
                        try:
                            shutil.copy2(to_fs(old_path), to_fs(target))
                            os.unlink(to_fs(old_path))
                        except OSError:
                            # A failed move must not leave a half-moved
                            # copy behind that looks committed (e.g. the
                            # source is open in another app, so copy
                            # succeeds but delete fails).
                            _remove_partial_copy(old_path, target, fs_path)
                            raise
                return target
            except FileExistsError:
                counter += 1
                continue
        counter += 1


def _execute_commit_structured(
    asset: dict[str, Any],
    target_dir: Path,
    sort_into_folders: bool,
    exiftool_session: Any,
    skip_rename: bool = False,
    skip_metadata: bool = False,
    *,
    document_extensions: Collection[str],
    audio_extensions: Collection[str],
    video_extensions: Collection[str],
    fs_path: Any = None,
) -> dict[str, Any]:
    """Rename/move a staged asset to the target directory and write metadata.

    Routes metadata writing by format: ExifTool for images/video/PDF,
    native Python libraries for DOCX/XLSX, skip for TXT/MD/RTF/CSV/PPTX.

    Args:
        asset: Staged asset dict with original_path, staged_name, category, tags, summary.
        target_dir: Destination directory for the file.
        sort_into_folders: If True, create a subfolder named after the category.
        exiftool_session: Active ExifToolSession for writing metadata.
        skip_rename: If True, copy instead of rename (keeps original name).
        skip_metadata: If True, skip all metadata writing.
        document_extensions: Current document extension set.
        audio_extensions: Current audio extension set.
        video_extensions: Current video extension set.

    Returns:
        Relative path to the committed file, or 'ERROR:<message>' on failure.
    """
    old_path = asset['original_path']
    safe_name = asset['staged_name']
    suffix = old_path.suffix.lower()

    final_folder = target_dir / asset['category'] if sort_into_folders else target_dir

    try:
        if skip_rename:
            target_file = _commit_move(
                old_path, final_folder, old_path.stem, old_path.suffix,
                skip_rename=True, fs_path=fs_path,
            )
        else:
            target_file = _commit_move(
                old_path, final_folder, safe_name, suffix,
                skip_rename=False, fs_path=fs_path,
            )
    except Exception as e:
        return {"status": "failed", "new_path": None, "error": str(e), "moved": False}

    # The file has moved from here on: metadata failures must report the new
    # location so callers can still undo the move (Phase 1 structured results).
    if not skip_metadata:
        try:
            args = _build_commit_args(
                asset,
                target_file,
                document_extensions=document_extensions,
                audio_extensions=audio_extensions,
                video_extensions=video_extensions,
            )
            if args:
                output = exiftool_session.execute(args)
                if _exiftool_output_has_error(output):
                    return {
                        "status": "moved_metadata_failed",
                        "new_path": target_file,
                        "error": f"ExifTool metadata write failed for {target_file.name}",
                        "moved": True,
                    }
            else:
                _write_document_metadata(target_file, asset)
        except Exception as e:
            return {
                "status": "moved_metadata_failed",
                "new_path": target_file,
                "error": str(e),
                "moved": True,
            }

    return {"status": "committed", "new_path": target_file, "error": None, "moved": True}


def execute_commit(
    asset: dict[str, Any],
    target_dir: Path,
    sort_into_folders: bool,
    exiftool_session: Any,
    skip_rename: bool = False,
    skip_metadata: bool = False,
    *,
    document_extensions: Collection[str],
    audio_extensions: Collection[str],
    video_extensions: Collection[str],
    fs_path: Any = None,
) -> str | Path:
    """Legacy (CLI) wrapper: structured single commit mapped to the old
    relative-path / 'ERROR:<message>' string contract."""
    result = _execute_commit_structured(
        asset, target_dir, sort_into_folders, exiftool_session,
        skip_rename=skip_rename, skip_metadata=skip_metadata,
        document_extensions=document_extensions,
        audio_extensions=audio_extensions,
        video_extensions=video_extensions,
        fs_path=fs_path,
    )
    if result["status"] in ("failed", "moved_metadata_failed"):
        return f"ERROR:{result['error']}"
    target_file = result["new_path"]
    if skip_rename:
        return target_file
    return target_file.relative_to(target_dir)


def _execute_commit_batch_structured(
    assets: list[dict[str, Any]],
    target_dir: Path,
    sort_into_folders: bool,
    exiftool_session: Any,
    skip_rename: bool = False,
    skip_metadata: bool = False,
    *,
    document_extensions: Collection[str],
    audio_extensions: Collection[str],
    video_extensions: Collection[str],
    fs_path: Any = None,
) -> list[dict[str, Any]]:
    """Commit multiple assets in a batch with a single ExifTool IPC call.

    Performs file moves/copies, then sends all metadata writes in one
    -execute block to ExifTool, reducing IPC overhead from ~200ms x N
    to ~200ms total. Documents use native Python metadata writers.

    Args:
        assets: List of staged asset dicts.
        target_dir: Destination directory for file operations.
        sort_into_folders: Whether to sort committed files into category subfolders.
        exiftool_session: Active ExifToolSession for writing metadata.
        skip_rename: If True, copy instead of rename (keeps original name).
        skip_metadata: If True, skip all metadata writing.
        document_extensions: Current document extension set.
        audio_extensions: Current audio extension set.
        video_extensions: Current video extension set.

    Returns:
        List of relative paths or 'ERROR:<message>' strings, one per asset.
    """
    def build_args(asset: dict[str, Any], target_file: Path) -> list[str]:
        return _build_commit_args(
            asset,
            target_file,
            document_extensions=document_extensions,
            audio_extensions=audio_extensions,
            video_extensions=video_extensions,
        )

    prepared: list[tuple[int, dict[str, Any], Path]] = []
    results: list[str | Path | None] = [None] * len(assets)

    for index, asset in enumerate(assets):
        old_path = asset['original_path']
        safe_name = asset['staged_name']
        suffix = old_path.suffix.lower()
        final_folder = target_dir / asset['category'] if sort_into_folders else target_dir
        try:
            if skip_rename:
                target_file = _commit_move(
                    old_path, final_folder, old_path.stem, old_path.suffix,
                    skip_rename=True, fs_path=fs_path,
                )
            else:
                target_file = _commit_move(
                    old_path, final_folder, safe_name, suffix,
                    skip_rename=False, fs_path=fs_path,
                )
            prepared.append((index, asset, target_file))
        except Exception as exc:
            results[index] = {"status": "failed", "new_path": None, "error": str(exc), "moved": False}

    all_args = [build_args(asset, tf) for _, asset, tf in prepared]
    if not skip_metadata:
        files_with_args: list[tuple[int, dict[str, Any], Path]] = []
        for (index, asset, tf), file_args in zip(prepared, all_args):
            if file_args:
                files_with_args.append((index, asset, tf))
            else:
                # Document writers bypass ExifTool; wrap per file so one
                # failure cannot abort the batch after moves (audit R7).
                try:
                    _write_document_metadata(tf, asset)
                    results[index] = {"status": "committed", "new_path": tf, "error": None, "moved": True}
                except Exception as exc:
                    results[index] = {
                        "status": "moved_metadata_failed",
                        "new_path": tf,
                        "error": str(exc),
                        "moved": True,
                    }
        if files_with_args:
            exiftool_args = [build_args(asset, tf) for _, asset, tf in files_with_args]
            try:
                outputs = exiftool_session.execute_batch(exiftool_args)
                for (index, _asset, tf), output in zip(files_with_args, outputs):
                    if _exiftool_output_has_error(output):
                        results[index] = {
                            "status": "moved_metadata_failed",
                            "new_path": tf,
                            "error": f"ExifTool metadata write failed for {tf.name}",
                            "moved": True,
                        }
                    else:
                        results[index] = {"status": "committed", "new_path": tf, "error": None, "moved": True}
            except Exception as exc:
                for index, _asset, tf in files_with_args:
                    results[index] = {
                        "status": "moved_metadata_failed",
                        "new_path": tf,
                        "error": f"ExifTool metadata write failed: {exc}",
                        "moved": True,
                    }

    for index, _asset, target_file in prepared:
        if results[index] is None:
            results[index] = {"status": "committed", "new_path": target_file, "error": None, "moved": True}

    return [
        r
        if r is not None
        else {"status": "failed", "new_path": None, "error": "asset was not committed", "moved": False}
        for r in results
    ]


def execute_commit_batch(
    assets: list[dict[str, Any]],
    target_dir: Path,
    sort_into_folders: bool,
    exiftool_session: Any,
    skip_rename: bool = False,
    skip_metadata: bool = False,
    *,
    document_extensions: Collection[str],
    audio_extensions: Collection[str],
    video_extensions: Collection[str],
    fs_path: Any = None,
) -> list[str | Path]:
    """Legacy (CLI) wrapper over the structured batch commit: relative-path /
    'ERROR:<message>' strings, one per asset, in input order."""
    structured = _execute_commit_batch_structured(
        assets, target_dir, sort_into_folders, exiftool_session,
        skip_rename=skip_rename, skip_metadata=skip_metadata,
        document_extensions=document_extensions,
        audio_extensions=audio_extensions,
        video_extensions=video_extensions,
        fs_path=fs_path,
    )
    out: list[str | Path] = []
    for result in structured:
        if result["status"] in ("failed", "moved_metadata_failed"):
            out.append(f"ERROR:{result['error']}")
        else:
            out.append(_commit_result(result["new_path"], target_dir, skip_rename))
    return out


def _commit_result(target_file: Path, target_dir: Path, skip_rename: bool) -> str | Path:
    """Build a commit result: the target path (copy mode) or its relative path."""
    if skip_rename:
        return target_file
    return target_file.relative_to(target_dir)


def _exiftool_output_has_error(output: str) -> bool:
    """Return True when an ExifTool output block contains a hard error marker."""
    return bool(re.search(r"(?m)^\s*Error\s*:", output or ""))
