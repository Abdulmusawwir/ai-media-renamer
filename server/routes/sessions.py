"""GET/POST/DELETE /api/sessions — session persistence helpers."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException

import engine
from server import deps
from server.schemas import (
    SessionCreateRequest,
    SessionInfo,
    SessionLoadResponse,
    SessionsListResponse,
)

router = APIRouter(prefix="/api", tags=["sessions"])

SESSION_DIR = engine.SESSION_DIR


def _safe_session_path(session_id: str) -> Path:
    """Resolve ``session_id`` to a path confined to ``SESSION_DIR``.

    Rejects names containing path separators or ``..`` so a crafted id cannot
    escape the session directory (path-traversal guard).
    """
    if not session_id or "/" in session_id or "\\" in session_id or ".." in session_id:
        raise HTTPException(status_code=400, detail="invalid session id")
    candidate = (SESSION_DIR / session_id).resolve()
    if candidate.parent != SESSION_DIR.resolve():
        raise HTTPException(status_code=400, detail="invalid session id")
    return candidate


@router.get("/sessions", dependencies=[Depends(deps.require_auth)])
def list_sessions() -> SessionsListResponse:
    """List saved session files (newest first)."""
    sessions = engine.list_sessions()
    # ``path`` is a Path; serialize to str for JSON.
    return SessionsListResponse(
        sessions=[
            SessionInfo(
                path=str(s["path"]),
                created=s["created"],
                asset_count=s["asset_count"],
            )
            for s in sessions
        ]
    )


@router.post("/sessions", dependencies=[Depends(deps.require_auth)])
def create_session(req: SessionCreateRequest) -> dict:
    """Save the current staging set as a session file."""
    if not deps.ACTIVE_STAGING:
        raise HTTPException(status_code=400, detail="no active staging to save")
    path = engine.save_session(deps.ACTIVE_STAGING, {}, req.settings)
    return {"saved": True, "path": str(path)}


@router.get("/sessions/{session_id}", dependencies=[Depends(deps.require_auth)])
def load_session_by_id(session_id: str) -> SessionLoadResponse:
    """Load a session by its filename (e.g. ``session_2026-01-01_120000.json``)."""
    candidate = _safe_session_path(session_id)
    try:
        data = engine.load_session(candidate)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=404, detail=f"session not found: {exc}")
    staged = data.get("staged_assets", [])
    deps.set_active_staging(staged)
    deps.write_staging_draft()
    return SessionLoadResponse(
        loaded=session_id,
        asset_count=len(staged),
        settings=data.get("settings") or {},
    )


@router.delete("/sessions/{session_id}", dependencies=[Depends(deps.require_auth)])
def delete_session_by_id(session_id: str) -> dict:
    """Delete a saved session file."""
    candidate = _safe_session_path(session_id)
    ok = engine.delete_session(candidate)
    if not ok:
        raise HTTPException(status_code=404, detail="session not found")
    return {"deleted": session_id}
