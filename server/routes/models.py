"""GET /api/models, POST /api/models/download, GET /api/models/{name}/download-status.

Model catalog + background model downloads. The download runs in a daemon
thread and reports progress through an in-memory state dict keyed by model name.
"""

from __future__ import annotations

import copy
import threading
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

import engine
from server import deps
from server.schemas import (
    ActiveLocalModel,
    HardwareInfo,
    InstalledModelEntry,
    InstalledModelsResponse,
    LauncherProfile,
    LlamaCppBinary,
    LocalModelServer,
    ModelActivateRequest,
    ModelActivateStatus,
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


_ACTIVATION: dict[str, Any] = {
    "state": "idle",
    "message": "",
    "model": "",
    "vision": False,
    "restarted": False,
    "log_tail": "",
    "started_at": None,
    "finished_at": None,
    "duration_ms": None,
}
_ACTIVATION_LOCK = threading.Lock()


def _set_activation(**fields: Any) -> None:
    with _ACTIVATION_LOCK:
        _ACTIVATION.update(fields)


def activation_running() -> bool:
    """Return True while a model is being loaded."""
    with _ACTIVATION_LOCK:
        return _ACTIVATION.get("state") == "running"


def _activation_snapshot() -> ModelActivateStatus:
    with _ACTIVATION_LOCK:
        return ModelActivateStatus.model_validate(dict(_ACTIVATION))


def _resolve_profile(req: ModelActivateRequest) -> dict[str, Any]:
    """Turn a launcher profile id into the values ``configure_llamacpp_custom`` takes."""
    values = req.model_dump()
    if not req.profile_id:
        return values
    for profile in engine.discover_llamacpp_launchers():
        if profile["id"] != req.profile_id:
            continue
        return {
            "gguf_path": profile["model_path"],
            "mmproj_path": profile["mmproj_path"],
            "alias": profile.get("alias") or profile["name"],
            "ctx": profile["ctx"],
            "extra_args": profile["extra_args"],
            "server_exe": profile["server_exe"] or req.server_exe,
            # An explicit request wins; otherwise keep what the launcher says
            # (a model can be multimodal without a separate mmproj file).
            "vision": req.vision if req.vision is not None else bool(profile.get("vision")),
        }
    raise HTTPException(status_code=400, detail="That launcher profile no longer exists.")


def _finish_activation(state: str, message: str, started: float, *,
                       log_tail: str = "", restarted: bool = False) -> None:
    """Record the terminal state, reading the model name back from config."""
    current = engine.config.get("model", {}).get("llamacpp", {})
    finished = time.time()
    _set_activation(
        state=state,
        message=message,
        model=str(current.get("gguf_name") or ""),
        vision=bool(current.get("mmproj_path")) or current.get("vision") is True,
        restarted=restarted,
        log_tail=log_tail,
        finished_at=finished,
        duration_ms=int((finished - started) * 1000),
    )


def _run_activation(req: ModelActivateRequest) -> None:
    """Background worker: apply the model, restart the server, roll back on failure."""
    started = time.time()
    deps.note_llm_activity()  # a fresh load resets the idle-unload clock
    _set_activation(state="running", message="Loading the model…", log_tail="",
                    started_at=started, finished_at=None, duration_ms=None,
                    model="", vision=False, restarted=False)
    with _ACTIVATE_LOCK:
        previous_model = copy.deepcopy(engine.config.get("model") or {})
        try:
            values = _resolve_profile(req)
        except HTTPException as exc:
            _finish_activation("error", str(exc.detail), started)
            return
        server_exe = str(values.get("server_exe") or "")
        if not server_exe:
            detected = engine.find_llamacpp_server()
            server_exe = str(detected["path"]) if detected["found"] else ""
        try:
            engine.configure_llamacpp_custom(
                values.get("gguf_path") or "",
                values.get("mmproj_path"),
                values.get("alias") or "",
                ctx=values.get("ctx"),
                extra_args=values.get("extra_args"),
                server_exe=server_exe or None,
                vision=values.get("vision"),
            )
        except ValueError as exc:
            engine.config["model"] = previous_model
            engine.save_config()
            engine.reload_config()
            _finish_activation("error", str(exc), started)
            return
        engine.reload_config()

        result = engine.restart_llamacpp_server()
        if not result["ok"]:
            engine.config["model"] = previous_model
            engine.save_config()
            engine.reload_config()
            if not result.get("foreign"):
                # Best effort: put the previously working model back online.
                engine.restart_llamacpp_server()
        _finish_activation(
            "done" if result["ok"] else "error",
            str(result["message"]),
            started,
            log_tail=str(result.get("log_tail") or ""),
            restarted=bool(result["restarted"]),
        )


@router.get("/models/installed", dependencies=[Depends(deps.require_auth)])
def installed_models() -> InstalledModelsResponse:
    """List GGUFs and launcher profiles on disk, plus hardware and server state."""
    llamacpp = engine.config.get("model", {}).get("llamacpp", {})
    gguf = str(llamacpp.get("gguf_path") or "")
    active = None
    if gguf:
        mmproj = str(llamacpp.get("mmproj_path") or "")
        active = ActiveLocalModel(
            name=str(llamacpp.get("gguf_name") or Path(gguf).stem),
            path=gguf,
            mmproj=mmproj or None,
            vision=bool(mmproj) or llamacpp.get("vision") is True,
            alias=str(llamacpp.get("gguf_name") or ""),
        )
    discovered = engine.discover_llamacpp_models(engine._llamacpp_install_dirs())
    profiles = [
        LauncherProfile.model_validate(p)
        for p in engine.discover_llamacpp_launchers()
    ]
    server = LocalModelServer.model_validate(engine.llamacpp_status())
    hardware = HardwareInfo.model_validate(engine.hardware_info())
    if not server.local:
        # A llama-server on another machine tells us nothing about this
        # machine's VRAM, so the fit hints would be actively misleading.
        discovered = [{**m, "fit": None} for m in discovered]
        profiles = [p.model_copy(update={"fit": None}) for p in profiles]
        hardware = HardwareInfo()
    return InstalledModelsResponse(
        model_dir=str(engine._llamacpp_model_dir()),
        models=[InstalledModelEntry.model_validate(m) for m in discovered],
        profiles=profiles,
        active=active,
        server=server,
        llamacpp=LlamaCppBinary.model_validate(engine.find_llamacpp_server()),
        hardware=hardware,
    )


@router.post("/models/activate", dependencies=[Depends(deps.require_auth)])
def activate_model(req: ModelActivateRequest) -> ModelActivateStatus:
    """Start loading a model in the background; poll ``/models/activate-status``.

    Refuses while an analysis, commit or model download is in flight (409). The
    whole ``model`` config is restored when the new model cannot start, so one
    bad file cannot brick a working setup. Loading a large model takes minutes,
    hence the background job rather than a long-lived request.
    """
    if deps.analysis_running() or deps.commit_running() or models_active_downloads():
        raise HTTPException(
            status_code=409,
            detail="An analysis, commit or model download is running. Wait for it to finish.",
        )
    if not req.profile_id and not req.gguf_path.strip():
        raise HTTPException(status_code=400, detail="Choose a model or a launcher profile.")

    with _ACTIVATION_LOCK:
        if _ACTIVATION.get("state") == "running":
            raise HTTPException(status_code=409, detail="A model is already being loaded.")
        _ACTIVATION.update(
            state="running", message="Starting…", log_tail="", model="",
            vision=False, restarted=False, started_at=time.time(),
            finished_at=None, duration_ms=None,
        )
    threading.Thread(
        target=_run_activation, args=(req,), name="model-activate", daemon=True,
    ).start()
    return _activation_snapshot()


@router.get("/models/activate-status", dependencies=[Depends(deps.require_auth)])
def activate_status() -> ModelActivateStatus:
    """Return the current activation job state (``idle``/``running``/``done``/``error``)."""
    return _activation_snapshot()


@router.post("/models/test", dependencies=[Depends(deps.require_auth)])
def test_model() -> ModelTestResponse:
    """Send one tiny JSON prompt to the running model and report the result."""
    deps.note_llm_activity()
    if not engine._llamacpp_server_running():
        # The server may have been unloaded while idle; load it for the test.
        engine.ensure_llamacpp_server(timeout=180)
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
