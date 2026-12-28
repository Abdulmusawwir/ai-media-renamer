"""PUT/GET /api/config for the local model folders.

The route persists through ``engine.save_config`` and reloads from
``engine.CONFIG_PATH``, so the fixture points both at a temporary config and
restores the module globals that ``reload_config`` refreshes.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import engine
from server.main import app

# Globals reload_config() reassigns; restoring them keeps other tests isolated.
_RELOAD_GLOBALS = (
    "config",
    "ALLOWED_CATEGORIES",
    "VIDEO_EXTENSIONS",
    "IMAGE_EXTENSIONS",
    "AUDIO_EXTENSIONS",
    "DOCUMENT_EXTENSIONS",
    "MODEL_NAME",
    "TEXT_MODEL_NAME",
    "MODEL_TEMPERATURE",
    "MODEL_NUM_CTX",
    "EXTRACTION_WORKERS",
    "DEFAULT_CASE_STYLE",
    "DEFAULT_MAX_FILENAME_CHARS",
    "DEFAULT_SORT_FOLDERS",
    "NAMED_TEMPLATES",
    "DEFAULT_TEMPLATE_STRING",
    "PROMPT_PROFILES",
    "CURRENT_PROVIDER",
    "IMAGE_PREVIEW_MAX_EDGE",
    "VIDEO_GRID_SCALE",
    "CONFIG_LOAD_ERROR",
    "LOG_DIR",
)


@pytest.fixture
def config_client(tmp_path, monkeypatch):
    """A TestClient whose config writes go to a temporary file."""
    saved = {name: getattr(engine, name) for name in _RELOAD_GLOBALS if hasattr(engine, name)}
    base = {
        "allowed_categories": ["abstract_art"],
        "video_extensions": [".mp4"],
        "image_extensions": [".jpg"],
        "audio_extensions": [".mp3"],
        "document_extensions": [".txt"],
        "model": {
            "name": "test-model",
            "temperature": 0.1,
            "num_ctx": 2048,
            "last_provider": "llamacpp",
            "llamacpp": {"model_dir": "", "scan_dirs": []},
        },
        "preview": {"image_max_edge": 384, "video_grid_scale": 300, "extraction_workers": 0},
        "naming": {"case_style": "snake_case", "max_filename_chars": 0, "sort_folders": True},
        "naming_templates": {"default": "{topic}_{description}"},
        "logging": {"directory": str(tmp_path / "logs"), "max_upload_size": 1024},
        "prompt_profiles": {
            "active": "general_balanced",
            "auto_route": True,
            "profiles": {
                "general_balanced": {
                    "label": "General",
                    "prompt": "Describe.",
                    "allowed_categories": [],
                }
            },
        },
    }
    cfg_path = tmp_path / "config.json"
    cfg_path.write_text(json.dumps(base), encoding="utf-8")
    monkeypatch.setattr(engine, "CONFIG_PATH", cfg_path)
    monkeypatch.setattr(engine, "config", copy.deepcopy(base))
    yield TestClient(app), cfg_path
    for name, value in saved.items():
        setattr(engine, name, value)


def _put(client, patch):
    return client.put("/api/config", json={"patch": patch})


def test_scan_dirs_roundtrips_through_put_and_get(config_client, tmp_path):
    client, cfg_path = config_client
    folders = [str(tmp_path / "one"), str(tmp_path / "two")]
    for folder in folders:
        Path(folder).mkdir()

    resp = _put(client, {"model": {"llamacpp": {"scan_dirs": folders}}})

    assert resp.status_code == 200
    assert resp.json()["model"]["llamacpp"]["scan_dirs"] == folders
    assert client.get("/api/config").json()["model"]["llamacpp"]["scan_dirs"] == folders
    on_disk = json.loads(cfg_path.read_text(encoding="utf-8"))
    assert on_disk["model"]["llamacpp"]["scan_dirs"] == folders


def test_scan_dirs_accepts_semicolon_string(config_client, tmp_path):
    client, _ = config_client
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()
    raw = f"{first};{second}"

    resp = _put(client, {"model": {"llamacpp": {"scan_dirs": raw}}})

    assert resp.status_code == 200
    assert client.get("/api/config").json()["model"]["llamacpp"]["scan_dirs"] == raw


def test_missing_scan_dir_is_rejected_and_not_persisted(config_client, tmp_path):
    client, cfg_path = config_client
    missing = str(tmp_path / "does-not-exist")

    resp = _put(client, {"model": {"llamacpp": {"scan_dirs": [missing]}}})

    assert resp.status_code == 400
    assert missing in resp.json()["detail"]
    assert client.get("/api/config").json()["model"]["llamacpp"]["scan_dirs"] == []
    on_disk = json.loads(cfg_path.read_text(encoding="utf-8"))
    assert on_disk["model"]["llamacpp"]["scan_dirs"] == []


def test_missing_model_dir_is_rejected(config_client, tmp_path):
    client, _ = config_client
    missing = str(tmp_path / "no-models-here")

    resp = _put(client, {"model": {"llamacpp": {"model_dir": missing}}})

    assert resp.status_code == 400
    assert missing in resp.json()["detail"]


def test_whisper_model_roundtrips_through_put_and_get(config_client):
    client, cfg_path = config_client

    resp = _put(client, {"model": {"whisper_model": "small"}})

    assert resp.status_code == 200
    assert resp.json()["model"]["whisper_model"] == "small"
    on_disk = json.loads(cfg_path.read_text(encoding="utf-8"))
    assert on_disk["model"]["whisper_model"] == "small"


def test_unknown_whisper_model_is_rejected_and_not_persisted(config_client):
    client, cfg_path = config_client

    resp = _put(client, {"model": {"whisper_model": "C:/models/evil"}})

    assert resp.status_code == 400
    assert "whisper_model" in resp.json()["detail"]
    on_disk = json.loads(cfg_path.read_text(encoding="utf-8"))
    assert "whisper_model" not in on_disk["model"]


def test_install_dirs_pick_up_configured_scan_dir(monkeypatch, tmp_path):
    folder = tmp_path / "ggufs"
    folder.mkdir()
    monkeypatch.setattr(
        engine, "config", {"model": {"llamacpp": {"scan_dirs": [str(folder)]}}}
    )

    dirs = engine._llamacpp_install_dirs()

    assert folder in dirs


def test_install_dirs_pick_up_semicolon_scan_dirs(monkeypatch, tmp_path):
    first, second = tmp_path / "a", tmp_path / "b"
    first.mkdir()
    second.mkdir()
    monkeypatch.setattr(
        engine, "config", {"model": {"llamacpp": {"scan_dirs": f"{first};{second}"}}}
    )

    dirs = engine._llamacpp_install_dirs()

    assert first in dirs and second in dirs
