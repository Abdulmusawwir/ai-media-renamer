"""End-to-end tests for the v2 API: REST smoke + WebSocket analysis flow.

The WebSocket analysis pipeline is exercised against a *mocked* engine so the
test needs no llama.cpp server, FFmpeg, or ExifTool. To run against a real
llama.cpp server instead, point ``LLAMACPP_BASE_URL`` at it and remove the
monkeypatches below.
"""

from __future__ import annotations

import json
import time

from fastapi.testclient import TestClient

import engine
from server import deps
from server.main import app


def _fake_asset(preview):
    """Stand-in for ``engine.analyze_asset_with_ai`` / ``analyze_document_with_ai``."""
    return {
        "ok": True,
        "data": {
            "new_filename": "cat_001",
            "tags": ["cat", "animal"],
            "suggested_category": "pets",
            "overall_visual_summary": "a cat",
            "topic": "animals",
            "description": "a cat photo",
        },
    }


def _make_image(tmp_path, name: str) -> str:
    f = tmp_path / name
    f.write_bytes(b"\xff\xd8\xff\xe0fake-jpeg-bytes")
    return str(f)


def _collect(ws, terminal=("complete", "cancelled"), limit=20):
    events = []
    for _ in range(limit):
        msg = ws.receive_json()
        events.append(msg)
        if msg.get("type") in terminal:
            break
    return events


def test_rest_smoke():
    client = TestClient(app)
    assert client.get("/health").json()["status"] == "ok"
    env = client.get("/api/environment").json()
    assert set(env) == {
        "ffmpeg",
        "exiftool",
        "llamacpp_running",
        "model_available",
        "active_vision",
        "text_model_available",
        "vision_models",
        "text_models",
        "errors",
    }
    cfg = client.get("/api/config").json()
    assert isinstance(cfg, dict) and "logging" in cfg
    models = client.get("/api/models").json()
    assert set(models) == {"providers", "current_provider", "models", "catalog"}
    assert all(set(entry) == {"provider", "name"} for entry in models["catalog"])


def test_ws_analysis_flow(monkeypatch, tmp_path):
    draft_file = tmp_path / "staging-draft.json"
    monkeypatch.setattr(deps, "DRAFT_FILE", draft_file)
    monkeypatch.setattr(engine, "process_image_to_base64", lambda p: "data:image/jpeg;base64,xxxx")
    monkeypatch.setattr(engine, "analyze_asset_with_ai", _fake_asset)
    # run_analysis() fail-fasts when no AI server answers; simulate one.
    monkeypatch.setattr(engine, "_llamacpp_server_running", lambda: True)

    src = _make_image(tmp_path, "cat.jpg")
    client = TestClient(app)
    with client.websocket_connect("/api/analyze/stream") as ws:
        ws.send_json({"files": [src], "profile": None, "settings": {}})
        events = _collect(ws)

    types = [e["type"] for e in events]
    assert "extraction_progress" in types
    assert "asset_analyzed" in types
    assert "complete" in types

    analyzed = next(e for e in events if e["type"] == "asset_analyzed")
    # The asset's category is the engine's normalized form of the AI suggestion.
    assert analyzed["asset"]["category"] == engine.validate_category("pets")[0]
    assert deps.get_active_staging()  # run_analysis persisted staging
    # Run-end draft: a backend restart right after analysis must not lose
    # the results (draft excludes thumbnails by design).
    draft = json.loads(draft_file.read_text(encoding="utf-8"))
    assert len(draft) == 1
    assert "base64_data" not in draft[0]


def test_ws_analysis_stages_a_video_from_multiple_frames(monkeypatch, tmp_path):
    draft_file = tmp_path / "staging-draft.json"
    monkeypatch.setattr(deps, "DRAFT_FILE", draft_file)
    monkeypatch.setattr(
        engine, "process_video_to_base64_frames",
        lambda path, hw_accel, *args, **kwargs: ["frame-a", "frame-b"],
    )
    seen = {}

    def fake_analyze(frames, *args, **kwargs):
        seen["frames"] = frames
        return _fake_asset(frames)

    monkeypatch.setattr(engine, "analyze_asset_with_ai", fake_analyze)
    monkeypatch.setattr(engine, "_llamacpp_server_running", lambda: True)

    src = tmp_path / "clip.mp4"
    src.write_bytes(b"not-a-real-video")
    client = TestClient(app)
    with client.websocket_connect("/api/analyze/stream") as ws:
        ws.send_json({"files": [str(src)], "profile": None, "settings": {}})
        events = _collect(ws)

    assert [e["type"] for e in events][-1] == "complete"
    # Both frames reach the AI in one call...
    assert seen["frames"] == ["frame-a", "frame-b"]
    # ...while staging keeps only the first frame as the UI preview.
    staged = deps.get_active_staging()
    assert len(staged) == 1
    assert staged[0]["original_name"] == "clip.mp4"
    assert staged[0]["base64_data"] == "frame-a"


