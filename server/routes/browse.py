"""GET /api/browse — list a folder's files and subfolders (media-flagged)."""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query

import engine
from server import deps
from server.schemas import BrowseResponse

router = APIRouter(prefix="/api", tags=["browse"])


def logical_drives() -> list[str]:
    """Return mounted drive roots so the picker can switch volumes."""
    if os.name != "nt":
        return []
    try:
        import ctypes

        mask = ctypes.windll.kernel32.GetLogicalDrives()  # type: ignore[attr-defined]
    except Exception:
        return []
    drives = []
    for index in range(26):
        if mask & (1 << index):
            drive = f"{chr(ord('A') + index)}:\\"
            if Path(drive).exists():
                drives.append(drive)
    return drives


def _is_media(name: str) -> str | None:
    """Return a media kind for ``name`` if it matches an engine extension set."""
    suffix = Path(name).suffix.lower()
    if suffix in engine.VIDEO_EXTENSIONS:
        return "video"
    if suffix in engine.IMAGE_EXTENSIONS:
        return "image"
    if suffix in engine.AUDIO_EXTENSIONS:
        return "audio"
    if suffix in engine.DOCUMENT_EXTENSIONS:
        return "document"
    return None


@router.get("/browse", dependencies=[Depends(deps.require_auth)])
def browse(
    path: str = Query(default="", description="Folder path to list"),
    limit: int | None = Query(
        default=None, ge=1, le=20000, description="Max entries returned per list (default: all)"
    ),
    q: str = Query(default="", description="Only entries whose name contains this text"),
    offset: int = Query(default=0, ge=0, description="Skip this many matching entries per list"),
    recursive: bool = Query(
        default=False, description="Search subfolders too (scanned-entry capped)"
    ),
) -> BrowseResponse:
    """List files and subfolders of ``path`` (default: the user's home dir).

    This endpoint can enumerate any folder the backend process can read, so it
    is one of the few *read* routes gated by ``deps.require_auth``: when LAN
    auth is enabled, a caller must present a bearer token (desktop mode is
    already covered by the shell's own bearer-token middleware).

    The path is resolved and validated to exist; listings are not restricted to a
    server root (the directory picker is expected to choose arbitrary local
    folders). Returns media-kind flags per entry.

    ``limit``/``q`` exist so huge folders can be paged/searched server-side
    instead of shipping (and rendering) every entry: with no ``limit`` the
    response is the full listing exactly as before, plus ``total_folders`` /
    ``total_files`` (matching counts before limiting) and ``truncated``.
    ``offset`` pages per list over the matching entries; ``recursive``
    searches subfolders as well (matching by name at any depth, scanned
    entries capped at 20,000 with ``scanned_capped`` reported).
    """
    root = Path.home()
    target = Path(path) if path else root
    try:
        target = target.resolve()
    except (OSError, RuntimeError):
        raise HTTPException(status_code=400, detail="invalid path")

    if not target.exists() or not target.is_dir():
        raise HTTPException(status_code=404, detail="path does not exist or is not a directory")

    needle = q.strip().lower()
    folders: list[dict] = []
    files: list[dict] = []
    total_folders = 0
    total_files = 0
    scanned_capped = False

    def consider(entry: Path) -> None:
        nonlocal total_folders, total_files
        if needle and needle not in entry.name.lower():
            return
        if entry.is_dir():
            ordinal = total_folders
            total_folders += 1
            if ordinal >= offset and (limit is None or len(folders) < limit):
                folders.append({"name": entry.name, "path": str(entry), "kind": "folder"})
        elif entry.is_file():
            ordinal = total_files
            total_files += 1
            if ordinal >= offset and (limit is None or len(files) < limit):
                kind = _is_media(entry.name)
                files.append(
                    {
                        "name": entry.name,
                        "path": str(entry),
                        "kind": kind or "other",
                        "is_media": kind is not None,
                        "size": entry.stat().st_size,
                    }
                )

    try:
        if recursive:
            scanned = 0
            for root, dirs, filenames in os.walk(target):
                dirs.sort(key=str.lower)
                for name in dirs:
                    scanned += 1
                    if scanned > 20000:
                        scanned_capped = True
                        break
                    consider(Path(root) / name)
                if scanned_capped:
                    break
                for name in sorted(filenames, key=str.lower):
                    scanned += 1
                    if scanned > 20000:
                        scanned_capped = True
                        break
                    consider(Path(root) / name)
                if scanned_capped:
                    break
        else:
            for entry in sorted(target.iterdir(), key=lambda e: e.name.lower()):
                consider(entry)
    except PermissionError:
        raise HTTPException(status_code=403, detail="permission denied")

    return BrowseResponse(
        path=str(target),
        parent=str(target.parent) if target != target.parent else None,
        drives=logical_drives(),
        folders=folders,
        files=files,
        total_folders=total_folders,
        total_files=total_files,
        truncated=total_folders > offset + len(folders) or total_files > offset + len(files),
        scanned_capped=scanned_capped,
    )
