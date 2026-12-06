"""GET /api/browse — list a folder's files and subfolders (media-flagged)."""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query

import engine
from server import deps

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
) -> dict:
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
    try:
        for entry in sorted(target.iterdir(), key=lambda e: e.name.lower()):
            if needle and needle not in entry.name.lower():
                continue
            if entry.is_dir():
                total_folders += 1
                if limit is None or len(folders) < limit:
                    folders.append({"name": entry.name, "path": str(entry), "kind": "folder"})
            elif entry.is_file():
                total_files += 1
                if limit is None or len(files) < limit:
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
    except PermissionError:
        raise HTTPException(status_code=403, detail="permission denied")

    return {
        "path": str(target),
        "parent": str(target.parent) if target != target.parent else None,
        "drives": logical_drives(),
        "folders": folders,
        "files": files,
        "total_folders": total_folders,
        "total_files": total_files,
        "truncated": total_folders > len(folders) or total_files > len(files),
    }
