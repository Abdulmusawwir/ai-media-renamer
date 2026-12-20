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
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone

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


# ---------------------------------------------------------------------------
# Local AI server activity (idle unloading)
# ---------------------------------------------------------------------------
# The local llama-server keeps its model in VRAM/RAM for as long as it runs.
# The watchdog uses this clock to stop an app-owned server once nothing has
# used it for a while, and this flag remembers that the stop was deliberate so
# the watchdog does not immediately start it again.
_llm_activity_lock = threading.Lock()
_llm_last_used = time.monotonic()
_llm_hibernated = False


def note_llm_activity() -> None:
    """Record that the local AI server is in use (or about to be)."""
    global _llm_last_used, _llm_hibernated
    with _llm_activity_lock:
        _llm_last_used = time.monotonic()
        _llm_hibernated = False


def llm_idle_seconds() -> float:
    """Seconds since the local AI server was last used."""
    with _llm_activity_lock:
        return time.monotonic() - _llm_last_used


def set_llm_hibernated(value: bool) -> None:
    """Mark the server as deliberately unloaded (or wanted again)."""
    global _llm_last_used, _llm_hibernated
    with _llm_activity_lock:
        _llm_hibernated = bool(value)
        if not value:
            _llm_last_used = time.monotonic()


def llm_hibernated() -> bool:
    """True when the server was stopped on purpose to free memory."""
    with _llm_activity_lock:
        return _llm_hibernated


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


# Replay buffer for the current/last analysis run: every emitted event is
# stored with a monotonic seq (base64 thumbnails stripped by the caller) so
# a client whose socket dropped can resume with after_seq instead of
# re-sending the file list (which would start a second run).
_run_events: list[dict] = []
_run_event_seq = 0
_run_events_lock = threading.RLock()
_run_subscriber = None
_run_subscriber_send = None
_RUN_EVENTS_CAP = 5000


@contextmanager
def run_event_route_lock() -> Iterator[None]:
    """Serialize buffer appends, subscriber changes, and send scheduling.

    A resume snapshot and the replay sends it schedules must not interleave
    with a live event emitted at the same moment; holding this lock keeps
    append order == socket order for the resumed client.
    """
    with _run_events_lock:
        yield


def reset_run_events() -> None:
    global _run_event_seq
    with _run_events_lock:
        _run_events.clear()
        _run_event_seq = 0


def append_run_event(event: dict) -> dict:
    global _run_event_seq
    with _run_events_lock:
        _run_event_seq += 1
        stored = {**event, "seq": _run_event_seq}
        _run_events.append(stored)
        if len(_run_events) > _RUN_EVENTS_CAP:
            del _run_events[: len(_run_events) - _RUN_EVENTS_CAP]
        return stored


def get_run_events(after_seq: int = 0) -> list[dict]:
    with _run_events_lock:
        return [dict(e) for e in _run_events if e.get("seq", 0) > after_seq]


def get_run_event_seq() -> int:
    with _run_events_lock:
        return _run_event_seq


def get_run_replay(run_id: str, after_seq: int = 0) -> tuple[list[dict], int, int, bool]:
    """Return (events, earliest_seq, latest_seq, gap) for a resume request.

    ``gap`` is True when the client missed events that have already fallen
    out of the capped buffer (or claims a seq from the future); the events
    still buffered after ``after_seq`` are returned for best-effort delivery
    alongside a resync signal.
    """
    after_seq = max(0, int(after_seq or 0))
    with _run_events_lock:
        events = [
            dict(e)
            for e in _run_events
            if e.get("run_id") == run_id and e.get("seq", 0) > after_seq
        ]
        earliest = int(_run_events[0].get("seq", 1)) if _run_events else _run_event_seq + 1
        latest = _run_event_seq
        gap = bool(_run_events and (after_seq < earliest - 1 or after_seq > latest))
        return events, earliest, latest, gap


def set_run_subscriber(websocket, send_cb=None) -> None:
    global _run_subscriber, _run_subscriber_send
    with _run_events_lock:
        _run_subscriber = websocket
        _run_subscriber_send = send_cb


def get_run_subscriber():
    with _run_events_lock:
        return _run_subscriber


def get_run_subscriber_send():
    with _run_events_lock:
        return _run_subscriber_send


def clear_run_subscriber(websocket) -> None:
    global _run_subscriber, _run_subscriber_send
    with _run_events_lock:
        if _run_subscriber is websocket:
            _run_subscriber = None
            _run_subscriber_send = None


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


