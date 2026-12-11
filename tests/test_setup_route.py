"""In-app setup API: plan, validation, progress and cooperative cancellation."""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

import bootstrap
import engine
from server.main import create_app
from server.routes import setup as setup_route


@pytest.fixture(autouse=True)
def _reset_setup_state():
    with setup_route._lock:
        setup_route._state.update(
            running=False,
            success=None,
            error=None,
            profile=[],
            label="",
            info="",
            progress=0,
            events=[],
        )
    setup_route._cancel.clear()
    setup_route._last_event_at = 0.0
    yield
    with setup_route._lock:
        setup_route._state["running"] = False
    setup_route._cancel.clear()
    setup_route._last_event_at = 0.0


def _wait_until_idle(client: TestClient) -> dict:
    for _ in range(200):
        body = client.get("/api/setup/status").json()
        if not body["running"]:
            return body
        time.sleep(0.01)
    raise AssertionError("setup did not finish")


def test_setup_plan_lists_use_cases(monkeypatch):
    monkeypatch.setattr(engine, "_resolve_binary_path", lambda name: "stub")
    monkeypatch.setattr(
        engine,
        "recommended_llamacpp_models",
        lambda profile: {"vision": "qwen2.5vl:7b", "text": "qwen2.5:3b"},
    )

    resp = TestClient(create_app()).get("/api/setup/plan")

    assert resp.status_code == 200
    body = resp.json()
    assert [item["key"] for item in body["use_cases"]] == list(engine.SETUP_USE_CASES)
    photos = next(item for item in body["use_cases"] if item["key"] == "photos")
    assert "vision_model" in photos["needs"]
    documents = next(item for item in body["use_cases"] if item["key"] == "documents")
    assert documents["needs"] == ["text_model"]
    assert body["recommendations"]["vision"] == "qwen2.5vl:7b"
    assert body["installed"]["llamacpp"]


def test_setup_plan_keeps_disk_free_bytes(monkeypatch):
    monkeypatch.setattr(engine, "_resolve_binary_path", lambda name: "stub")
    monkeypatch.setattr(engine, "disk_free_bytes", lambda path=None: 987654321)
    monkeypatch.setattr(
        engine,
        "recommended_llamacpp_models",
        lambda profile: {"vision": "qwen2.5vl:7b", "text": "qwen2.5:3b"},
    )

    body = TestClient(create_app()).get("/api/setup/plan").json()

    assert body["disk_free_bytes"] == 987654321
    assert set(body) == {
        "use_cases",
        "needs",
        "recommendations",
        "installed",
        "disk_free_bytes",
    }
    assert set(body["installed"]) == {"llamacpp", "ffmpeg", "exiftool"}
    assert set(body["use_cases"][0]) == {"key", "label", "desc", "needs"}


@pytest.mark.parametrize("profile", [[], ["unknown-use-case"]])
def test_setup_start_rejects_empty_or_unknown_profile(profile):
    resp = TestClient(create_app()).post("/api/setup/start", json={"profile": profile})
    assert resp.status_code == 400


def test_setup_start_reports_progress(monkeypatch):
    def fake_flow(profile, win, no_launch=True, no_update_check=True,
                  force_setup=True, onboarded=False):
        assert profile == ["photos"]
        win.set_step(1, "Downloading model")
        win.set_progress(42)
        win.set_info("42 MB / 100 MB")
        win.update()
        return 0

    monkeypatch.setattr(bootstrap, "run_setup_flow", fake_flow)
    client = TestClient(create_app())

    assert client.post("/api/setup/start", json={"profile": ["photos"]}).status_code == 200
    body = _wait_until_idle(client)

    assert body["success"] is True
    assert body["error"] is None
    assert body["label"] == "Downloading model"
    assert body["progress"] == 42


def test_setup_cancel_is_reported(monkeypatch):
    def fake_flow(profile, win, no_launch=True, no_update_check=True,
                  force_setup=True, onboarded=False):
        setup_route._cancel.set()
        win.update()
        raise AssertionError("cancellation should stop the flow")

    monkeypatch.setattr(bootstrap, "run_setup_flow", fake_flow)
    client = TestClient(create_app())

    assert client.post("/api/setup/start", json={"profile": ["photos"]}).status_code == 200
    body = _wait_until_idle(client)

    assert body["success"] is None
    assert body["error"] == "cancelled"


def test_progress_events_are_throttled():
    progress = setup_route._Progress()
    for _ in range(20):
        progress.set_info("same progress")
        progress.set_progress(10)
    progress.set_step(1, "Downloading model")

    body = setup_route.setup_status()
    labels = [event.get("label") for event in body["events"] if event.get("label")]
    assert labels == ["Downloading model"]
    assert len(body["events"]) <= 3


def test_download_mirror_does_not_swallow_cancellation(monkeypatch, tmp_path):
    calls = []

    def cancelled_download(*args, **kwargs):
        calls.append(1)
        raise bootstrap.SetupCancelledError()

    class _Win:
        def set_progress(self, value):
            pass

        def set_info(self, value):
            pass

        def update(self):
            pass

    monkeypatch.setattr(bootstrap, "download_file", cancelled_download)

    with pytest.raises(bootstrap.SetupCancelledError):
        bootstrap._download_hf_with_mirror(
            "https://huggingface.co/example/model.gguf",
            tmp_path / "model.gguf",
            _Win(),
            "Model",
        )
    assert len(calls) == 1


def test_run_setup_flow_returns_finish_result(monkeypatch):
    class _Win:
        def set_step(self, *args):
            pass

        def set_progress(self, *args):
            pass

        def set_info(self, *args):
            pass

        def update(self):
            pass

        def close(self):
            pass

    monkeypatch.setattr(bootstrap, "_resolve_binary_path", lambda name: "stub")
    monkeypatch.setattr(bootstrap, "_llamacpp_server_running", lambda: True)
    monkeypatch.setattr(bootstrap, "_finish_setup", lambda win, no_launch: 7)

    result = bootstrap.run_setup_flow(
        [],
        _Win(),
        no_launch=True,
        no_update_check=True,
        force_setup=False,
        onboarded=True,
    )

    assert result == 7
