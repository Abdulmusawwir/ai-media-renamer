"""GET /api/models, POST /api/models/download, GET /api/models/{name}/download-status.

Model catalog + background model downloads. The download runs in a daemon
thread and reports progress through an in-memory state dict keyed by model name.
"""

from __future__ import annotations

import copy
import threading
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

import engine
from server import deps
from server.schemas import (
    ActiveLocalModel,
    InstalledModelEntry,
    InstalledModelsResponse,
    LocalModelServer,
    ModelActivateRequest,
    ModelActivateResponse,
    ModelCatalogEntry,
    ModelDownloadStatus,
    ModelsDownloadRequest,
    ModelsResponse,
    ModelTestResponse,
)

router = APIRouter(prefix="/api", tags=["models"])

# In-memory download progress/state keyed by model name. Good enough for a
# single-user local/LAN tool; a later phase can back this with persistence.
_DOWNLOAD_STATE: dict[str, dict[str, Any]] = {}
_STATE_LOCK = threading.Lock()
# One activation at a time: it rewrites config and restarts the AI server.
_ACTIVATE_LOCK = threading.Lock()


def _record_state(name: str, **fields: Any) -> None:
    with _STATE_LOCK:
        state = _DOWNLOAD_STATE.get(name, {})
        state.update(fields)
        _DOWNLOAD_STATE[name] = state


@router.get("/models", dependencies=[Depends(deps.require_auth)])
def get_models() -> ModelsResponse:
    """Return registered providers, the active provider, and available models."""
    providers = engine.list_providers()
    current = engine.CURRENT_PROVIDER

    models: list[str] = []
    try:
        provider = engine.get_provider(current)
        models = provider.available_models()
    except Exception:
        models = []

    # Lightweight catalog built from config-stored provider model lists.
    catalog: list[ModelCatalogEntry] = []
    model_cfg = engine.config.get("model", {})
    for pname in providers:
        pconf = model_cfg.get("providers", {}).get(pname, {})
        for m in pconf.get("models", []):
            catalog.append(ModelCatalogEntry(provider=pname, name=m))

    return ModelsResponse(
        providers=providers,
        current_provider=current,
        models=models,
        catalog=catalog,
    )


def _make_progress_callback(name: str):
    """Return an ``on_progress`` callback bound to ``name`` via a closure.

    Binding the model name per download removes the old shared
    ``_current_download_name`` global, which was racy when two downloads ran.
    """

    def _on_progress(downloaded: int, total: int) -> None:
        _record_state(name, downloaded=downloaded, total=total)

    return _on_progress


def _run_download(name: str) -> None:
    """Background worker: download ``name`` and record its progress/state."""
    try:
        engine.download_llamacpp_model(name, on_progress=_make_progress_callback(name))
        _record_state(name, state="done", error=None)
    except Exception as exc:  # surface the failure to the status endpoint
        _record_state(name, state="error", error=str(exc))


def models_active_downloads() -> bool:
    """Return True when any model download is currently in the ``downloading`` state."""
    with _STATE_LOCK:
        return any(
            state.get("state") == "downloading" for state in _DOWNLOAD_STATE.values()
        )


def _model_scan_dirs(llamacpp: dict) -> list[Path]:
    """Extra folders worth scanning: the llama.cpp install and `scan_dirs`.

    Users who already run llama.cpp keep their GGUFs next to the binary
    (``C:\\llama-cpp\\models``). Scanning that install means their models show
    up without typing a path, once the binary is configured or on PATH.
    """
    dirs: list[Path] = []
    exe = str(llamacpp.get("server_exe") or "")
    if not exe:
        exe = str(engine._resolve_binary_path(engine.LLAMACPP_SERVER_EXE) or "")
    if exe:
        parent = Path(exe).parent
        dirs += [parent / "models", parent]
    configured = llamacpp.get("scan_dirs") or []
    if isinstance(configured, str):
        configured = [part for part in configured.split(";") if part.strip()]
    dirs += [Path(str(folder)) for folder in configured if str(folder).strip()]
    return dirs