# In-memory preview budget: a staged row can carry a base64 preview of a few
# hundred KB, and a long batch would keep every one of them in RAM for the
# life of the session (100k rows is gigabytes). Only the newest previews stay
# in memory; older rows keep the key as "" (same row shape) and the Staging
# page regenerates their hover preview from the file on disk through
# POST /api/assets/thumbnail. The file on disk is the source of truth.
STAGING_PREVIEW_CAP = 200


def cap_staging_previews(rows: list[dict], cap: int = STAGING_PREVIEW_CAP) -> int:
    """Blank the base64 preview on all but the newest ``cap`` rows (in place).

    Rows are published in analysis order, so the end of the list is the
    newest. Returns how many previews were dropped (0 when under the cap).
    """
    kept = 0
    blanked = 0
    for row in reversed(rows):
        if not row.get("base64_data"):
            continue
        if kept < cap:
            kept += 1
        else:
            row["base64_data"] = ""
            blanked += 1
    return blanked


def get_active_staging() -> list[dict]:
    """Return the current in-memory staging list (a copy for safety)."""
    return list(ACTIVE_STAGING)


def set_active_staging(assets: list[dict]) -> None:
    """Replace the in-memory staging list (previews capped)."""
    ACTIVE_STAGING.clear()
    ACTIVE_STAGING.extend(assets)
    cap_staging_previews(ACTIVE_STAGING)


# Staging draft persistence: autosave PUTs were memory-only, so a backend
# restart silently lost even "saved" edits. The draft mirrors ACTIVE_STAGING
# to disk (without base64 thumbnails) on explicit save points and is
# restored at startup when memory is empty. Writes are atomic (temp+replace).
DRAFT_FILE = engine.USER_DATA_DIR / "staging-draft.json"
_draft_lock = threading.Lock()


