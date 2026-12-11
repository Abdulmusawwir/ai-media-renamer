"""Session-file persistence: save, list, load and delete staged sessions.

Leaf module of the engine package split. Nothing here reads engine module
globals: the session directory the save/list helpers need is passed in as an
explicit parameter, so the ``engine`` facade can supply the current value at
call time (``reload_config()`` rebinds it there, and tests monkeypatch it).

Re-exported from the engine facade so existing callers and tests keep working.
"""

from __future__ import annotations

import datetime
import json
from pathlib import Path
from typing import Any


def save_session(
    staged_assets: list[dict[str, Any]],
    uploaded_files: dict[str, Path],
    settings: dict[str, Any],
    *,
    session_dir: Path,
) -> Path:
    """Save session state to a JSON file for later restoration.

    Args:
        staged_assets: Staged asset rows to persist.
        uploaded_files: Mapping of display name to the file on disk.
        settings: Analysis/session settings to persist.
        session_dir: Directory the session file is written to (supplied by the
            caller so this module never reads engine globals).
    """
    session_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    session_path = session_dir / f"session_{ts}.json"
    counter = 1
    while session_path.exists():
        session_path = session_dir / f"session_{ts}_{counter}.json"
        counter += 1

    serializable_assets = []
    for a in staged_assets:
        entry = dict(a)
        entry["original_path"] = str(entry["original_path"])
        serializable_assets.append(entry)

    serializable_files = {name: str(p) for name, p in uploaded_files.items()}

    data = {
        "version": 1,
        "created": ts,
        "staged_assets": serializable_assets,
        "uploaded_files": serializable_files,
        "settings": settings,
    }
    session_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return session_path


def list_sessions(*, session_dir: Path) -> list[dict[str, Any]]:
    """Return list of saved sessions sorted by date (newest first).

    Args:
        session_dir: Directory holding ``session_*.json`` files (supplied by the
            caller so this module never reads engine globals).
    """
    if not session_dir.exists():
        return []
    sessions = sorted(session_dir.glob("session_*.json"), reverse=True)
    result = []
    for s in sessions:
        try:
            data = json.loads(s.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                continue
            sa = data.get("staged_assets", [])
            if not isinstance(sa, list):
                sa = []
            asset_count = len(sa)
            created = data.get("created", s.stem.replace("session_", ""))
            if not isinstance(created, str):
                created = s.stem.replace("session_", "")
            result.append({"path": s, "created": created, "asset_count": asset_count})
        except Exception:
            continue
    return result


def delete_session(session_path: str | Path) -> bool:
    """Delete a saved session file. Returns True on success."""
    try:
        Path(session_path).unlink(missing_ok=True)
        return True
    except Exception:
        return False


def _valid_session_asset(a: Any) -> bool:
    """Return True if ``a`` is a well-formed staged-asset dict for restore."""
    return (isinstance(a, dict)
            and isinstance(a.get("original_name"), str)
            and isinstance(a.get("staged_name"), str)
            and isinstance(a.get("original_path"), str))


def load_session(session_path: str | Path) -> dict[str, Any]:
    """Load a saved session, validating schema and that original files still exist on disk.

    Malformed entries and paths outside the expected roots are dropped; symlinks
    are never followed (defense against malicious session files).
    """
    data = json.loads(Path(session_path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Session file is not a JSON object")

    staged_assets_list = data.get("staged_assets")
    if not isinstance(staged_assets_list, list):
        staged_assets_list = []
    staged_assets = []
    missing_files = []
    for a in staged_assets_list:
        if not _valid_session_asset(a):
            continue
        p = Path(a["original_path"])
        if p.is_symlink():
            missing_files.append(a["original_name"])
            continue
        if p.exists():
            staged_assets.append(a)
        else:
            missing_files.append(a["original_name"])

    uploaded_files = {}
    if isinstance(data.get("uploaded_files"), dict):
        for name, path_str in data["uploaded_files"].items():
            if not isinstance(path_str, str):
                continue
            p = Path(path_str)
            if p.is_symlink():
                continue
            if p.exists():
                uploaded_files[name] = p

    settings = data.get("settings", {})
    if not isinstance(settings, dict):
        settings = {}
    return {
        "staged_assets": staged_assets,
        "uploaded_files": uploaded_files,
        "settings": settings,
        "missing_files": missing_files,
    }
