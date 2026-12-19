"""In-app setup: run the Python setup engine and stream progress to the SPA.

The Tk wizard and this API both call ``bootstrap.run_setup_flow``. Only the
progress reporter differs, so there is one setup engine to maintain.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

import bootstrap
import engine
from server import deps
from server.schemas import (
    SetupInstalled,
    SetupLocalModel,
    SetupPlanResponse,
    SetupStartRequest,
    SetupUseCase,
)

router = APIRouter(prefix="/api/setup", tags=["setup"])


_lock = threading.Lock()
_cancel = threading.Event()
_last_event_at = 0.0
_state: dict[str, Any] = {
    "running": False,
    "success": None,
    "error": None,
    "profile": [],
    "label": "",
    "info": "",
    "progress": 0,
    "events": [],
}


class _Progress:
    """Adapter from the setup engine's Tk-like progress API to JSON events."""

    def set_step(self, step: int, label: str) -> None:
        self._event(step=step, label=label)

    def set_progress(self, value: int) -> None:
        self._event(progress=int(value))

    def set_info(self, info: str) -> None:
        self._event(info=str(info))

    def update(self) -> None:
        # Every install step calls update(); that is the cooperative cancel
        # point. An in-flight download stops at its next progress callback.
        if _cancel.is_set():
            raise bootstrap.SetupCancelledError()

    def close(self) -> None:
        pass

    def show_update(self, info: dict[str, Any]) -> None:
        self._event(info="Update available (skipped during in-app setup)")

    def wait_for_user(self) -> None:
        pass

    def _event(self, **fields: Any) -> None:
        global _last_event_at
        with _lock:
            for key in ("label", "info", "progress"):
                if key in fields:
                    _state[key] = fields[key]
            # Download callbacks fire per chunk; keep the log readable by
            # appending label changes always and progress/info at most 1/s.
            now = time.time()
            if "label" in fields or now - _last_event_at >= 1.0:
                _state["events"].append({"at": now, **fields})
                if len(_state["events"]) > 200:
                    _state["events"].pop(0)
                _last_event_at = now


def _worker(profile: list[str], skip_models: bool = False) -> None:
    try:
        result = bootstrap.run_setup_flow(
            profile,
            _Progress(),
            no_launch=True,
            no_update_check=True,
            force_setup=True,
            onboarded=True,
            skip_models=skip_models,
        )
        with _lock:
            _state["success"] = result == 0
    except bootstrap.SetupCancelledError:
        with _lock:
            _state["error"] = "cancelled"
    except Exception as exc:  # surface real failures to the SPA and debug.log
        bootstrap._log(f"in-app setup failed: {type(exc).__name__}: {exc}")
        with _lock:
            _state["error"] = str(exc)
    finally:
        with _lock:
            _state["running"] = False


@router.get("/plan", dependencies=[Depends(deps.require_auth)])
def setup_plan() -> SetupPlanResponse:
    """Use cases, their needs, the recommended GGUF and any local models."""
    needs = engine.use_cases_needs(list(engine.SETUP_USE_CASES))
    return SetupPlanResponse(
        use_cases=[
            SetupUseCase(
                key=key,
                label=value.get("label", key),
                desc=value.get("desc", ""),
                needs=sorted(value.get("needs", set())),
            )
            for key, value in engine.SETUP_USE_CASES.items()
        ],
        needs=sorted(needs),
        recommendations=engine.recommended_llamacpp_models(list(engine.SETUP_USE_CASES)),
        installed=SetupInstalled(
            llamacpp=bool(engine._resolve_binary_path("llama-server")),
            ffmpeg=bool(engine._resolve_binary_path("ffmpeg")),
            exiftool=bool(engine._resolve_binary_path("exiftool")),
        ),
        disk_free_bytes=engine.disk_free_bytes(),
        local_models=[
            SetupLocalModel(
                id=str(model.get("id") or ""),
                name=str(model.get("name") or ""),
                vision=bool(model.get("vision")),
                ctx=model.get("ctx"),
                source=str(model.get("source_name") or ""),
                folder=str(Path(model.get("model_path") or "").parent),
            )
            for model in engine.find_local_models()
        ],
    )


@router.post("/start", dependencies=[Depends(deps.require_auth)])
def start_setup(req: SetupStartRequest) -> dict:
    """Start setup in a background thread; poll ``/status`` for progress."""
    profile = list(dict.fromkeys(req.profile))
    invalid = [key for key in profile if key not in engine.SETUP_USE_CASES]
    if invalid:
        raise HTTPException(status_code=400, detail=f"unknown use cases: {invalid}")
    if not profile:
        raise HTTPException(status_code=400, detail="select at least one use case")
    global _last_event_at
    with _lock:
        _last_event_at = 0.0
        if _state["running"]:
            raise HTTPException(status_code=409, detail="setup is already running")
        _cancel.clear()
        _state.update(
            running=True,
            success=None,
            error=None,
            profile=profile,
            label="",
            info="",
            progress=0,
            events=[],
        )
    threading.Thread(
        target=_worker,
        args=(profile, bool(req.skip_models)),
        name="in-app-setup",
        daemon=True,
    ).start()
    return {"accepted": True, "profile": profile}


@router.get("/status", dependencies=[Depends(deps.require_auth)])
def setup_status() -> dict:
    """Current setup state, including the latest progress events."""
    with _lock:
        return dict(_state)


@router.post("/cancel", dependencies=[Depends(deps.require_auth)])
def cancel_setup() -> dict:
    """Request cooperative cancellation at the next setup step."""
    with _lock:
        if not _state["running"]:
            return {"accepted": False, "detail": "no setup running"}
        _cancel.set()
    return {"accepted": True}

