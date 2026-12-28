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
import time
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect

import engine
from server import auth, deps, desktop, events
from server.schemas import AnalysisResumeSummary, AnalyzeRequest
from server.ws import make_event, manager

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["analysis"])

# AI failures that a second identical attempt cannot fix: the model has no
# vision support or no key is configured. Retrying those would only waste the
# user's time (minutes on a big local model), so they fail on the first try.
_NON_RETRYABLE_AI_ERRORS = frozenset({"vision_not_supported", "api_key_missing"})

# One retry, after a short pause. The usual cause is a local-server hiccup
# (a dropped loopback request, a model still settling), and an identical
# rerun normally succeeds; half a second is enough to let the server recover
# without making a genuinely dead server feel slower than it already does.
_AI_RETRY_PAUSE_SECONDS = 0.5

# The model's raw reply is kept only for failed or review-worthy assets, and
# only in the progress event - never on the staged row, whose draft autosaves
# would grow with every long answer. 800 chars is enough to see the bad JSON or
# unsupported noun while keeping the event stream bounded.
_RAW_REPLY_LIMIT = 800

# A scanned PDF has no text layer, so its extraction is empty or a handful of
# page-number words. Below this word count the rendered pages are worth a
# vision pass when the active model can read images.
_PDF_VISION_MIN_WORDS = 20


def _raw_reply_snippet(ai_result: dict, limit: int = _RAW_REPLY_LIMIT) -> str:
    """One bounded log line of the model's raw reply, or '' when absent."""
    raw = ai_result.get("raw_response") if isinstance(ai_result, dict) else None
    if not raw:
        return ""
    text = " ".join(str(raw).split())
    if len(text) <= limit:
        return text
    return text[: limit - 3].rstrip() + "..."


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


# Whisper reports a language code; the review reason names the language in
# plain words where it can, and falls back to the upper-cased code.
_LANGUAGE_NAMES = {
    "ur": "Urdu", "ar": "Arabic", "hi": "Hindi", "fa": "Persian",
    "tr": "Turkish", "bn": "Bengali", "ps": "Pashto", "sd": "Sindhi",
    "pa": "Punjabi", "es": "Spanish", "fr": "French", "de": "German",
    "ru": "Russian", "zh": "Chinese", "ja": "Japanese", "ko": "Korean",
    "it": "Italian", "pt": "Portuguese",
}

# Sizes whose non-English transcripts are weak enough to deserve a warning
# on the staged row (see _extract). Larger sizes are a Settings choice, not
# a nag.
_SMALL_WHISPER_SIZES = ("tiny", "base")


def _language_name(code: str) -> str:
    return _LANGUAGE_NAMES.get(code, code.upper())


def _extract(path: Path, kind: str, notices: list[str] | None = None):
    """Extract a preview/base64 (or text) for the asset.

    Videos return a short list of frames (capped by the engine at 3, configured
    via ``preview.video_frames``); the first entry is the UI preview. Every
    other kind returns a single string, exactly as before.
    """
    hw_accel = engine.detect_hw_accel()
    if kind == "video":
        return engine.process_video_to_base64_frames(path, hw_accel)
    if kind == "audio":
        result = engine.transcribe_audio(path)
        if isinstance(result, dict):
            language = str(result.get("language") or "").strip().lower()
            if language and not language.startswith("en"):
                # The run log keeps the detail, but a log line is invisible to
                # anyone who does not open the log file - so the same fact is
                # also stamped on the staged row as a review reason (the
                # Review badge in Staging), where the name is checked. Only
                # the small sizes warn: a user already on small/medium has
                # made the trade-off deliberately.
                logger.info(
                    "non-English audio detected (%s) - a larger Whisper model in Settings may name these better",
                    language,
                )
                size = engine.whisper_model_size()
                if notices is not None and size in _SMALL_WHISPER_SIZES:
                    notices.append(
                        f"transcribed from {_language_name(language)} speech with the "
                        f"small '{size}' Whisper model - check this name; a larger "
                        "model in Settings may do better, then re-analyse"
                    )
            return result.get("text", "")
        return ""
    if kind == "document":
        return engine.extract_text_from_file(path) or ""
    return engine.process_image_to_base64(path)


