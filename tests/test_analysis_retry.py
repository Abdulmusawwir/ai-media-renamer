"""The per-asset AI step is retried once before an asset is reported failed.

A local-server hiccup is the usual cause of a one-off failure, and an identical
rerun normally succeeds, so ``run_analysis`` repeats only the AI call - never
extraction - and only for failures a retry can actually fix.
"""

from __future__ import annotations

import engine
from server import deps
from server.routes import analysis as analysis_route

_OK = {
    "ok": True,
    "data": {
        "new_filename": "clip_001",
        "tags": ["clip"],
        "suggested_category": "uncategorized",
        "overall_visual_summary": "a clip",
        "topic": "misc",
        "description": "a clip",
    },
}


def _fail(error="openai_api_error", detail="boom"):
    return {"ok": False, "error": error, "detail": detail}


def _run_one(tmp_path, monkeypatch, responses):
    """Run one asset through ``run_analysis`` with a scripted AI provider.

    ``responses`` is consumed one entry per AI attempt; the last entry repeats.
    Returns (staged assets, previews passed to the AI, emitted events, pauses).
    """
    src = tmp_path / "clip.jpg"
    src.write_bytes(b"x")
    calls: list[str] = []
    events: list[dict] = []
    pauses: list[float] = []

    def fake_analyze(preview, **kwargs):
        calls.append(preview)
        return responses[min(len(calls) - 1, len(responses) - 1)]

    monkeypatch.setattr(engine, "save_config", lambda: None)
    monkeypatch.setattr(engine, "_llamacpp_server_running", lambda: True)
    monkeypatch.setattr(analysis_route, "_extract", lambda path, kind: "payload")
    monkeypatch.setattr(engine, "analyze_asset_with_ai", fake_analyze)
    monkeypatch.setattr(deps, "DRAFT_FILE", tmp_path / "staging-draft.json")
    monkeypatch.setattr(analysis_route.time, "sleep", lambda seconds: pauses.append(seconds))

    deps.set_active_staging([])
    out = analysis_route.run_analysis(
        [str(src)], None, {}, send_cb=events.append
    )
    return out, calls, events, pauses


def test_transient_failure_is_retried_once_and_staged(tmp_path, monkeypatch):
    out, calls, events, pauses = _run_one(
        tmp_path, monkeypatch, [_fail(), _OK]
    )

    assert len(out) == 1
    assert len(calls) == 2  # exactly one retry
    assert pauses == [0.5]
    types = [e["type"] for e in events]
    assert "asset_error" not in types
    assert "asset_analyzed" in types


def test_permanent_failure_is_not_retried(tmp_path, monkeypatch):
    for error in ("vision_not_supported", "api_key_missing"):
        out, calls, events, pauses = _run_one(
            tmp_path, monkeypatch, [_fail(error, "cannot help")]
        )

        assert out == []
        assert len(calls) == 1  # no retry
        assert pauses == []
        errors = [e for e in events if e["type"] == "asset_error"]
        assert len(errors) == 1
        assert errors[0]["error"] == "cannot help"


def test_repeated_failure_reports_the_second_attempt_once(tmp_path, monkeypatch):
    out, calls, events, pauses = _run_one(
        tmp_path,
        monkeypatch,
        [_fail(detail="first attempt"), _fail(detail="second attempt")],
    )

    assert out == []
    assert len(calls) == 2  # exactly two attempts
    assert pauses == [0.5]
    errors = [e for e in events if e["type"] == "asset_error"]
    assert len(errors) == 1
    assert errors[0]["error"] == "second attempt"
