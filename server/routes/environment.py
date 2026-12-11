"""GET /api/environment — report tool and service availability."""

from __future__ import annotations

from fastapi import APIRouter, Depends

import engine
from server import deps
from server.schemas import DiagnosticsLogFile, DiagnosticsResponse, EnvironmentResponse

router = APIRouter(prefix="/api", tags=["environment"])


@router.get("/environment", dependencies=[Depends(deps.require_auth)])
def get_environment() -> EnvironmentResponse:
    """Return the engine environment check (ffmpeg/exiftool/llamacpp/models)."""
    return EnvironmentResponse.model_validate(engine.check_environment())


@router.get("/diagnostics", dependencies=[Depends(deps.require_auth)])
def get_diagnostics() -> DiagnosticsResponse:
    """Support bundle: versions, environment, sanitized config, disk, log tails.

    Log lines go through the engine's path redaction when available and the
    data-dir path is additionally replaced, so the bundle is safe to paste
    into a bug report.
    """
    logs: list[DiagnosticsLogFile] = []
    logs_dir = engine.USER_DATA_DIR / "logs"
    try:
        files = sorted(
            (p for p in logs_dir.glob("*") if p.is_file()),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )[:2]
    except OSError:
        files = []
    redact = getattr(engine, "_redact_paths_in_text", None)
    for path in files:
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[-50:]
        except OSError:
            continue
        cleaned = []
        for line in lines:
            text = redact(line) if callable(redact) else line
            cleaned.append(text.replace(str(engine.USER_DATA_DIR), "%APPDATA%"))
        logs.append(DiagnosticsLogFile(file=path.name, lines=cleaned))
    return DiagnosticsResponse(
        version=engine.VERSION,
        environment=EnvironmentResponse.model_validate(engine.check_environment()),
        config=deps.sanitize_config(engine.config),
        disk_free_bytes=engine.disk_free_bytes(),
        recent_logs=logs,
    )