def _review_reasons(ai_data: dict, is_text: bool, kind: str, preview: str) -> list[str]:
    """Cheap deterministic checks on the preview that deserve human review.

    Colour is where the vision model slips most (pink named red, cyan named
    blue), so the frame pixels get the final say. Only images can be called
    flat: for video the preview is a single sampled frame, and re-reading the
    video here would be expensive.
    """
    reasons: list[str] = []
    if is_text or not preview:
        return reasons
    name_text = " ".join(
        [str(ai_data.get("new_filename") or ""), *(str(t) for t in (ai_data.get("tags") or []))]
    )
    detected = engine.dominant_colours(preview)
    conflict = engine.colour_conflict(name_text, detected)
    if conflict:
        reasons.append(conflict)
    if kind == "image" and engine.preview_is_flat(preview):
        reasons.append("frame: little or no visible detail")
    # Exact-duplicate reasons are appended by the duplicate branch of
    # run_analysis, which reuses the first file's result for identical copies.
    return reasons


def _build_asset(
    path: Path,
    ai_data: dict,
    is_text: bool,
    kind: str,
    preview: str,
    notices: list[str] | None = None,
) -> dict:
    """Coerce an AI result into the engine staging-asset schema."""
    safe_name = engine.sanitize_name(ai_data.get("new_filename") or path.stem)
    category, _fallback = engine.validate_category(ai_data.get("suggested_category"))
    # The category is already on the row; drop it from the name before the
    # per-run de-collision decides suffixes. The helper keeps the name when
    # stripping would leave it too thin.
    staged_name = engine.strip_category_words(safe_name, category)
    tags = engine.normalize_tags(ai_data.get("tags", []) or [], category)
    review_reasons = _review_reasons(ai_data, is_text, kind, preview)
    if staged_name != safe_name:
        review_reasons.append("name cleaned: removed category word(s)")
    # Caller-supplied quality warnings (weak transcript, scanned/thin PDF):
    # they belong on the row, not only in the run log.
    for notice in notices or []:
        if notice and notice not in review_reasons:
            review_reasons.append(notice)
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
        "tags": tags,
        "summary": ai_data.get("overall_visual_summary", ""),
        "topic": ai_data.get("topic", ""),
        "description": ai_data.get("description", ""),
        "base64_data": "" if is_text else (preview or ""),
        "audio_transcription": preview if (is_text and kind == "audio") else "",
        "commit_status": "pending",
        "review_reasons": review_reasons,
    }


def _duplicate_leaders(files: list[str]) -> dict[str, Path]:
    """Map each existing input file to the first byte-identical file.

    Only files of the same asset kind are compared: a JPEG and a text file
    that happen to share bytes are different assets, not duplicates. The
    leader (first in input order) is the one analyzed; every other member is
    staged from its result. Paths absent from the map are unique.
    """
    by_kind: dict[str, list[Path]] = {}
    seen: set[str] = set()
    for raw in files:
        path = _resolve_input_path(raw)
        key = str(path)
        if key in seen or not path.exists():
            continue
        seen.add(key)
        by_kind.setdefault(engine.asset_kind(path), []).append(path)

    leaders: dict[str, Path] = {}
    for paths in by_kind.values():
        if len(paths) < 2:
            continue
        for group in engine.exact_duplicate_groups(paths):
            leader = group[0]
            for member in group[1:]:
                leaders[str(member)] = leader
    return leaders