def _atomic_write_json(path, payload) -> None:
    """Write JSON through a temp file + replace, so readers never see a half
    file (a crash mid-write leaves the previous version intact)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, default=str)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def write_staging_draft(rows: list[dict] | None = None) -> None:
    """Atomically persist the staging draft (thumbnails excluded)."""
    source = ACTIVE_STAGING if rows is None else rows
    snapshot = [
        {k: v for k, v in row.items() if k != "base64_data"} for row in source
    ]
    try:
        with _draft_lock:
            _atomic_write_json(DRAFT_FILE, snapshot)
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


# Run journal: a crash-resumable record of the current analysis batch. It is
# written when a run starts, updated once per finished asset (never per token),
# and cleared on every graceful terminal outcome (complete / cancel / reported
# error). A backend crash leaves it "running" on disk, so the next start can
# offer to resume the files that were not processed yet. The staging draft is
# separate: rows already analysed stay in Staging regardless.
#
# The journal has two parts so the per-asset write stays O(1): the immutable
# file list (RUN_JOURNAL_FILE, written once - at 100k files it is ~10 MB) and a
# tiny mutable state (RUN_JOURNAL_STATE_FILE, a few dozen bytes rewritten per
# asset). Reading merges both; a legacy single-file journal (state absent) still
# reads as before.
RUN_JOURNAL_FILE = engine.USER_DATA_DIR / "cache" / "analysis-run.json"
RUN_JOURNAL_STATE_FILE = engine.USER_DATA_DIR / "cache" / "analysis-run.state.json"
_run_journal_lock = threading.Lock()

_JOURNAL_VERSION = 1


def _validate_run_journal(raw) -> dict | None:
    """Return a normalized journal, or None for anything unusable/corrupt."""
    if not isinstance(raw, dict):
        return None
    files = raw.get("files")
    if not isinstance(files, list) or not isinstance(raw.get("run_id"), str):
        return None
    try:
        processed = int(raw.get("processed", 0))
        total = int(raw.get("total", len(files)))
    except (TypeError, ValueError):
        return None
    if total != len(files) or processed < 0:
        return None
    entries = []
    for item in files:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
            return None
        entries.append(
            {"path": item["path"], "size": item.get("size"), "mtime": item.get("mtime")}
        )
    return {
        "version": int(raw.get("version", _JOURNAL_VERSION)),
        "run_id": raw["run_id"],
        "started_at": str(raw.get("started_at") or ""),
        "status": str(raw.get("status") or "running"),
        "total": total,
        "processed": min(processed, total),
        "files": entries,
    }


def _validate_run_state(raw) -> dict | None:
    """Return a normalized state record, or None for anything unusable."""
    if not isinstance(raw, dict) or not isinstance(raw.get("run_id"), str):
        return None
    try:
        processed = int(raw.get("processed", 0))
        total = int(raw.get("total", 0))
    except (TypeError, ValueError):
        return None
    if processed < 0 or total < 0:
        return None
    return {
        "run_id": raw["run_id"],
        "total": total,
        "processed": min(processed, total),
        "status": str(raw.get("status") or "running"),
    }


def _read_run_state_unlocked() -> tuple[bool, dict | None]:
    """Read the mutable state half: ``(present, validated)``.

    ``(False, None)`` when the file does not exist (a legacy single-file
    journal); ``(True, None)`` when it exists but is corrupt.
    """
    try:
        text = RUN_JOURNAL_STATE_FILE.read_text(encoding="utf-8")
    except FileNotFoundError:
        return False, None
    except Exception:
        return True, None
    try:
        raw = json.loads(text)
    except Exception:
        return True, None
    return True, _validate_run_state(raw)


def _read_run_journal_unlocked() -> dict | None:
    try:
        raw = json.loads(RUN_JOURNAL_FILE.read_text(encoding="utf-8"))
    except Exception:
        return None
    journal = _validate_run_journal(raw)
    if journal is None:
        return None
    present, state = _read_run_state_unlocked()
    if present:
        if state is None:
            # A corrupt state half means the progress is unknown; do not offer
            # a resume the user cannot trust.
            return None
        # A state left over from an earlier run (start crashed before it was
        # replaced) is ignored: the header of the new run wins.
        if state["run_id"] == journal["run_id"]:
            journal["processed"] = min(state["processed"], journal["total"])
            journal["status"] = state["status"]
    return journal


def start_run_journal(run_id: str, files: list[str]) -> None:
    """Write the journal for a starting run, replacing any previous one.

    Each input is recorded with its current size/mtime so a later resume can
    tell which files changed on disk in the meantime. A file that cannot be
    stat'ed is recorded with null metadata (and will count as changed if it
    appears later). The file list is written once; per-asset progress goes to
    the small state file.
    """
    entries = []
    for raw_path in files:
        path = str(raw_path)
        try:
            stat = os.stat(path)
            size, mtime = stat.st_size, stat.st_mtime
        except OSError:
            size = mtime = None
        entries.append({"path": path, "size": size, "mtime": mtime})
    journal = {
        "version": _JOURNAL_VERSION,
        "run_id": run_id,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "status": "running",
        "total": len(entries),
        "processed": 0,
        "files": entries,
    }
    state = {
        "run_id": run_id,
        "total": len(entries),
        "processed": 0,
        "status": "running",
    }
    try:
        with _run_journal_lock:
            # Header first: a crash between the two writes leaves a resumable
            # journal at processed 0 rather than an orphan state file.
            _atomic_write_json(RUN_JOURNAL_FILE, journal)
            _atomic_write_json(RUN_JOURNAL_STATE_FILE, state)
    except Exception:
        logging.getLogger(__name__).warning("run journal write failed", exc_info=True)


def update_run_journal(processed: int | None = None, status: str | None = None) -> None:
    """Advance the journal after one asset (or mark a status). Best-effort.

    Only the tiny state file is rewritten - never the file list - so the cost
    per asset does not grow with the batch size.
    """
    try:
        with _run_journal_lock:
            present, state = _read_run_state_unlocked()
            if not present or state is None:
                return
            if processed is not None:
                state["processed"] = max(0, min(int(processed), state["total"]))
            if status is not None:
                state["status"] = status
            _atomic_write_json(RUN_JOURNAL_STATE_FILE, state)
    except Exception:
        logging.getLogger(__name__).warning("run journal update failed", exc_info=True)


def read_run_journal() -> dict | None:
    """The current journal, or None when absent/corrupt."""
    with _run_journal_lock:
        return _read_run_journal_unlocked()


def clear_run_journal() -> None:
    """Remove both journal halves (a terminal run has nothing left to resume)."""
    try:
        with _run_journal_lock:
            RUN_JOURNAL_FILE.unlink(missing_ok=True)
            RUN_JOURNAL_STATE_FILE.unlink(missing_ok=True)
    except Exception:
        logging.getLogger(__name__).warning("run journal clear failed", exc_info=True)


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
