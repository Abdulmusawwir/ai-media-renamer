"""The WebSocket event contract must match what the backend emits.

``frontend/src/api/wsEvents.ts`` is generated from ``server/events.py``; if
these tests fail, run ``python scripts/export_ws_events.py`` and update the
emitters (or the models).
"""

from pathlib import Path

from server import events

COMMITTED = (
    Path(__file__).resolve().parent.parent / "frontend" / "src" / "api" / "wsEvents.ts"
)


def test_committed_ws_event_types_are_current():
    assert COMMITTED.read_text(encoding="utf-8") == events.render_typescript(), (
        "frontend/src/api/wsEvents.ts is stale - run "
        "`python scripts/export_ws_events.py`"
    )


def test_every_model_type_is_registered():
    for type_name, model in events.EVENT_MODELS.items():
        assert model.model_fields["type"].annotation.__args__[0] == type_name


def test_unknown_event_type_is_reported():
    assert events.validate_event({"type": "not_an_event"}) is not None


def test_known_event_with_missing_field_is_reported():
    assert events.validate_event({"type": "run_started"}) is not None


def test_realistic_events_validate():
    samples = [
        {"type": "run_started", "run_id": "r1", "seq": 1, "total": 2},
        {"type": "extraction_progress", "run_id": "r1", "seq": 2, "processed": 0, "total": 2},
        {
            "type": "asset_started",
            "run_id": "r1",
            "seq": 3,
            "name": "a.jpg",
            "path": "D:\\media\\a.jpg",
            "index": 1,
            "total": 2,
            "kind": "image",
        },
        {
            "type": "asset_analyzed",
            "run_id": "r1",
            "seq": 4,
            "asset": {"original_name": "a.jpg", "base64_data": ""},
            "index": 1,
            "total": 2,
        },
        {
            "type": "asset_error",
            "run_id": "r1",
            "seq": 5,
            "name": "b.jpg",
            "path": "D:\\media\\b.jpg",
            "error": "extraction failed",
            "index": 2,
            "total": 2,
        },
        {"type": "complete", "run_id": "r1", "seq": 6, "staged": [], "count": 0, "failed": 2},
        {"type": "cancelled", "run_id": "r1", "seq": 7, "kept": 0, "total": 2},
        {"type": "error", "detail": "no files provided"},
        {"type": "resync_required", "run_id": "r1", "latest_seq": 7, "run_status": "running"},
    ]
    problems = [(e["type"], events.validate_event(e)) for e in samples]
    assert all(problem is None for _t, problem in problems), problems