def _duplicate_asset(leader: dict, path: Path, ordinal: int) -> dict:
    """Stage ``path`` from the result of a byte-identical file.

    The content is the same, so the AI result is reused as-is; only the
    identity fields are this file's own. ``staged_name`` gets a deterministic
    ``_dupN`` suffix so committing the copies can never overwrite the file
    whose result they share.
    """
    asset = dict(leader)
    asset["tags"] = list(leader.get("tags") or [])
    reasons = list(leader.get("review_reasons") or [])
    reasons.append(f"duplicate: identical to {leader.get('original_name', '')}")
    asset["review_reasons"] = reasons
    asset["original_path"] = str(path)
    asset["original_name"] = path.name
    try:
        asset["source_mtime"] = path.stat().st_mtime
    except OSError:
        asset["source_mtime"] = None
    asset["staged_name"] = f"{leader['staged_name']}_dup{ordinal}"
    asset["commit_status"] = "pending"
    return asset


def _register_staged_name(name: str, original_name: str, used: dict[str, str]) -> None:
    """Remember a staged name without changing it (duplicate rows keep _dupN)."""
    used.setdefault(name.casefold(), original_name)


def _dedupe_staged_name(
    name: str, original_name: str, used: dict[str, str]
) -> tuple[str, str | None]:
    """Make ``name`` unique within one run, suffixing _2, _3 ... in input order.

    ``used`` maps a casefolded staged name to the original name that first
    claimed it (Windows paths are case-insensitive). Returns the possibly
    suffixed name and, on a collision, a review reason naming the first owner.
    """
    key = name.casefold()
    if key not in used:
        used[key] = original_name
        return name, None
    owner = used[key]
    ordinal = 2
    while f"{name}_{ordinal}".casefold() in used:
        ordinal += 1
    unique = f"{name}_{ordinal}"
    used[unique.casefold()] = original_name
    return unique, f"name collision: also used by {owner}"