def test_ws_analysis_can_cancel(monkeypatch, tmp_path):
    def slow_extract(p):
        time.sleep(0.3)  # give the cancel message time to arrive
        return "data:image/jpeg;base64,xxxx"

    monkeypatch.setattr(engine, "process_image_to_base64", slow_extract)
    monkeypatch.setattr(engine, "analyze_asset_with_ai", _fake_asset)
    # run_analysis() fail-fasts when no AI server answers; simulate one.
    monkeypatch.setattr(engine, "_llamacpp_server_running", lambda: True)

    a = _make_image(tmp_path, "a.jpg")
    b = _make_image(tmp_path, "b.jpg")
    client = TestClient(app)
    with client.websocket_connect("/api/analyze/stream") as ws:
        ws.send_json({"files": [a, b], "profile": None, "settings": {}})
        ws.send_json({"action": "cancel"})
        events = _collect(ws)

    types = [e["type"] for e in events]
    assert "cancelled" in types
    # Honest terminal: cancelled is last, never followed by complete.
    assert types[-1] == "cancelled"
    assert "complete" not in types
    cancelled_event = next(e for e in events if e["type"] == "cancelled")
    assert "kept" in cancelled_event and "total" in cancelled_event
    run_state = deps.get_run_state()
    assert run_state["status"] == "cancelled"


def test_ws_run_protocol_events(monkeypatch, tmp_path):
    """run_started/asset_started/run_id/progress-on-error/failed count."""
    monkeypatch.setattr(engine, "process_image_to_base64", lambda p: "data:image/jpeg;base64,xxxx")
    monkeypatch.setattr(engine, "analyze_asset_with_ai", _fake_asset)
    monkeypatch.setattr(engine, "_llamacpp_server_running", lambda: True)

    good = _make_image(tmp_path, "good.jpg")
    missing = str(tmp_path / "missing.jpg")
    client = TestClient(app)
    with client.websocket_connect("/api/analyze/stream") as ws:
        ws.send_json({"files": [missing, good], "profile": None, "settings": {}})
        events = _collect(ws)

    types = [e["type"] for e in events]
    assert types[0] == "run_started"
    assert "asset_started" in types
    assert types[-1] == "complete"
    run_ids = {e.get("run_id") for e in events}
    assert len(run_ids) == 1 and None not in run_ids
    complete = events[-1]
    assert complete["failed"] == 1
    assert complete["count"] == 1
    # Probe state matches this run (the disconnect-recovery contract).
    body = client.get("/api/staging").json()
    assert set(body) == {"assets", "count", "run"}
    assert set(body["run"]) == {"id", "status", "processed", "total", "errors"}
    assert body["run"]["id"] == complete["run_id"]
    assert body["run"]["status"] == "complete"
    assert body["run"]["processed"] == 2
    assert len(body["run"]["errors"]) == 1


def test_ws_second_run_rejected_while_running(monkeypatch, tmp_path):
    monkeypatch.setattr(engine, "_llamacpp_server_running", lambda: True)
    src = _make_image(tmp_path, "cat.jpg")
    client = TestClient(app)
    deps.set_analysis_running(True)
    try:
        with client.websocket_connect("/api/analyze/stream") as ws:
            ws.send_json({"files": [src], "profile": None, "settings": {}})
            event = ws.receive_json()
            assert event["type"] == "error"
            assert "already running" in event["detail"]
    finally:
        deps.set_analysis_running(False)


def test_ws_resume_replays_missed_and_live_events(monkeypatch, tmp_path):
    """A dropped socket resumes by run_id+after_seq instead of re-running."""

    def slow_extract(p):
        time.sleep(0.6)
        return "data:image/jpeg;base64,xxxx"

    monkeypatch.setattr(engine, "process_image_to_base64", slow_extract)
    monkeypatch.setattr(engine, "analyze_asset_with_ai", _fake_asset)
    monkeypatch.setattr(engine, "_llamacpp_server_running", lambda: True)

    a = _make_image(tmp_path, "a.jpg")
    b = _make_image(tmp_path, "b.jpg")
    client = TestClient(app)
    with client.websocket_connect("/api/analyze/stream") as ws:
        ws.send_json({"files": [a, b], "profile": None, "settings": {}})
        first_events = []
        for _ in range(10):
            event = ws.receive_json()
            first_events.append(event)
            if event.get("type") == "asset_started":
                break
    # Socket dropped mid-extraction of the first file; the run continues.
    run_id = first_events[0]["run_id"]
    after_seq = first_events[-1]["seq"]
    with client.websocket_connect("/api/analyze/stream") as ws:
        ws.send_json({"action": "resume", "run_id": run_id, "after_seq": after_seq})
        events = _collect(ws)

    seqs = [e["seq"] for e in events]
    assert seqs == sorted(seqs)
    assert len(seqs) == len(set(seqs))
    assert all(seq > after_seq for seq in seqs)
    assert all(e.get("run_id") == run_id for e in events)
    types = [e["type"] for e in events]
    assert types.count("asset_analyzed") == 2
    assert types[-1] == "complete"
