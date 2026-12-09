"""Typed WebSocket event contract for the analysis stream.

The backend emits plain dicts today; these pydantic models are the single
source of truth for their shape. ``validate_event`` is called on every
emitted event (warn-only in ``run_analysis``) and ``render_typescript``
generates the frontend union at ``frontend/src/api/wsEvents.ts`` so the two
sides cannot drift silently.

Regenerate after changing a model:
    python scripts/export_ws_events.py
"""

from __future__ import annotations

import json
from types import UnionType
from typing import Any, Literal, Union, get_args, get_origin

from pydantic import BaseModel, ValidationError


class WsEvent(BaseModel):
    """Fields every analysis-stream event may carry."""

    type: str
    run_id: str | None = None
    # Monotonic per-run sequence, stamped by the replay buffer after this
    # validation; absent on socket-level messages that are not buffered.
    seq: int | None = None


class RunStarted(WsEvent):
    type: Literal["run_started"]
    total: int


class ExtractionProgress(WsEvent):
    type: Literal["extraction_progress"]
    processed: int
    total: int


class AssetStarted(WsEvent):
    type: Literal["asset_started"]
    name: str
    path: str
    index: int
    total: int
    kind: str


class AssetAnalyzed(WsEvent):
    type: Literal["asset_analyzed"]
    asset: dict[str, Any]
    index: int
    total: int


class AssetError(WsEvent):
    type: Literal["asset_error"]
    name: str
    path: str
    error: str
    index: int
    total: int


class Complete(WsEvent):
    type: Literal["complete"]
    staged: list[dict[str, Any]]
    count: int
    failed: int


class Cancelled(WsEvent):
    type: Literal["cancelled"]
    kept: int
    total: int


class Error(WsEvent):
    type: Literal["error"]
    detail: str


class ResyncRequired(WsEvent):
    type: Literal["resync_required"]
    run_id: str
    latest_seq: int
    run_status: str


EVENT_MODELS: dict[str, type[WsEvent]] = {
    model.model_fields["type"].annotation.__args__[0]: model
    for model in (
        RunStarted,
        ExtractionProgress,
        AssetStarted,
        AssetAnalyzed,
        AssetError,
        Complete,
        Cancelled,
        Error,
        ResyncRequired,
    )
}


def validate_event(event: dict) -> str | None:
    """Return a problem description when ``event`` does not match its model.

    Never raises: the stream must keep working even if the shape drifts; the
    caller only logs the warning.
    """
    type_name = str(event.get("type") or "")
    model = EVENT_MODELS.get(type_name)
    if model is None:
        return f"unknown event type {type_name!r}"
    try:
        model.model_validate(event)
    except ValidationError as exc:
        return str(exc)
    return None


def _ts_type(annotation: Any) -> str:
    if annotation is str:
        return "string"
    if annotation is int:
        return "number"
    if annotation is bool:
        return "boolean"
    if annotation is Any:
        return "unknown"
    origin = get_origin(annotation)
    if origin is Literal:
        return " | ".join(json.dumps(arg) for arg in get_args(annotation))
    if origin is dict:
        key, value = get_args(annotation)
        return f"Record<{_ts_type(key)}, {_ts_type(value)}>"
    if origin is list:
        (inner,) = get_args(annotation)
        rendered = _ts_type(inner)
        return f"({rendered})[]" if "|" in rendered else f"{rendered}[]"
    if origin in (Union, UnionType):
        args = [arg for arg in get_args(annotation) if arg is not type(None)]
        rendered = " | ".join(_ts_type(arg) for arg in args)
        return f"{rendered} | null"
    return "unknown"


def render_typescript() -> str:
    """Render the committed TS union from these models (deterministic)."""
    lines = [
        "// GENERATED FILE - do not edit by hand.",
        "// Source: server/events.py - regenerate with:",
        "//   python scripts/export_ws_events.py",
        "",
    ]
    names: list[str] = []
    for model in EVENT_MODELS.values():
        lines.append(f"export interface {model.__name__} {{")
        for name, field in model.model_fields.items():
            annotation = field.annotation
            origin = get_origin(annotation)
            args = get_args(annotation) if origin in (Union, UnionType) else ()
            optional = (
                type(None) in args and not field.is_required() and field.default is None
            )
            if optional:
                non_none = [arg for arg in args if arg is not type(None)]
                rendered = " | ".join(_ts_type(arg) for arg in non_none)
                lines.append(f"  {name}?: {rendered};")
            else:
                lines.append(f"  {name}: {_ts_type(annotation)};")
        lines.append("}")
        lines.append("")
        names.append(model.__name__)
    lines.append("export type WsEvent =")
    lines.extend(
        f"  | {name}" if index else f"  {name}" for index, name in enumerate(names)
    )
    lines[-1] += ";"
    lines.append("")
    return "\n".join(lines)