def _strip_base64_data(value):
    """Copy an event without thumbnail payloads (asset / complete staged)."""
    if isinstance(value, dict):
        return {
            key: ("" if key == "base64_data" else _strip_base64_data(item))
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_strip_base64_data(item) for item in value]
    return value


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
    run_id = uuid.uuid4().hex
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
        # Staged names already claimed in this run (casefolded -> first original
        # name), so two distinct assets with the same AI name never collide.
        used_names: dict[str, str] = {}
        deps.set_run_state(
            {"id": run_id, "status": "running", "processed": 0, "total": total, "errors": []}
        )
        deps.reset_run_events()
        # Crash journal: the resolved input list with its size/mtime, so a
        # backend that dies mid-batch can offer the unprocessed tail back.
        deps.start_run_journal(run_id, [str(_resolve_input_path(raw)) for raw in files])

        def emit(event: dict) -> None:
            # Every event of this run carries run_id + a monotonic seq
            # (additive) so a client recovering after a drop can replay
            # missed events by run_id/after_seq. Buffered (and live-sent)
            # copies strip base64 thumbnails - cards do not need them and
            # the buffer stays small; staging persists server-side. The
            # route lock keeps append order == send order when a resume
            # attaches mid-run; with no explicit callback (POST runs) a
            # resumed subscriber's sender receives live events too.
            event = _strip_base64_data({**event, "run_id": run_id})
            # Warn (never fail) when an event drifts from the typed contract
            # in server/events.py; the generated frontend union mirrors it.
            problem = events.validate_event(event)
            if problem:
                logger.warning(
                    "analysis event %r drifted from its schema: %s",
                    event.get("type"),
                    problem,
                )
            # One journal write per finished asset (never per token): a crash
            # now costs at most the in-flight file, not the whole batch.
            if event.get("type") in ("asset_analyzed", "asset_error"):
                index = event.get("index")
                if isinstance(index, int):
                    deps.update_run_journal(processed=index)
            with deps.run_event_route_lock():
                stored = deps.append_run_event(event)
                # Prefer the CURRENT subscriber's sender (a resumed socket
                # may live on a different event loop than the starter's);
                # fall back to this run's own callback. A dead sender must
                # never kill the run - the event stays buffered for resume.
                callback = deps.get_run_subscriber_send() or send_cb
                if callback is not None:
                    try:
                        callback(stored)
                    except Exception:
                        pass

        def note_error(name: str, error: str, index: int) -> None:
            run_errors.append({"name": name, "error": error})
            deps.update_run_state(processed=index, errors=list(run_errors))

        emit(make_event("run_started", total=total))
        logger.info(
            "analysis start [run %s]: %d file(s); prompt %s; first=%r",
            run_id,
            total,
            engine.prompt_fingerprint(),
            files[0] if files else None,
        )

        # Upfront check: if the local AI server is not running, try to load it
        # first - it may have been stopped while idle to free memory - then fail
        # fast with a clear error instead of silently erroring on every file.
        deps.note_llm_activity()
        if not engine._llamacpp_server_running():
            engine.ensure_llamacpp_server(timeout=180)
        if not engine._llamacpp_server_running():
            detail = (
                "The llama.cpp server is not running on "
                f"{engine._llamacpp_host_port()[0]}:{engine._llamacpp_host_port()[1]}. "
                "AI isn't set up yet - open AI setup from the banner at the top of the app."
            )
            deps.update_run_state(status="failed", errors=[{"name": "", "error": detail}])
            deps.clear_run_journal()
            emit(make_event("error", detail=detail))
            logger.info("analysis finish [run %s]: failed; AI server unavailable", run_id)
            return staging

        emit(make_event("extraction_progress", processed=0, total=total))

        # Exact duplicates are analyzed once: group the existing inputs by
        # asset kind and byte content before extraction, so identical copies
        # cost one AI call instead of one each (a real editing pack had dozens
        # of byte-identical overlays under different names). Unreadable files
        # never enter a group.
        duplicate_leaders = _duplicate_leaders(files)
        leader_results: dict[str, dict | None] = {}
        duplicate_ordinals: dict[str, int] = {}

        for idx, raw in enumerate(files, 1):
            if cancel_event is not None and cancel_event.is_set():
                cancelled = True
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

            # A byte-identical copy of an already-analyzed file: skip
            # extraction and the AI entirely and stage it from that result.
            # If the leader failed (no result), fall through and analyze this
            # file normally instead of copying the failure.
            leader = duplicate_leaders.get(str(path))
            if leader is not None:
                leader_asset = leader_results.get(str(leader))
                if leader_asset is not None:
                    ordinal = duplicate_ordinals.get(str(leader), 1) + 1
                    duplicate_ordinals[str(leader)] = ordinal
                    asset = _duplicate_asset(leader_asset, path, ordinal)
                    # The _dupN name is registered, not rewritten: the
                    # duplicate-row convention stays exactly as it was.
                    _register_staged_name(
                        asset["staged_name"], asset["original_name"], used_names
                    )
                    staging.append(asset)
                    deps.set_active_staging(staging)
                    deps.update_run_state(processed=idx)
                    emit(make_event("asset_analyzed", asset=asset, index=idx, total=total))
                    continue
            # Recorded pessimistically: every early exit below leaves it
            # None, so duplicates are analyzed instead of copying a failure.
            leader_results[str(path)] = None

            # Quality warnings collected during extraction (currently the
            # non-English/small-Whisper transcript note) travel to the staged
            # row as review reasons via _build_asset below.
            extra_reasons: list[str] = []
            try:
                extracted = _extract(path, kind, extra_reasons)
            except Exception as exc:  # extraction can fail (missing ffmpeg etc.)
                emit(make_event("asset_error", name=path.name, path=str(path), error=str(exc), index=idx, total=total))
                note_error(path.name, str(exc), idx)
                continue

            # A video carries a short list of frames; only the first is kept as
            # the asset preview (UI thumbnail, staging, draft). The extra
            # frames live in this loop iteration - at most 3 per asset - and are
            # released when ``frames`` is rebound for the next file, so a
            # 100-file batch never accumulates them.
            if isinstance(extracted, list):
                frames: str | list[str] = extracted
                preview = frames[0] if frames else ""
            else:
                frames = extracted
                preview = extracted

            # A scanned PDF carries no usable text layer, so the model would
            # name it from an almost empty string. When the active model reads
            # images, render the first pages and analyze them through the image
            # path. The asset stays a document for staging and category.
            vision_pages: list[str] = []
            is_pdf = is_text and path.suffix.lower() == ".pdf"
            pdf_words = len(str(preview).split()) if is_pdf else 0
            if (
                is_pdf
                and pdf_words < _PDF_VISION_MIN_WORDS
                and engine.active_model_reads_images()
            ):
                vision_pages = engine.render_pdf_pages_to_base64(path)
                if vision_pages:
                    logger.info(
                        "analysis: pdf had little text - analysed %d rendered pages "
                        "with the vision model (%s)",
                        len(vision_pages),
                        path.name,
                    )
            # Both PDF outcomes deserve a visible note on the row, not only a
            # log line: named-from-page-images may miss later content, and a
            # thin text layer means the name rests on almost nothing. An
            # empty preview never reaches here (asset_error above).
            if vision_pages:
                extra_reasons.append(
                    f"scanned PDF - named from its first {len(vision_pages)} "
                    "rendered page(s); check the name"
                )
            elif is_pdf and 0 < pdf_words < _PDF_VISION_MIN_WORDS:
                extra_reasons.append(
                    "very little readable text in this PDF - the name may be unreliable"
                )

            if not preview and not vision_pages:
                error = engine.describe_extraction_failure(path, kind)
                emit(make_event(
                    "asset_error", name=path.name, path=str(path),
                    error=error, index=idx, total=total,
                ))
                note_error(path.name, error, idx)
                continue

            # Text assets (documents/spreadsheets/audio) are analyzed with their own
            # profile when auto-routing is on; visual assets keep the run's profile.
            asset_profile = engine.resolve_profile_for_path(path, profile)
            raw_reply = ""
            try:
                with engine.profile_scope(asset_profile):
                    # A scanned PDF was re-extracted as page images: it keeps
                    # its document kind but is analyzed through the image path.
                    use_vision_pages = bool(vision_pages)
                    analyze = (
                        engine.analyze_asset_with_ai
                        if use_vision_pages or not is_text
                        else engine.analyze_document_with_ai
                    )
                    # Text assets carry one string; visual assets may carry
                    # several frames (one image for non-video kinds).
                    analyze_input: str | list[str] = (
                        vision_pages
                        if use_vision_pages
                        else preview if is_text else frames
                    )

                    def _attempt() -> dict:
                        # A provider that raises (reset connection, timeout) is
                        # a failed attempt like any other, so the retry covers it.
                        try:
                            return analyze(analyze_input)
                        except Exception as exc:  # noqa: BLE001 - reported below
                            logger.warning(
                                "analysis: %r raised %s: %s", path.name, type(exc).__name__, exc
                            )
                            return {"ok": False, "error": "exception", "detail": str(exc)}

                    ai = _attempt()
                    if (
                        not ai.get("ok")
                        and ai.get("error") not in _NON_RETRYABLE_AI_ERRORS
                        and not (cancel_event is not None and cancel_event.is_set())
                    ):
                        # Retry only the AI step - extraction is deterministic
                        # and expensive, so it is never repeated. The retry is
                        # traced in the run log (no new WS event type, so the
                        # event schema stays unchanged); the user sees the
                        # existing asset_error only if both attempts fail.
                        logger.info(
                            "analysis: retrying %r after AI error %r",
                            path.name,
                            ai.get("error") or ai.get("detail") or "unknown",
                        )
                        time.sleep(_AI_RETRY_PAUSE_SECONDS)
                        ai = _attempt()
                    if not ai.get("ok"):
                        detail = ai.get("detail") or ai.get("error") or "analysis failed"
                        snippet = _raw_reply_snippet(ai)
                        if snippet:
                            detail = f"{detail} | model reply: {snippet}"
                        emit(make_event(
                            "asset_error", name=path.name, path=str(path), error=str(detail), index=idx, total=total,
                        ))
                        note_error(path.name, str(detail), idx)
                        continue
                    # Build inside the scope so category validation uses this profile.
                    asset = _build_asset(
                        path, ai.get("data", {}), is_text, kind, preview, extra_reasons
                    )
                    raw_reply = _raw_reply_snippet(ai) if asset.get("review_reasons") else ""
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

            # Distinct assets can still get the same AI name; suffix the later
            # ones (_2, _3 ...) in input order and flag them for review.
            unique_name, collision = _dedupe_staged_name(
                asset["staged_name"], asset["original_name"], used_names
            )
            asset["staged_name"] = unique_name
            if collision:
                reasons = list(asset.get("review_reasons") or [])
                reasons.append(collision)
                asset["review_reasons"] = reasons

            staging.append(asset)
            leader_results[str(path)] = asset
            # Publish per asset so a dropped socket can recover this run's
            # partial staging by run_id probe (disconnect no longer cancels).
            deps.set_active_staging(staging)
            deps.update_run_state(processed=idx)
            analyzed_event = make_event("asset_analyzed", asset=asset, index=idx, total=total)
            if raw_reply:
                # Top-level, not on the asset: the UI log can show it while the
                # staged row (and its autosaved draft) stays lean.
                analyzed_event["raw_reply"] = raw_reply
            emit(analyzed_event)

        deps.set_active_staging(staging)
        if staging:
            # Persist the finished/cancelled run's results immediately so a
            # backend crash after analysis does not lose reviewed work
            # before the user's first edit-save.
            deps.write_staging_draft(staging)
        if cancelled:
            # Terminal state + draft persistence happen BEFORE the cancelled
            # event (state first, event second, as on the complete path):
            # a client probing GET /staging on receipt sees the terminal
            # state, and the still-running flag clears right after this
            # emit instead of after a draft fsync.
            deps.update_run_state(status="cancelled", processed=len(staging))
            deps.clear_run_journal()
            emit(make_event("cancelled", kept=len(staging), total=total))
            logger.info(
                "analysis finish [run %s]: cancelled; kept=%d failed=%d total=%d",
                run_id, len(staging), len(run_errors), total,
            )
            return staging
        deps.update_run_state(status="complete", processed=total)
        deps.clear_run_journal()
        emit(make_event("complete", staged=staging, count=len(staging), failed=len(run_errors)))
        logger.info(
            "analysis finish [run %s]: complete; kept=%d failed=%d total=%d",
            run_id, len(staging), len(run_errors), total,
        )
        return staging
    except Exception as exc:
        deps.update_run_state(
            status="failed",
            errors=[*run_errors, {"name": "", "error": str(exc)}],
        )
        logger.exception("analysis finish [run %s]: failed", run_id)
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


