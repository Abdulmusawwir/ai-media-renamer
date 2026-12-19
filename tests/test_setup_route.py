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
        "local_models",
    }
    assert set(body["installed"]) == {"llamacpp", "ffmpeg", "exiftool"}
    assert set(body["use_cases"][0]) == {"key", "label", "desc", "needs"}


@pytest.mark.parametrize("profile", [[], ["unknown-use-case"]])
def test_setup_start_rejects_empty_or_unknown_profile(profile):
    resp = TestClient(create_app()).post("/api/setup/start", json={"profile": profile})
    assert resp.status_code == 400


def test_setup_start_reports_progress(monkeypatch):
    def fake_flow(profile, win, no_launch=True, no_update_check=True,
                  force_setup=True, onboarded=False, skip_models=False):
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
                  force_setup=True, onboarded=False, skip_models=False):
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


# ---------------------------------------------------------------------------
# Reusing models the user already has
# ---------------------------------------------------------------------------


class _SilentWin:
    """Minimal progress reporter for ``run_setup_flow``."""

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


def _quiet_flow(monkeypatch):
    """Neutralise binaries, server start and the finishing step."""
    monkeypatch.setattr(bootstrap, "_resolve_binary_path", lambda name: "stub")
    monkeypatch.setattr(bootstrap, "_finish_setup", lambda *args, **kwargs: 0)


def test_skip_models_finishes_without_downloading_or_starting(monkeypatch):
    _quiet_flow(monkeypatch)
    monkeypatch.setattr(bootstrap, "_llamacpp_server_running", lambda: False)
    monkeypatch.setattr(bootstrap, "_configured_model_ready", lambda needs_vision: False)
    monkeypatch.setattr(bootstrap, "_existing_local_model", lambda needs_vision: None)
    downloads: list = []
    monkeypatch.setattr(bootstrap, "_install_llamacpp_models",
                        lambda *args, **kwargs: downloads.append(args))
    starts: list = []
    monkeypatch.setattr(bootstrap, "_start_llamacpp_server",
                        lambda win: starts.append(1) or True)

    result = bootstrap.run_setup_flow(
        ["photos"], _SilentWin(), no_update_check=True, force_setup=False,
        onboarded=True, skip_models=True,
    )

    assert result == 0
    assert downloads == []
    # Nothing to load yet: skipping the server is a deferred choice, not a failure.
    assert starts == []


def test_existing_model_replaces_the_download(monkeypatch, tmp_path):
    _quiet_flow(monkeypatch)
    monkeypatch.setattr(bootstrap, "_llamacpp_server_running", lambda: True)
    monkeypatch.setattr(bootstrap, "_configured_model_ready", lambda needs_vision: False)
    profile = {
        "id": "p1", "name": "my-9b", "alias": "my-9b",
        "model_path": str(tmp_path / "my.gguf"), "mmproj_path": None,
        "ctx": 32768, "extra_args": "--cpu-moe",
        "server_exe": r"C:\llama\llama-server.exe",
        "vision": True, "available": True, "source_name": "run.bat",
    }
    monkeypatch.setattr(bootstrap, "_existing_local_model", lambda needs_vision: profile)
    downloads: list = []
    monkeypatch.setattr(bootstrap, "_install_llamacpp_models",
                        lambda *args, **kwargs: downloads.append(args))
    configured: list = []
    monkeypatch.setattr(engine, "configure_llamacpp_custom",
                        lambda *args, **kwargs: configured.append((args, kwargs)))

    result = bootstrap.run_setup_flow(
        ["photos"], _SilentWin(), no_update_check=True, force_setup=False,
        onboarded=True, skip_models=False,
    )

    assert result == 0
    assert downloads == []
    args, kwargs = configured[0]
    assert args[0] == profile["model_path"]
    assert kwargs["ctx"] == 32768
    assert kwargs["extra_args"] == "--cpu-moe"
    assert kwargs["server_exe"] == profile["server_exe"]
    assert kwargs["vision"] is True


def test_existing_model_selection_respects_capability_and_binary(monkeypatch):
    text_only = {"name": "text", "available": True, "vision": False,
                 "server_exe": r"C:\llama\llama-server.exe", "extra_args": ""}
    vision = {"name": "vision", "available": True, "vision": True,
              "server_exe": r"C:\llama\llama-server.exe", "extra_args": ""}
    monkeypatch.setattr(engine, "find_local_models", lambda extra=None: [text_only, vision])

    assert bootstrap._existing_local_model(True)["name"] == "vision"
    assert bootstrap._existing_local_model(False)["name"] == "text"

    # Flags tuned for a binary that is gone could be rejected by the app runtime.
    orphan = {"name": "orphan", "available": True, "vision": True,
              "server_exe": "", "extra_args": "--cpu-moe"}
    monkeypatch.setattr(engine, "find_local_models", lambda extra=None: [orphan])
    assert bootstrap._existing_local_model(True) is None

    # A script with no extra flags is safe with either binary.
    monkeypatch.setattr(engine, "find_local_models",
                        lambda extra=None: [dict(orphan, extra_args="")])
    assert bootstrap._existing_local_model(True)["name"] == "orphan"


def test_existing_model_scan_failure_never_breaks_setup(monkeypatch):
    def boom(extra=None):
        raise OSError("unreadable folder")

    monkeypatch.setattr(engine, "find_local_models", boom)

    assert bootstrap._existing_local_model(True) is None


def test_configured_model_ready_requires_a_present_file(monkeypatch, tmp_path):
    monkeypatch.setattr(engine, "config", {"model": {"llamacpp": {}}})
    assert bootstrap._configured_model_ready(False) is False

    gguf = tmp_path / "m.gguf"
    gguf.write_bytes(b"x")
    monkeypatch.setattr(engine, "config", {
        "model": {"llamacpp": {"gguf_path": str(gguf)}},
    })
    assert bootstrap._configured_model_ready(False) is True
    assert bootstrap._configured_model_ready(True) is False  # text-only saved

    monkeypatch.setattr(engine, "config", {
        "model": {"llamacpp": {"gguf_path": str(gguf), "vision": True}},
    })
    assert bootstrap._configured_model_ready(True) is True


def test_setup_plan_lists_local_models(monkeypatch):
    monkeypatch.setattr(engine, "_resolve_binary_path", lambda name: "stub")
    monkeypatch.setattr(engine, "find_local_models", lambda extra=None: [{
        "id": "configured", "name": "my-9b", "vision": True, "ctx": 32768,
        "source_name": "Saved settings", "model_path": r"D:\gguf\my-9b.gguf",
    }])

    body = TestClient(create_app()).get("/api/setup/plan").json()

    assert body["local_models"] == [{
        "id": "configured", "name": "my-9b", "vision": True, "ctx": 32768,
        "source": "Saved settings", "folder": r"D:\gguf",
    }]


def test_setup_start_forwards_skip_models(monkeypatch):
    seen: dict = {}

    def fake_flow(profile, win, no_launch=True, no_update_check=True,
                  force_setup=True, onboarded=False, skip_models=False):
        seen["skip_models"] = skip_models
        return 0

    monkeypatch.setattr(bootstrap, "run_setup_flow", fake_flow)
    client = TestClient(create_app())

    resp = client.post("/api/setup/start", json={"profile": ["photos"], "skip_models": True})

    assert resp.status_code == 200
    assert _wait_until_idle(client)["success"] is True
    assert seen["skip_models"] is True
