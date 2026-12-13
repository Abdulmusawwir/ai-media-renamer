"""Bring-your-own-GGUF support: discovery, activation, rollback and args."""

from __future__ import annotations

from pathlib import Path

import pytest

import engine
from server.routes import models as models_route
from server.schemas import ModelActivateRequest


def _file(path: Path, payload: bytes = b"x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return path


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------


def test_discover_models_pairs_mmproj_and_marks_active(monkeypatch, tmp_path):
    models_dir = tmp_path / "models"
    vision = _file(models_dir / "Qwen2-VL-7B-Instruct-Q4_K_M.gguf", b"a" * 10)
    mmproj = _file(models_dir / "mmproj-Qwen2-VL-7B-Q8_0.gguf")
    text = _file(models_dir / "qwen2.5-3b-instruct-q4_k_m.gguf")
    monkeypatch.setattr(engine, "config", {
        "model": {"llamacpp": {"model_dir": str(models_dir), "gguf_path": str(vision)}},
    })

    found = engine.discover_llamacpp_models()
    by_name = {entry["name"]: entry for entry in found}

    assert len(found) == 2  # the mmproj is not offered as a model of its own
    assert by_name[vision.stem]["vision"] is True
    assert by_name[vision.stem]["mmproj"] == str(mmproj)
    assert by_name[vision.stem]["active"] is True
    assert by_name[vision.stem]["size_bytes"] == 10
    assert by_name[text.stem]["vision"] is False
    assert by_name[text.stem]["active"] is False
    assert found[0]["active"] is True  # active model sorts first


def test_discover_models_scans_extra_dirs_without_duplicates(monkeypatch, tmp_path):
    primary = tmp_path / "primary"
    extra = tmp_path / "extra"
    _file(primary / "a.gguf")
    _file(extra / "b.gguf")
    monkeypatch.setattr(engine, "config", {
        "model": {"llamacpp": {"model_dir": str(primary)}},
    })

    names = [m["name"] for m in engine.discover_llamacpp_models([extra, primary])]
    assert sorted(names) == ["a", "b"]


def test_discover_models_ignores_missing_dirs(monkeypatch, tmp_path):
    monkeypatch.setattr(engine, "config", {
        "model": {"llamacpp": {"model_dir": str(tmp_path / "nope")}},
    })
    assert engine.discover_llamacpp_models() == []


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


def test_configure_custom_persists_and_clears_optional_keys(monkeypatch, tmp_path):
    monkeypatch.setattr(engine, "save_config", lambda: None)
    monkeypatch.setattr(engine, "config", {
        "model": {"name": "old", "text_model": "old", "providers": {}},
    })
    gguf = _file(tmp_path / "My Model.gguf")
    mmproj = _file(tmp_path / "mmproj.gguf")
    exe = _file(tmp_path / "llama-server.exe")

    saved = engine.configure_llamacpp_custom(
        gguf, mmproj, "my-alias", ctx=16384, extra_args="-ngl 99", server_exe=exe,
    )

    assert saved["gguf_path"] == str(gguf)
    assert saved["gguf_name"] == "my-alias"
    assert saved["vision"] is True
    assert saved["ctx"] == 16384
    assert saved["extra_args"] == "-ngl 99"
    assert saved["server_exe"] == str(exe)
    assert engine.config["model"]["providers"]["llamacpp"]["selected_model"] == "my-alias"
    assert engine.config["model"]["name"] == "my-alias"

    # A later call without the optional values drops the stale tuning.
    engine.configure_llamacpp_custom(gguf)
    current = engine.config["model"]["llamacpp"]
    assert "ctx" not in current
    assert "extra_args" not in current
    assert "server_exe" not in current
    assert current["vision"] is False


def test_configure_custom_rejects_bad_paths_and_ctx(tmp_path):
    gguf = _file(tmp_path / "m.gguf")
    with pytest.raises(ValueError):
        engine.configure_llamacpp_custom(tmp_path / "missing.gguf")
    with pytest.raises(ValueError):
        engine.configure_llamacpp_custom(_file(tmp_path / "not-a-model.bin"))
    with pytest.raises(ValueError):
        engine.configure_llamacpp_custom(gguf, tmp_path / "missing-mmproj.gguf")
    with pytest.raises(ValueError):
        engine.configure_llamacpp_custom(gguf, server_exe=tmp_path / "missing.exe")
    with pytest.raises(ValueError):
        engine.configure_llamacpp_custom(gguf, ctx=128)


def test_catalog_install_keeps_custom_server_path(monkeypatch, tmp_path):
    monkeypatch.setattr(engine, "save_config", lambda: None)
    monkeypatch.setattr(engine, "config", {"model": {"llamacpp": {
        "server_exe": r"C:\llama-cpp\llama-server.exe", "ctx": 4096,
    }}})
    gguf = _file(tmp_path / "catalog.gguf")
    engine.configure_llamacpp_install("qwen2.5vl:7b", gguf, None, make_default=False)
    current = engine.config["model"]["llamacpp"]
    assert current["server_exe"] == r"C:\llama-cpp\llama-server.exe"
    assert "ctx" not in current
    assert current["vision"] is False


# ---------------------------------------------------------------------------
# Server arguments / lifecycle
# ---------------------------------------------------------------------------


def test_server_args_honour_ctx_extra_args_and_mmproj(monkeypatch, tmp_path):
    mmproj = _file(tmp_path / "mm.gguf")
    monkeypatch.setattr(engine, "config", {
        "model": {"llamacpp": {"base_url": "http://127.0.0.1:9099/v1"}},
    })

    args = engine._llamacpp_server_args("llama-server.exe", {
        "gguf_path": r"C:\models\m.gguf",
        "gguf_name": "alias",
        "mmproj_path": str(mmproj),
        "ctx": 4096,
        "extra_args": '-ngl 99 --flash-attn "on"',
    })

    assert args[:3] == ["llama-server.exe", "-m", r"C:\models\m.gguf"]
    assert args[args.index("--port") + 1] == "9099"
    assert args[args.index("-c") + 1] == "4096"
    assert args[args.index("--alias") + 1] == "alias"
    assert args[args.index("--mmproj") + 1] == str(mmproj)
    assert "-ngl" in args and "99" in args
    assert "on" in args and '"on"' not in args


def test_restart_never_stops_a_foreign_server(monkeypatch):
    monkeypatch.setattr(engine, "llamacpp_status", lambda: {
        "running": True, "owned": False, "base_url": "http://127.0.0.1:8080/v1",
    })
    calls: list[str] = []
    monkeypatch.setattr(engine, "stop_llamacpp_server", lambda: calls.append("stop") or True)
    monkeypatch.setattr(
        engine, "ensure_llamacpp_server", lambda timeout=40: calls.append("start") or True,
    )

    result = engine.restart_llamacpp_server()

    assert result["ok"] is False
    assert result["foreign"] is True
    assert calls == []


def test_restart_reloads_an_owned_server(monkeypatch):
    monkeypatch.setattr(engine, "llamacpp_status", lambda: {
        "running": True, "owned": True, "base_url": "http://127.0.0.1:8080/v1",
    })
    monkeypatch.setattr(engine, "stop_llamacpp_server", lambda: True)
    monkeypatch.setattr(engine, "ensure_llamacpp_server", lambda timeout=40: True)

    result = engine.restart_llamacpp_server()

    assert result["ok"] is True
    assert result["restarted"] is True
    assert result["log_tail"] == ""


def test_restart_reports_log_tail_on_failure(monkeypatch):
    monkeypatch.setattr(engine, "llamacpp_status", lambda: {
        "running": False, "owned": False, "base_url": "http://127.0.0.1:8080/v1",
    })
    monkeypatch.setattr(engine, "stop_llamacpp_server", lambda: False)
    monkeypatch.setattr(engine, "ensure_llamacpp_server", lambda timeout=40: False)
    monkeypatch.setattr(engine, "_llamacpp_log_tail", lambda: "error loading model")

    result = engine.restart_llamacpp_server()

    assert result["ok"] is False
    assert result["log_tail"] == "error loading model"


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


def test_activate_route_refuses_while_analysis_runs(monkeypatch):
    monkeypatch.setattr(models_route.deps, "analysis_running", lambda: True)

    with pytest.raises(models_route.HTTPException) as exc:
        models_route.activate_model(ModelActivateRequest(gguf_path="whatever.gguf"))

    assert exc.value.status_code == 409


def test_activate_route_rolls_back_a_model_that_will_not_start(monkeypatch, tmp_path):
    monkeypatch.setattr(models_route.deps, "analysis_running", lambda: False)
    monkeypatch.setattr(models_route.deps, "commit_running", lambda: False)
    monkeypatch.setattr(models_route, "models_active_downloads", lambda: False)
    old = {"gguf_name": "old", "gguf_path": r"C:\old.gguf", "mmproj_path": ""}
    monkeypatch.setattr(engine, "config", {"model": {"llamacpp": dict(old)}})
    saves: list[int] = []
    monkeypatch.setattr(engine, "save_config", lambda: saves.append(1))
    monkeypatch.setattr(engine, "reload_config", lambda: None)
    restarts: list[str] = []
    monkeypatch.setattr(engine, "restart_llamacpp_server", lambda timeout=90: (
        restarts.append("restart") or {
            "ok": False, "restarted": True, "foreign": False,
            "message": "boom", "log_tail": "tail",
        }
    ))
    gguf = _file(tmp_path / "new.gguf")

    result = models_route.activate_model(ModelActivateRequest(gguf_path=str(gguf)))

    assert result.ok is False
    assert result.log_tail == "tail"
    assert result.model == "old"
    assert engine.config["model"]["llamacpp"] == old
    assert "providers" not in engine.config["model"]
    assert saves  # the rollback was persisted
    assert restarts.count("restart") == 2  # failed start, then restore the old model


# ---------------------------------------------------------------------------
# Migration uses the configured model folder
# ---------------------------------------------------------------------------


def test_migrate_paths_uses_configured_model_dir(monkeypatch, tmp_path):
    model_dir = tmp_path / "custom-models"
    gguf = _file(model_dir / "qwen2-vl-7b-q4_k_m.gguf")
    monkeypatch.setattr(engine, "_migration_enabled", lambda: True)
    monkeypatch.setattr(engine, "load_setup_profile", lambda: {"onboarded": True})
    monkeypatch.setattr(engine, "save_config", lambda: None)
    monkeypatch.setattr(engine, "config", {
        "model": {"llamacpp": {"model_dir": str(model_dir), "gguf_path": ""}},
    })

    assert engine.migrate_llamacpp_paths() is True
    assert engine.config["model"]["llamacpp"]["gguf_path"] == str(gguf)


# ---------------------------------------------------------------------------
# Environment: a configured projector means vision
# ---------------------------------------------------------------------------


def test_environment_treats_configured_mmproj_as_vision(monkeypatch, tmp_path):
    mmproj = _file(tmp_path / "mm.gguf")

    class _Provider:
        def available_models(self):
            return ["my-qwen"]

    monkeypatch.setattr(engine, "_llamacpp_server_running", lambda: True)
    monkeypatch.setattr(engine, "get_provider", lambda name: _Provider())
    monkeypatch.setattr(engine, "_resolve_binary_path", lambda name: r"C:\bin\x.exe")
    monkeypatch.setattr(engine, "config", {
        "model": {"llamacpp": {"mmproj_path": str(mmproj), "gguf_name": "my-qwen"}},
    })

    env = engine.check_environment()

    assert env["model_available"] is True
    assert "my-qwen" in env["vision_models"]