def _resume_summary(journal: dict) -> dict:
    """Turn a journal into the resume summary, re-checking files on disk."""
    files = journal.get("files") or []
    processed = max(0, min(int(journal.get("processed") or 0), len(files)))
    changed: list[str] = []
    for entry in files:
        path = str(entry.get("path") or "")
        try:
            stat = os.stat(path)
            size: int | None = stat.st_size
            mtime: float | None = stat.st_mtime
        except OSError:
            size = mtime = None
        recorded_size = entry.get("size")
        recorded_mtime = entry.get("mtime")
        if recorded_size != size:
            changed.append(path)
        elif (
            recorded_mtime is not None
            and mtime is not None
            and abs(float(recorded_mtime) - mtime) > 1e-6
        ):
            changed.append(path)
    return {
        "run_id": journal["run_id"],
        "started_at": journal.get("started_at") or "",
        "total": len(files),
        "processed": processed,
        "remaining": [str(entry["path"]) for entry in files[processed:]],
        "changed": changed,
    }


@router.get(
    "/analysis/resume",
    dependencies=[Depends(deps.require_auth)],
    response_model=AnalysisResumeSummary | None,
)
def get_analysis_resume() -> AnalysisResumeSummary | None:
    """The interrupted run's remaining queue, or null when there is none.

    The whole remaining list is returned inline: the client has to seed its
    queue with exactly those paths to resume, so paging would only make it
    reassemble the same list. Paths are the bulk of a 100k-file answer (~10 MB
    of JSON); that is still cheaper than re-deriving the list client-side, and
    it is a one-off local read, not a polled endpoint.
    """
    # A live run owns the journal; the banner is only for a run that stopped.
    if deps.analysis_running():
        return None
    journal = deps.read_run_journal()
    if journal is None or journal.get("status") != "running":
        return None
    return AnalysisResumeSummary(**_resume_summary(journal))


