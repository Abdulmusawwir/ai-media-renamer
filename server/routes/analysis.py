"""POST /api/analyze and WS /api/analyze/stream — AI analysis pipeline.

The WS endpoint is the primary flow: the client connects, sends
``{files, profile, settings}`` and receives a stream of
``extraction_progress`` / ``asset_analyzed`` / ``complete`` (or ``cancelled``)
events. The client may send ``{action:"cancel"}`` to abort the run.

``POST /api/analyze`` delegates to the same core ``run_analysis`` function in a
background thread and accepts the job immediately (the WS is used for live
progress). Both flows accumulate staged assets into ``deps.ACTIVE_STAGING``.
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect

import engine
from server import auth, deps, desktop
from server.schemas import AnalyzeRequest
from server.ws import make_event, manager

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["analysis"])


def _resolve_input_path(raw: str) -> Path:
    """Best-effort repair of a client-supplied asset path.

    Clients normally send absolute paths from the folder picker, but a payload
    can still arrive with surrounding quotes, stray whitespace, ``~``/env
    placeholders, or a bare filename. Repairing those here keeps a cosmetic
    difference in the request from turning into an unexplained "file not
    found". The literal path is always tried first, so behaviour for a correct
    absolute path is unchanged.
    """
    text = os.path.expandvars(str(raw).strip().strip('"').strip("'").strip())
    candidate = Path(text).expanduser()
    if candidate.is_absolute():
        return candidate
    # Relative input: try the working directory first (historical behaviour),
    # then the user's home, and always hand back an absolute path.
    for base in (Path.cwd(), Path.home()):
        alt = base / candidate
        if alt.exists():
            return alt
    return Path.cwd() / candidate


def _classify(path: Path) -> tuple[str, bool]:
    """Return (encoder_kind, is_text) for a media file path.

    Delegates to :func:`engine.asset_kind` so extension lists and profile
    auto-routing cannot drift apart. Spreadsheets use the document extractor;
    audio and documents (including spreadsheets) take the text AI path.
    """
    kind = engine.asset_kind(path)
    if kind == "spreadsheet":
        return "document", True
    return kind, kind in ("audio", "document")


def _extract(path: Path, kind: str):
    """Extract a preview/base64 (or text) for the asset."""
    hw_accel = engine.detect_hw_accel()
    if kind == "video":
        return engine.process_video_to_base64(path, hw_accel)
    if kind == "audio":
        result = engine.transcribe_audio(path)
        if isinstance(result, dict):
            return result.get("text", "")
        return ""
    if kind == "document":
        return engine.extract_text_from_file(path) or ""
    return engine.process_image_to_base64(path)


def _build_asset(path: Path, ai_data: dict, is_text: bool, kind: str, preview: str) -> dict:
    """Coerce an AI result into the engine staging-asset schema."""
    safe_name = engine.sanitize_name(ai_data.get("new_filename") or path.stem)
    category, _fallback = engine.validate_category(ai_data.get("suggested_category"))
    staged_name = safe_name
    try:
        source_mtime = path.stat().st_mtime
    except OSError:
        source_mtime = None
    return {
        "original_path": str(path),
        "source_mtime": source_mtime,
        "original_name": path.name,
        "staged_name": staged_name,
        "category": category,
        "tags": ai_data.get("tags", []),
        "summary": ai_data.get("overall_visual_summary", ""),
        "topic": ai_data.get("topic", ""),
        "description": ai_data.get("description", ""),
        "base64_data": "" if is_text else (preview or ""),
        "audio_transcription": preview if (is_text and kind == "audio") else "",
        "commit_status": "pending",
    }


def run_analysis(
    files: list[str],
    profile: str | None,
    settings: dict,
    send_cb=None,
    cancel_event: threading.Event | None = None,
) -> list[dict]:
    """Run extraction + AI analysis for ``files`` and return staged assets.

    ``send_cb`` (optional) receives each WebSocket event dict as it happens.
    ``cancel_event`` (optional) aborts the run when set.
    """
    deps.set_analysis_running(True)
    run_errors: list[dict] = []
    try:
        if profile:
            engine.set_active_profile(profile)

        template_string = settings.get("template_string")
        case_style = settings.get("case_style", engine.DEFAULT_CASE_STYLE)
        max_chars = int(settings.get("max_chars", engine.DEFAULT_MAX_FILENAME_CHARS) or 0)

        staging: list[dict] = []
        total = len(files)
        cancelled = False
        run_id = uuid.uuid4().hex
        run_errors: list[dict] = []
        deps.set_run_state(
            {"id": run_id, "status": "running", "processed": 0, "total": total, "errors": []}
        )

        def emit(event: dict) -> None:
            # Every event of this run carries run_id (additive) so a client
            # recovering after a drop can match staging to ITS run.
            event = {**event, "run_id": run_id}
            if send_cb is not None:
                send_cb(event)

        def note_error(name: str, error: str, index: int) -> None:
            run_errors.append({"name": name, "error": error})
            deps.update_run_state(processed=index, errors=list(run_errors))

        emit(make_event("run_started", total=total))

        # Upfront check: if the local AI server is not running, fail fast with a
        # clear error instead of silently erroring on every file.
        if not engine._llamacpp_server_running():
            detail = (
                "The llama.cpp server is not running on "
                f"{engine._llamacpp_host_port()[0]}:{engine._llamacpp_host_port()[1]}. "
                "AI isn't set up yet - open AI setup from the banner at the top of the app."
            )
            deps.update_run_state(status="failed", errors=[{"name": "", "error": detail}])
            emit(make_event("error", detail=detail))
            return staging

        emit(make_event("extraction_progress", processed=0, total=total))

        logger.info(
            "analysis start: %d file(s); first=%r",
            total,
            files[0] if files else None,
        )

        for idx, raw in enumerate(files, 1):
            if cancel_event is not None and cancel_event.is_set():
                cancelled = True
                # State first, event second: a client that probes
                # GET /staging on receipt must already see the terminal state.
                deps.update_run_state(status="cancelled", processed=len(staging))
                emit(make_event("cancelled", kept=len(staging), total=total))
                break

            path = _resolve_input_path(raw)
            if not path.exists():
                logger.warning(
                    "analysis: file not found raw=%r resolved=%r cwd=%r",
                    raw,
                    str(path),
                    str(Path.cwd()),
                )
                emit(make_event(
                    "asset_error",
                    name=raw,
                    path=str(path),
                    error=(
                        f"file not found: {path}"
                        + ("" if str(path) == str(raw) else f" (received {raw!r})")
                    ),
                    index=idx,
                    total=total,
                ))
                note_error(path.name, f"file not found: {path}", idx)
                continue

            kind, is_text = _classify(path)
            emit(make_event("asset_started", name=path.name, path=str(path), index=idx, total=total, kind=kind))
            try:
                preview = _extract(path, kind)
            except Exception as exc:  # extraction can fail (missing ffmpeg etc.)
                emit(make_event("asset_error", name=path.name, path=str(path), error=str(exc), index=idx, total=total))
                note_error(path.name, str(exc), idx)
                continue

            if not preview:
                emit(make_event(
                    "asset_error", name=path.name, path=str(path),
                    error="extraction failed", index=idx, total=total,
                ))
                note_error(path.name, "extraction failed", idx)
                continue

            # Text assets (documents/spreadsheets/audio) are analyzed with their own
            # profile when auto-routing is on; visual assets keep the run's profile.
            asset_profile = engine.resolve_profile_for_path(path, profile)
            try:
                with engine.profile_scope(asset_profile):
                    if is_text:
                        ai = engine.analyze_document_with_ai(preview)
                    else:
                        ai = engine.analyze_asset_with_ai(preview)
                    if not ai.get("ok"):
                        detail = ai.get("detail") or ai.get("error") or "analysis failed"
                        emit(make_event(
                            "asset_error", name=path.name, path=str(path), error=str(detail), index=idx, total=total,
                        ))
                        note_error(path.name, str(detail), idx)
                        continue
                    # Build inside the scope so category validation uses this profile.
                    asset = _build_asset(path, ai.get("data", {}), is_text, kind, preview)
            except Exception as exc:
                emit(make_event("asset_error", name=path.name, path=str(path), error=str(exc), index=idx, total=total))
                note_error(path.name, str(exc), idx)
                continue

            asset["profile"] = asset_profile

            if template_string:
                rendered = engine.apply_naming_template(
                    template_string,
                    {
                        "category": asset["category"],
                        "topic": asset["topic"],
                        "description": asset["description"],
                        "new_filename": asset["staged_name"],
                    },
                )
                rendered = engine.apply_case_style(rendered, case_style)
                rendered = engine.truncate_filename(rendered, max_chars)
                asset["staged_name"] = rendered

            staging.append(asset)
            # Publish per asset so a dropped socket can recover this run's
            # partial staging by run_id probe (disconnect no longer cancels).
            deps.set_active_staging(staging)
            deps.update_run_state(processed=idx)
            emit(make_event("asset_analyzed", asset=asset, index=idx, total=total))

        deps.set_active_staging(staging)
        if staging:
            # Persist the finished/cancelled run's results immediately so a
            # backend crash after analysis does not lose reviewed work
            # before the user's first edit-save.
            deps.write_staging_draft(staging)
        if cancelled:
            deps.update_run_state(status="cancelled", processed=len(staging))
            return staging
        deps.update_run_state(status="complete", processed=total)
        emit(make_event("complete", staged=staging, count=len(staging), failed=len(run_errors)))
        return staging
    except Exception as exc:
        deps.update_run_state(
            status="failed",
            errors=[*run_errors, {"name": "", "error": str(exc)}],
        )
        raise
    finally:
        deps.set_analysis_running(False)


@router.post("/analyze", dependencies=[Depends(deps.require_auth)])
def post_analyze(req: AnalyzeRequest) -> dict:
    """Kick off analysis in a background thread and accept the job.

    The WebSocket ``/api/analyze/stream`` is the primary way to observe
    progress; this endpoint exists for fire-and-forget callers.
    """
    if not req.files:
        return {"accepted": False, "detail": "no files provided"}
    if deps.analysis_running():
        return {"accepted": False, "detail": "analysis already running"}

    cancel_event = deps.reset_cancel_event()
    deps.set_analysis_running(True)

    def _worker() -> None:
        try:
            run_analysis(req.files, req.profile, req.settings, send_cb=None, cancel_event=cancel_event)
        finally:
            # Guard against a crash before ``run_analysis`` reaches its own finally.
            deps.set_analysis_running(False)

    thread = threading.Thread(target=_worker, daemon=True)
    thread.start()
    return {"accepted": True, "files": len(req.files)}


@router.post("/analyze/cancel", dependencies=[Depends(deps.require_auth)])
def cancel_analysis() -> dict:
    """Stop the current run after the in-flight file finishes (HTTP path for
    clients whose WebSocket dropped)."""
    deps.get_cancel_event().set()
    return {"cancelled": True}


@router.websocket("/analyze/stream")
async def ws_analyze(websocket: WebSocket) -> None:
    """Stream analysis progress. Client sends init/cancel control messages."""
    # Tokens travel as a query param (browsers cannot set Authorization headers
    # on WebSocket handshakes). Desktop mode verifies the shell token; otherwise
    # keep the existing optional LAN JWT path.
    token = websocket.query_params.get("token")
    if desktop.desktop_mode():
        if not desktop.ws_token_ok(token):
            await websocket.close(code=1008)
            return
    elif auth.AUTH_ENABLED:
        if not token or auth.verify_token(token) is None:
            await websocket.close(code=1008)
            return
    await manager.connect(websocket)
    cancel_event = deps.get_cancel_event()
    loop = asyncio.get_running_loop()

    def _send(event: dict) -> None:
        asyncio.run_coroutine_threadsafe(
            manager.send_personal_json(event, websocket), loop
        )

    analysis_thread: threading.Thread | None = None

    try:
        while True:
            data = await websocket.receive_json()
            if data.get("action") == "cancel":
                cancel_event.set()
                continue

            files = data.get("files", [])
            profile = data.get("profile")
            settings = data.get("settings", {})
            if not files:
                await manager.send_personal_json(
                    make_event("error", detail="no files provided"), websocket
                )
                continue
            if deps.analysis_running():
                await manager.send_personal_json(
                    make_event("error", detail="analysis already running"), websocket
                )
                continue
            cancel_event = deps.reset_cancel_event()
            deps.set_analysis_running(True)

            # Run the (blocking) engine pipeline on a worker thread so this
            # async loop stays free to receive a possible cancel message.
            def _run_thread(
                files=files, profile=profile, settings=settings, cancel_event=cancel_event
            ) -> None:
                try:
                    run_analysis(files, profile, settings, _send, cancel_event)
                except Exception as exc:
                    # Never leave the client waiting on a dead thread: run_analysis
                    # already marked run_state failed, now tell the socket too.
                    try:
                        _send(make_event("error", detail=f"analysis failed: {exc}"))
                    except Exception:
                        pass
                finally:
                    deps.set_analysis_running(False)

            analysis_thread = threading.Thread(target=_run_thread, daemon=True)
            analysis_thread.start()
    except WebSocketDisconnect:
        # A dropped socket no longer cancels the run: analysis continues on
        # this machine and publishes staging per asset, and the client
        # recovers by matching run_state.run.id (see GET /staging). Explicit
        # Cancel (WS action or POST /api/analyze/cancel) is the only cancel.
        manager.disconnect(websocket)
    except Exception:
        manager.disconnect(websocket)