@router.get("/models/installed", dependencies=[Depends(deps.require_auth)])
def installed_models() -> InstalledModelsResponse:
    """List GGUF models on disk plus the active model and server state."""
    llamacpp = engine.config.get("model", {}).get("llamacpp", {})
    gguf = str(llamacpp.get("gguf_path") or "")
    active = None
    if gguf:
        mmproj = str(llamacpp.get("mmproj_path") or "")
        active = ActiveLocalModel(
            name=str(llamacpp.get("gguf_name") or Path(gguf).stem),
            path=gguf,
            mmproj=mmproj or None,
            vision=bool(mmproj),
            alias=str(llamacpp.get("gguf_name") or ""),
        )
    discovered = engine.discover_llamacpp_models(_model_scan_dirs(llamacpp))
    return InstalledModelsResponse(
        model_dir=str(engine._llamacpp_model_dir()),
        models=[InstalledModelEntry.model_validate(m) for m in discovered],
        active=active,
        server=LocalModelServer.model_validate(engine.llamacpp_status()),
    )


@router.post("/models/activate", dependencies=[Depends(deps.require_auth)])
def activate_model(req: ModelActivateRequest) -> ModelActivateResponse:
    """Use a GGUF the user already has, restart the owned server, roll back on failure.

    Refuses while an analysis, commit or model download is in flight (409) and
    on an invalid path (400). The previous configuration is restored when the
    new model cannot start, so one bad file cannot brick a working setup.
    """
    if deps.analysis_running() or deps.commit_running() or models_active_downloads():
        raise HTTPException(
            status_code=409,
            detail="An analysis, commit or model download is running. Wait for it to finish.",
        )
    with _ACTIVATE_LOCK:
        return _activate_model_locked(req)


def _activate_model_locked(req: ModelActivateRequest) -> ModelActivateResponse:
    """Apply, restart and (on failure) fully roll back a model activation."""
    previous_model = copy.deepcopy(engine.config.get("model") or {})
    try:
        engine.configure_llamacpp_custom(
            req.gguf_path,
            req.mmproj_path,
            req.alias,
            ctx=req.ctx,
            extra_args=req.extra_args,
            server_exe=req.server_exe,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    engine.reload_config()

    result = engine.restart_llamacpp_server()
    if not result["ok"]:
        engine.config["model"] = previous_model
        engine.save_config()
        engine.reload_config()
        if not result.get("foreign"):
            # Best effort: put the previously working model back online.
            engine.restart_llamacpp_server()

    current = engine.config.get("model", {}).get("llamacpp", {})
    return ModelActivateResponse(
        ok=bool(result["ok"]),
        message=str(result["message"]),
        model=str(current.get("gguf_name") or ""),
        vision=bool(current.get("mmproj_path")),
        restarted=bool(result["restarted"]),
        log_tail=str(result.get("log_tail") or ""),
    )


@router.post("/models/test", dependencies=[Depends(deps.require_auth)])
def test_model() -> ModelTestResponse:
    """Send one tiny JSON prompt to the running model and report the result."""
    return ModelTestResponse.model_validate(engine.probe_llamacpp_model())


@router.post("/models/download", dependencies=[Depends(deps.require_auth)])
def download_model(req: ModelsDownloadRequest) -> dict:
    """Trigger a background GGUF model download via ``engine.download_llamacpp_model``.

    Accepts ``{model: <name>}`` and starts the download in a daemon thread,
    returning immediately with ``accepted``. Poll ``GET /api/models/{name}/download-status``
    for progress.
    """
    model_name = req.model
    if not model_name:
        raise HTTPException(status_code=400, detail="model name required")
    if not hasattr(engine, "download_llamacpp_model"):
        raise HTTPException(status_code=501, detail="engine model download not available")

    _record_state(model_name, state="downloading", downloaded=0, total=None, error=None)

    def _worker() -> None:
        _run_download(model_name)

    thread = threading.Thread(target=_worker, name=f"model-dl-{model_name}", daemon=True)
    thread.start()
    return {"accepted": True, "model": model_name}


@router.get(
    "/models/{name}/download-status", dependencies=[Depends(deps.require_auth)]
)
def download_status(name: str) -> ModelDownloadStatus:
    """Return the download progress/state for ``name``.

    ``state`` is one of ``downloading``, ``done``, ``error`` (or ``idle`` when no
    download has been requested for this name in this process).
    """
    with _STATE_LOCK:
        state = dict(_DOWNLOAD_STATE.get(name, {}))
    if not state:
        return ModelDownloadStatus(state="idle", downloaded=0, total=None, error=None)
    state.setdefault("state", "downloading")
    state.setdefault("downloaded", 0)
    state.setdefault("total", None)
    state.setdefault("error", None)
    return ModelDownloadStatus.model_validate(state)
