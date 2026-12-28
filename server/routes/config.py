"""GET/PUT /api/config — read and patch the engine configuration."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

import engine
from server import deps
from server.schemas import ConfigPutRequest

router = APIRouter(prefix="/api", tags=["config"])


@router.get("/config", dependencies=[Depends(deps.require_auth)])
def get_config() -> dict:
    """Return the current config with sensitive keys stripped."""
    return deps.get_engine_config()


@router.put("/config", dependencies=[Depends(deps.require_auth)])
def put_config(req: ConfigPutRequest) -> dict:
    """Merge a partial config patch, persist it, then reload from disk."""
    patch = req.patch
    if not isinstance(patch, dict):
        raise HTTPException(status_code=400, detail="patch must be an object")
    _validate_model_folders(patch)
    _validate_whisper_model(patch)

    config = engine.config
    _deep_merge(config, patch)

    try:
        engine.save_config()
        engine.reload_config()
    except Exception as exc:  # pragma: no cover - surface config write failures
        raise HTTPException(status_code=500, detail=f"failed to save config: {exc}")

    return deps.get_engine_config()


def _deep_merge(base: dict, override: dict) -> None:
    """Recursively merge ``override`` into ``base`` in place."""
    for key, value in override.items():
        if key in base and isinstance(base[key], dict) and isinstance(value, dict):
            _deep_merge(base[key], value)
        else:
            base[key] = value


def _normalize_folder_list(value: Any) -> list[str]:
    """Parse a model folder setting the way ``engine._llamacpp_install_dirs`` does.

    Accepts a list of paths or a single ``;``-separated string, trimming blanks.
    """
    if value is None:
        return []
    if isinstance(value, str):
        parts: list[Any] = value.split(";")
    elif isinstance(value, list):
        parts = value
    else:
        raise HTTPException(
            status_code=400,
            detail="model folders must be a list of paths or a ;-separated string",
        )
    return [str(part).strip() for part in parts if str(part).strip()]


def _validate_whisper_model(patch: dict) -> None:
    """Reject a Whisper size outside the allow-list before persisting.

    ``engine.whisper_model_size`` already falls back to ``base`` for unknown
    values (so a hand-edited config cannot inject a path into faster-whisper),
    but a save that silently stores a different value than the UI picked
    would confuse everyone: reject here, and the Settings UI shows the
    reason inline.
    """
    model = patch.get("model")
    if not isinstance(model, dict) or "whisper_model" not in model:
        return
    value = model.get("whisper_model")
    if value not in engine.WHISPER_MODEL_SIZES:
        raise HTTPException(
            status_code=400,
            detail=(
                "whisper_model must be one of: "
                + ", ".join(engine.WHISPER_MODEL_SIZES)
            ),
        )


def _validate_model_folders(patch: dict) -> None:
    """Reject model folders that do not exist before anything is persisted.

    A missing folder is almost always a typo or an unplugged drive; saving it
    would leave a path that silently finds no models and is hard to diagnose
    later. The PUT error reaches the UI inline, naming the offending folder.
    """
    model = patch.get("model")
    if not isinstance(model, dict):
        return
    llamacpp = model.get("llamacpp")
    if not isinstance(llamacpp, dict):
        return

    folders: list[str] = []
    if "model_dir" in llamacpp:
        raw = llamacpp["model_dir"]
        if raw is not None and not isinstance(raw, str):
            raise HTTPException(status_code=400, detail="model_dir must be a folder path")
        folder = (raw or "").strip()
        if folder:
            folders.append(folder)
    if "scan_dirs" in llamacpp:
        folders.extend(_normalize_folder_list(llamacpp["scan_dirs"]))

    for folder in folders:
        if not Path(folder).expanduser().is_dir():
            raise HTTPException(
                status_code=400,
                detail=f"Model folder does not exist: {folder}",
            )