@router.post("/analysis/resume/discard", dependencies=[Depends(deps.require_auth)])
def discard_analysis_resume() -> dict:
    """Drop the interrupted run's journal (the staging draft is untouched)."""
    if deps.analysis_running():
        raise HTTPException(status_code=409, detail="analysis is running")
    deps.clear_run_journal()
    return {"discarded": True}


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
        # Always route to the CURRENT run subscriber: after a drop + resume
        # that is the new socket, not the one the worker thread started with.
        target = deps.get_run_subscriber() or websocket
        asyncio.run_coroutine_threadsafe(
            manager.send_personal_json(event, target), loop
        )

    def _schedule(event: dict, target) -> asyncio.Future:
        return asyncio.run_coroutine_threadsafe(
            manager.send_personal_json(event, target), loop
        )

    analysis_thread: threading.Thread | None = None

    try:
        while True:
            data = await websocket.receive_json()
            if data.get("action") == "cancel":
                cancel_event.set()
                continue

            if data.get("action") == "resume":
                # Reattach to the existing run instead of starting a second
                # one: replay buffered events after the client's last seq,
                # then route live events to this socket. Scheduling the
                # replay under the route lock prevents a live event from
                # interleaving ahead of the replayed ones.
                run_id = str(data.get("run_id") or "")
                try:
                    after_seq = max(0, int(data.get("after_seq") or 0))
                except (TypeError, ValueError):
                    after_seq = 0
                replay_futures: list[asyncio.Future] = []
                with deps.run_event_route_lock():
                    state = deps.get_run_state() or {}
                    if not run_id or state.get("id") != run_id:
                        replay_futures.append(
                            _schedule(
                                {
                                    "type": "resync_required",
                                    "run_id": run_id,
                                    "latest_seq": 0,
                                    "run_status": "missing",
                                },
                                websocket,
                            )
                        )
                    else:
                        events, _earliest, latest, gap = deps.get_run_replay(
                            run_id, after_seq
                        )
                        deps.set_run_subscriber(websocket, _send)
                        if gap:
                            replay_futures.append(
                                _schedule(
                                    {
                                        "type": "resync_required",
                                        "run_id": run_id,
                                        "latest_seq": latest,
                                        "run_status": state.get("status", "running"),
                                    },
                                    websocket,
                                )
                            )
                        replay_futures.extend(_schedule(event, websocket) for event in events)
                for future in replay_futures:
                    await asyncio.wrap_future(future)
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
            deps.set_run_subscriber(websocket, _send)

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
                    # Buffer the error as well so a resumed client replays it.
                    try:
                        state = deps.get_run_state() or {}
                        event = deps.append_run_event(
                            {
                                **make_event("error", detail=f"analysis failed: {exc}"),
                                "run_id": state.get("id"),
                            }
                        )
                        (deps.get_run_subscriber_send() or _send)(event)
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
        deps.clear_run_subscriber(websocket)
        manager.disconnect(websocket)
    except Exception:
        deps.clear_run_subscriber(websocket)
        manager.disconnect(websocket)
