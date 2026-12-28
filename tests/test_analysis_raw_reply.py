"""The model's raw reply is kept, bounded, for failed or review-worthy assets.

A bad name is hard to understand from the sanitized staged row alone, so the
progress event carries a truncated raw reply: appended to the error text on a
failure (the UI log shows it) and as a top-level field on an analyzed event that
needs review. It is never put on the staged asset, whose draft autosaves.
"""

from __future__ import annotations

import json

import engine
from server import deps
from server.routes import analysis as analysis_route

_OK = {
    "ok": True,
    "data": {
        "new_filename": "pink_heart_glow",
        "tags": ["heart"],
        "suggested_category": "abstract_art",
        "overall_visual_summary": "A pink heart.",
        "topic": "heart",
        "description": "a pink heart",
    },
    "raw_response": '{"new_filename": "pink_heart_glow"}',
}


def _run_one(tmp_path, monkeypatch, response, review_reasons=None):
    src = tmp_path / "clip.jpg"
    src.write_bytes(b"x")
    events: list[dict] = []

    monkeypatch.setattr(engine, "save_config", lambda: None)
    monkeypatch.setattr(engine, "_llamacpp_server_running", lambda: True)
    monkeypatch.setattr(analysis_route, "_extract", lambda path, kind, notices=None: "payload")
    monkeypatch.setattr(engine, "analyze_asset_with_ai", lambda preview, **kw: response)
    monkeypatch.setattr(deps, "DRAFT_FILE", tmp_path / "staging-draft.json")
    monkeypatch.setattr(analysis_route.time, "sleep", lambda seconds: None)
    if review_reasons is not None:
        monkeypatch.setattr(
            analysis_route, "_review_reasons", lambda *args, **kwargs: list(review_reasons)
        )

    deps.set_active_staging([])
    out = analysis_route.run_analysis(
        [str(src)], None, {}, send_cb=events.append
    )
    return out, events


def _event(events, kind):
    return next(event for event in events if event["type"] == kind)


def test_failed_asset_logs_the_truncated_raw_reply(tmp_path, monkeypatch):
    response = {
        "ok": False,
        "error": "bad_json",
        "detail": "AI response was not valid JSON",
        "raw_response": "not json " * 200,
    }
    # bad_json is retryable; the same answer twice keeps the final attempt.
    out, events = _run_one(tmp_path, monkeypatch, response)

    assert out == []
    error = _event(events, "asset_error")["error"]
    assert error.startswith("AI response was not valid JSON | model reply: ")
    assert "..." in error
    assert len(error) < 1000


def test_failed_asset_without_a_raw_reply_adds_nothing(tmp_path, monkeypatch):
    response = {"ok": False, "error": "vision_not_supported", "detail": "no vision"}
    _out, events = _run_one(tmp_path, monkeypatch, response)

    assert _event(events, "asset_error")["error"] == "no vision"


def test_clean_asset_logs_no_raw_reply(tmp_path, monkeypatch):
    out, events = _run_one(tmp_path, monkeypatch, _OK, review_reasons=[])

    assert len(out) == 1
    analyzed = _event(events, "asset_analyzed")
    assert "raw_reply" not in analyzed


def test_review_asset_carries_the_raw_reply_on_the_event_only(tmp_path, monkeypatch):
    out, events = _run_one(
        tmp_path,
        monkeypatch,
        _OK,
        review_reasons=["colour: name says red, frame looks pink"],
    )

    analyzed = _event(events, "asset_analyzed")
    assert analyzed["raw_reply"] == _OK["raw_response"]
    # The staged row (and therefore the autosaved draft) stays free of it.
    assert "raw_reply" not in analyzed["asset"]
    assert out[0]["review_reasons"] == ["colour: name says red, frame looks pink"]
    draft = json.loads((tmp_path / "staging-draft.json").read_text(encoding="utf-8"))
    assert "raw_response" not in json.dumps(draft)
