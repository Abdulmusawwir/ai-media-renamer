"""Shared dependencies and in-memory session state for the v2 backend.

The server is stateless per-request, so the "current" staging set is kept in a
module-level list (``ACTIVE_STAGING``). This is sufficient for a single-user
local/LAN app and will be replaced by a persistence layer in a later phase.
"""

from __future__ import annotations

import json
import logging
import os
import threading

from fastapi import HTTPException, Request

import engine
from server import auth, desktop

# In-memory staging set for the active session. Holds the same dict schema the
# engine/CLI use, with ``original_path`` coerced to ``str`` for JSON safety.
ACTIVE_STAGING: list[dict] = []

# A single cancel flag shared by the currently running analysis. Good enough for
# a one-job-at-a-time local tool; a future revision can key this per connection.
_analysis_cancel: threading.Event | None = None
_analysis_lock = threading.Lock()

# Authoritative busy flags surfaced by ``GET /api/desktop/status``. These are
# the single source of truth for the desktop shell and SPA; never infer busy
# state from client-side component state.
_analysis_running = False
_commit_running = False
_running_lock = threading.Lock()


def set_analysis_running(value: bool) -> None:
    """Update the authoritative analysis busy flag."""
    global _analysis_running
    with _running_lock:
        _analysis_running = bool(value)


def analysis_running() -> bool:
    """Return True while an analysis run is in progress."""
    with _running_lock:
        return _analysis_running


def set_commit_running(value: bool) -> None:
    """Update the authoritative commit busy flag."""
    global _commit_running
    with _running_lock:
        _commit_running = bool(value)


def commit_running() -> bool:
    """Return True while a commit is in progress."""
    with _running_lock:
        return _commit_running


# Last analysis run identity/state, exposed additively on GET /staging so a
# client whose socket dropped can probe whether ITS run finished (matched
# by run id) instead of adopting whatever staging happens to contain.
_run_state: dict | None = None
_run_state_lock = threading.Lock()


def set_run_state(state: dict | None) -> None:
    global _run_state
    with _run_state_lock:
        _run_state = dict(state) if state is not None else None


def get_run_state() -> dict | None:
    with _run_state_lock:
        if _run_state is None:
            return None
        copied = dict(_run_state)
        copied["errors"] = list(_run_state.get("errors") or [])
        return copied


def update_run_state(**fields) -> None:
    global _run_state
    with _run_state_lock:
        if _run_state is None:
            _run_state = {}
        _run_state.update(fields)


def get_cancel_event() -> threading.Event:
    """Return (creating if needed) the shared analysis cancel event."""
    global _analysis_cancel
    with _analysis_lock:
        if _analysis_cancel is None:
            _analysis_cancel = threading.Event()
        return _analysis_cancel


def reset_cancel_event() -> threading.Event:
    """Clear and return a fresh cancel event for a new analysis run."""
    global _analysis_cancel
    with _analysis_lock:
        _analysis_cancel = threading.Event()
        return _analysis_cancel


def get_active_staging() -> list[dict]:
    """Return the current in-memory staging list (a copy for safety)."""
    return list(ACTIVE_STAGING)


def set_active_staging(assets: list[dict]) -> None:
    """Replace the in-memory staging list."""
    ACTIVE_STAGING.clear()
    ACTIVE_STAGING.extend(assets)


# Staging draft persistence: autosave PUTs were memory-only, so a backend
# restart silently lost even "saved" edits. The draft mirrors ACTIVE_STAGING
# to disk (without base64 thumbnails) on explicit save points and is
# restored at startup when memory is empty. Writes are atomic (temp+replace).
DRAFT_FILE = engine.USER_DATA_DIR / "staging-draft.json"
_draft_lock = threading.Lock()


def write_staging_draft(rows: list[dict] | None = None) -> None:
    """Atomically persist the staging draft (thumbnails excluded)."""
    source = ACTIVE_STAGING if rows is None else rows
    snapshot = [
        {k: v for k, v in row.items() if k != "base64_data"} for row in source
    ]
    try:
        with _draft_lock:
            DRAFT_FILE.parent.mkdir(parents=True, exist_ok=True)
            tmp = DRAFT_FILE.with_name(DRAFT_FILE.name + ".tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(snapshot, f, default=str)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, DRAFT_FILE)
    except Exception:
        logging.getLogger(__name__).warning("staging draft write failed", exc_info=True)


def load_staging_draft() -> int:
    """Restore ACTIVE_STAGING from the draft file when memory is empty.

    Returns the number of rows restored (0 when no usable draft). A corrupt
    draft degrades to empty staging with a warning, never blocks startup.
    """
    with _draft_lock:
        if ACTIVE_STAGING:
            return 0
        try:
            if not DRAFT_FILE.exists():
                return 0
            data = json.loads(DRAFT_FILE.read_text(encoding="utf-8"))
        except Exception:
            logging.getLogger(__name__).warning("staging draft unreadable; starting empty", exc_info=True)
            return 0
    if not isinstance(data, list) or not data:
        return 0
    rows = [r for r in data if isinstance(r, dict)]
    set_active_staging(rows)
    return len(rows)


def clear_staging_draft() -> None:
    """Remove the staging draft file if present."""
    try:
        DRAFT_FILE.unlink(missing_ok=True)
    except Exception:
        logging.getLogger(__name__).warning("staging draft clear failed", exc_info=True)


def sanitize_config(cfg: dict) -> dict:
    """Return a deep-ish copy of ``cfg`` with sensitive keys removed.

    There are no API keys today, but be defensive: drop any key whose name
    contains ``key``, ``secret``, or ``token`` (case-insensitive), anywhere in
    the nested structure.
    """
    if isinstance(cfg, dict):
        clean = {}
        for k, v in cfg.items():
            if isinstance(k, str) and any(
                bad in k.lower() for bad in ("key", "secret", "token", "password")
            ):
                continue
            clean[k] = sanitize_config(v)
        return clean
    if isinstance(cfg, list):
        return [sanitize_config(item) for item in cfg]
    return cfg


def get_engine_config() -> dict:
    """Return the current engine config with sensitive keys stripped."""
    return sanitize_config(engine.config)


def make_exiftool_session():
    """Create a fresh ExifTool IPC session from the engine."""
    return engine.ExifToolSession()


async def require_auth(request: Request) -> None:
    """Env-gated auth dependency for sensitive routes.

    When ``AMR_AUTH_ENABLED`` is truthy, this extracts the
    ``Authorization: Bearer <token>`` header, verifies it via
    :func:`server.auth.verify_token`, and raises ``HTTPException(401)`` on
    missing or invalid tokens. When auth is disabled it is a no-op, preserving
    the unauthenticated local dev flow.
    """
    # Desktop mode owns auth through its bearer-token middleware; the optional
    # LAN JWT path must never stack a second check on top of it.
    if desktop.desktop_mode() or not auth.AUTH_ENABLED:
        return
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing bearer token")
    token = header[len("Bearer "):].strip()
    claims = auth.verify_token(token)
    if claims is None:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
