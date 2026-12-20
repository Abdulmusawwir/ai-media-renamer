"""Bring-your-own-GGUF support: discovery, activation, rollback and args."""

from __future__ import annotations

import re
import struct
from pathlib import Path

import pytest

import engine
import engine_providers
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


def test_install_dirs_posix_uses_conventional_places_and_no_drives(monkeypatch):
    monkeypatch.setattr(engine, "_is_windows", lambda: False)
    monkeypatch.setattr(engine, "config", {"model": {"llamacpp": {}}})
    monkeypatch.setattr(engine, "_resolve_binary_path", lambda name: None)
    probed: list[str] = []
    real_exists = Path.exists

    def spy_exists(self):
        probed.append(str(self))
        return real_exists(self)

    monkeypatch.setattr(Path, "exists", spy_exists)

    dirs = [str(folder) for folder in engine._llamacpp_install_dirs()]
    home = Path.home()

    assert str(engine.BASE_DIR) in dirs
    assert str(home / ".local" / "bin") in dirs
    assert str(Path("/usr/local/bin")) in dirs
    assert str(Path("/opt/homebrew/bin")) in dirs
    assert str(Path("/usr/bin")) in dirs
    assert str(home / "llama.cpp") in dirs
    # No Windows drive root was probed (they look like "C:/").
    assert not [path for path in probed if re.fullmatch(r"[A-Za-z]:[\\/]", path)]


def test_install_dirs_windows_sequence_is_unchanged(monkeypatch):
    monkeypatch.setattr(engine, "_is_windows", lambda: True)
    monkeypatch.setattr(engine, "config", {"model": {"llamacpp": {}}})
    monkeypatch.setattr(engine, "_resolve_binary_path", lambda name: None)
    monkeypatch.setenv("LOCALAPPDATA", "C:/Users/tester/AppData/Local")
    monkeypatch.setenv("ProgramFiles", "C:/Program Files")

    dirs = engine._llamacpp_install_dirs()
    home = Path.home()
    expected = [
        engine.LLAMACPP_MODELS_DIR,
        home / "llama.cpp",
        home / "llama.cpp" / "build" / "bin",
        home / "llama-cpp",
        home / "llama-cpp" / "models",
        Path("C:/Users/tester/AppData/Local") / "llama.cpp",
        Path("C:/Program Files") / "llama.cpp",
    ]
    for letter in "CDEFG":
        root = Path(f"{letter}:/")
        if not root.exists():
            continue
        expected += [
            root / "llama-cpp", root / "llama-cpp" / "models",
            root / "llama.cpp", root / "llama.cpp" / "models",
        ]

    assert dirs == expected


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
    monkeypatch.setattr(engine, "find_llamacpp_server", lambda: {
        "found": False, "path": "", "source": "",
    })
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

    models_route._run_activation(ModelActivateRequest(gguf_path=str(gguf)))
    status = models_route._activation_snapshot()

    assert status.state == "error"
    assert status.message == "boom"
    assert status.log_tail == "tail"
    assert status.model == "old"
    assert status.duration_ms is not None
    assert engine.config["model"]["llamacpp"] == old
    assert "providers" not in engine.config["model"]
    assert saves  # the rollback was persisted
    assert restarts.count("restart") == 2  # failed start, then restore the old model


def test_activate_route_refuses_a_second_load(monkeypatch):
    monkeypatch.setattr(models_route.deps, "analysis_running", lambda: False)
    monkeypatch.setattr(models_route.deps, "commit_running", lambda: False)
    monkeypatch.setattr(models_route, "models_active_downloads", lambda: False)
    monkeypatch.setattr(models_route, "activation_running", lambda: True)
    monkeypatch.setattr(models_route, "_ACTIVATION", {"state": "running"})

    with pytest.raises(models_route.HTTPException) as exc:
        models_route.activate_model(ModelActivateRequest(gguf_path="m.gguf"))

    assert exc.value.status_code == 409


def test_activate_route_requires_a_model_or_profile():
    with pytest.raises(models_route.HTTPException) as exc:
        models_route.activate_model(ModelActivateRequest())

    assert exc.value.status_code == 400


def _fake_launcher_profile(**overrides):
    profile = {
        "id": "profile-1",
        "name": "qwen",
        "alias": "qwen",
        "source": r"C:\scripts\run_qwen.bat",
        "source_name": "run_qwen.bat",
        "model_path": r"C:\models\qwen.gguf",
        "mmproj_path": None,
        "ctx": 32768,
        "extra_args": "",
        "server_exe": "",
        "vision": False,
        "available": True,
        "warnings": [],
    }
    profile.update(overrides)
    return profile


def test_resolve_profile_keeps_the_launcher_vision_by_default(monkeypatch):
    monkeypatch.setattr(engine, "discover_llamacpp_launchers", lambda extra=None: [
        _fake_launcher_profile(vision=True),
    ])

    resolved = models_route._resolve_profile(ModelActivateRequest(profile_id="profile-1"))

    assert resolved["vision"] is True


def test_resolve_profile_applies_an_explicit_vision_override(monkeypatch):
    monkeypatch.setattr(engine, "discover_llamacpp_launchers", lambda extra=None: [
        _fake_launcher_profile(vision=False),
    ])

    resolved = models_route._resolve_profile(
        ModelActivateRequest(profile_id="profile-1", vision=True)
    )

    assert resolved["vision"] is True


def test_activation_passes_the_vision_override_to_configure(monkeypatch):
    monkeypatch.setattr(engine, "discover_llamacpp_launchers", lambda extra=None: [
        _fake_launcher_profile(vision=False),
    ])
    monkeypatch.setattr(engine, "find_llamacpp_server", lambda: {
        "found": False, "path": "", "source": "",
    })
    monkeypatch.setattr(engine, "config", {"model": {"llamacpp": {}}})
    monkeypatch.setattr(engine, "save_config", lambda: None)
    monkeypatch.setattr(engine, "reload_config", lambda: None)
    monkeypatch.setattr(engine, "restart_llamacpp_server", lambda timeout=90: {
        "ok": True, "restarted": True, "foreign": False,
        "message": "Model loaded.", "log_tail": "",
    })
    seen: list[bool | None] = []

    def _configure(*_args, **kwargs):
        seen.append(kwargs.get("vision"))
        return {}

    monkeypatch.setattr(engine, "configure_llamacpp_custom", _configure)

    models_route._run_activation(ModelActivateRequest(profile_id="profile-1", vision=True))
    models_route._run_activation(ModelActivateRequest(profile_id="profile-1"))

    # Explicit override first, then the profile's own value when it is None.
    assert seen == [True, False]


def test_http_activate_returns_at_once_and_status_polls_to_done(monkeypatch, tmp_path):
    import threading
    import time

    from fastapi.testclient import TestClient

    from server.main import app

    monkeypatch.setattr(models_route.deps, "analysis_running", lambda: False)
    monkeypatch.setattr(models_route.deps, "commit_running", lambda: False)
    monkeypatch.setattr(models_route, "models_active_downloads", lambda: False)
    monkeypatch.setattr(models_route, "_ACTIVATION", dict(models_route._ACTIVATION, state="idle"))
    monkeypatch.setattr(engine, "find_llamacpp_server", lambda: {
        "found": False, "path": "", "source": "",
    })
    monkeypatch.setattr(engine, "config", {"model": {"llamacpp": {}}})
    monkeypatch.setattr(engine, "save_config", lambda: None)
    monkeypatch.setattr(engine, "reload_config", lambda: None)
    release = threading.Event()

    def _slow_configure(*_args, **_kwargs):
        release.wait(5)
        return {}

    monkeypatch.setattr(engine, "configure_llamacpp_custom", _slow_configure)
    monkeypatch.setattr(engine, "restart_llamacpp_server", lambda timeout=90: {
        "ok": True, "restarted": True, "foreign": False,
        "message": "Model loaded.", "log_tail": "",
    })
    gguf = _file(tmp_path / "bg.gguf")

    with TestClient(app) as client:
        response = client.post("/api/models/activate", json={"gguf_path": str(gguf)})
        assert response.status_code == 200
        assert response.json()["state"] == "running"
        release.set()
        status: dict = {"state": "running"}
        for _ in range(100):
            status = client.get("/api/models/activate-status").json()
            if status["state"] != "running":
                break
            time.sleep(0.02)

    assert status["state"] == "done"
    assert status["message"] == "Model loaded."


# ---------------------------------------------------------------------------
# Launcher scripts as profiles
# ---------------------------------------------------------------------------


def test_parse_launcher_reads_continuations_vars_and_drops_owned_flags(tmp_path):
    models = tmp_path / "models"
    model = _file(models / "my-model.gguf")
    mmproj = _file(models / "mmproj-my-model.gguf")
    exe = _file(tmp_path / "llama-server.exe")
    script = tmp_path / "run_my_model.bat"
    script.write_text(
        "@echo off\n"
        'cd /d "%~dp0"\n'
        "SET MODEL_PATH=.\\models\\my-model.gguf\n"
        'SET MMPROJ_PATH=".\\models\\mmproj-my-model.gguf"\n'
        "taskkill /F /IM llama-server.exe >nul 2>&1\n"
        "llama-server.exe ^\n"
        '  -m "%MODEL_PATH%" ^\n'
        '  --mmproj "%MMPROJ_PATH%" ^\n'
        "  --alias local-model,my-alias ^\n"
        "  -ngl 99 ^\n"
        "  --cpu-moe ^\n"
        "  -c 32768 ^\n"
        "  --port 8080 ^\n"
        "  --host 0.0.0.0\n"
        "pause\n",
        encoding="utf-8",
    )

    profiles = engine.parse_llamacpp_launcher(script)

    assert len(profiles) == 1
    profile = profiles[0]
    assert profile["name"] == "my-alias"
    assert profile["model_path"] == str(model)
    assert profile["mmproj_path"] == str(mmproj)
    assert profile["vision"] is True
    assert profile["available"] is True
    assert profile["ctx"] == 32768
    assert profile["server_exe"] == str(exe)
    assert profile["source"] == str(script)
    extra = profile["extra_args"]
    assert "-ngl 99" in extra and "--cpu-moe" in extra
    for owned in ("-m ", "--mmproj", "--alias", "-c ", "--port", "--host"):
        assert owned not in extra
    assert any("0.0.0.0" in warning for warning in profile["warnings"])


def test_parse_launcher_returns_every_menu_block(tmp_path):
    _file(tmp_path / "models" / "a.gguf")
    _file(tmp_path / "models" / "b.gguf")
    script = tmp_path / "menu.bat"
    script.write_text(
        "goto :MENU\n"
        ":RUN_A\n"
        "llama-server.exe -m .\\models\\a.gguf --alias a -c 4096 --host 127.0.0.1\n"
        "goto :MENU\n"
        ":RUN_B\n"
        "llama-server.exe -m .\\models\\b.gguf --alias b -c 8192 --host 127.0.0.1\n",
        encoding="utf-8",
    )

    profiles = engine.parse_llamacpp_launcher(script)

    assert [p["name"] for p in profiles] == ["a", "b"]
    assert [p["ctx"] for p in profiles] == [4096, 8192]
    assert len({p["id"] for p in profiles}) == 2
    assert all(not p["warnings"] for p in profiles)


def test_parse_launcher_ignores_scripts_without_a_model(tmp_path):
    _file(tmp_path / "models" / "a.gguf")
    script = tmp_path / "stop_only.bat"
    script.write_text(
        "taskkill /F /IM llama-server.exe\n"
        "echo llama-server stopped.\n",
        encoding="utf-8",
    )
    assert engine.parse_llamacpp_launcher(script) == []


def test_parse_launcher_flags_a_missing_model(tmp_path):
    script = tmp_path / "stale.bat"
    script.write_text(
        "llama-server.exe -m .\\models\\gone.gguf --alias gone\n", encoding="utf-8",
    )
    profile = engine.parse_llamacpp_launcher(script)[0]
    assert profile["available"] is False
    assert any("not found" in warning for warning in profile["warnings"])


def test_parse_launcher_reads_powershell_scripts(tmp_path):
    model = _file(tmp_path / "gguf files" / "Qwen3 8B Q4_K_M.gguf")
    _file(tmp_path / "bin" / "llama-server.exe")
    script = tmp_path / "start-qwen.ps1"
    script.write_text(
        '$env:MODEL_DIR = "gguf files"\n'
        "& .\\bin\\llama-server.exe `\n"
        '  --model "$env:MODEL_DIR\\Qwen3 8B Q4_K_M.gguf" `\n'
        "  --ctx-size 16384 `\n"
        "  -ngl 99\n",
        encoding="utf-8",
    )

    profile = engine.parse_llamacpp_launcher(script)[0]

    assert profile["model_path"] == str(model)
    assert profile["ctx"] == 16384
    assert profile["server_exe"] == str(tmp_path / "bin" / "llama-server.exe")
    assert profile["extra_args"] == "-ngl 99"


def test_parse_launcher_reads_bash_scripts(tmp_path):
    model = _file(tmp_path / "gguf files" / "qwen3-8b.gguf")
    _file(tmp_path / "bin" / "llama-server.exe")
    script = tmp_path / "serve.sh"
    script.write_text(
        "#!/usr/bin/env bash\n"
        "export MODEL_DIR='gguf files'\n"
        "./bin/llama-server.exe \\\n"
        '  -m "$MODEL_DIR/qwen3-8b.gguf" \\\n'
        "  -c 4096 --port 9090\n",
        encoding="utf-8",
    )

    profile = engine.parse_llamacpp_launcher(script)[0]

    assert profile["model_path"] == str(model)
    assert profile["ctx"] == 4096
    assert "--port" not in profile["extra_args"]


def test_parse_launcher_reads_utf16le_powershell(tmp_path):
    # PowerShell 5.1 writes .ps1 as UTF-16LE with a BOM; reading it as UTF-8
    # would leave NUL bytes between every character and find no command.
    model = _file(tmp_path / "models" / "m.gguf")
    _file(tmp_path / "bin" / "llama-server.exe")
    text = (
        "& .\\bin\\llama-server.exe `\n"
        '  -m ".\\models\\m.gguf" ` # the model\n'
        "  -c 4096\n"
    )
    script = tmp_path / "utf16.ps1"
    script.write_bytes(b"\xff\xfe" + text.encode("utf-16-le"))

    profile = engine.parse_llamacpp_launcher(script)[0]

    assert profile["model_path"] == str(model)
    assert profile["ctx"] == 4096


def test_parse_launcher_reads_cp1252_batch_file_with_accented_path(tmp_path):
    # cmd files are often cp1252 with no BOM; a naive errors="replace" decode
    # would turn "modèle" into "mod?le" and silently miss the model.
    model = _file(tmp_path / "models" / "modèle-vision.gguf")
    script = tmp_path / "run.bat"
    script.write_bytes(
        (
            "@echo off\n"
            'llama-server.exe -m ".\\models\\modèle-vision.gguf" -c 2048\n'
        ).encode("cp1252")
    )

    profile = engine.parse_llamacpp_launcher(script)[0]

    assert profile["model_path"] == str(model)
    assert profile["available"] is True
    assert profile["ctx"] == 2048


def test_parse_launcher_reads_utf8_bom_bash(tmp_path):
    model = _file(tmp_path / "models" / "m.gguf")
    _file(tmp_path / "bin" / "llama-server.exe")
    text = (
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        "./bin/llama-server.exe \\\n"
        '  -m "./models/m.gguf" \\\n'
        "  -c 2048\n"
    )
    script = tmp_path / "bom.sh"
    script.write_bytes(b"\xef\xbb\xbf" + text.encode("utf-8"))

    profile = engine.parse_llamacpp_launcher(script)[0]

    assert profile["model_path"] == str(model)
    assert profile["ctx"] == 2048


def test_parse_launcher_resolves_psscriptroot_and_join_path(tmp_path):
    model = _file(tmp_path / "gguf files" / "Qwen3 8B.gguf")
    _file(tmp_path / "bin" / "llama-server.exe")
    script = tmp_path / "join.ps1"
    script.write_text(
        "param(\n"
        "    [int]$Ctx = 16384\n"
        ")\n"
        "$server = Join-Path $PSScriptRoot 'bin\\llama-server.exe'\n"
        "$modelDir = Join-Path $PSScriptRoot 'gguf files'\n"
        "& $server `\n"
        '  --model "$modelDir\\Qwen3 8B.gguf" `\n'
        "  --ctx-size $Ctx\n",
        encoding="utf-8",
    )

    profile = engine.parse_llamacpp_launcher(script)[0]

    assert profile["model_path"] == str(model)
    assert profile["server_exe"] == str(tmp_path / "bin" / "llama-server.exe")
    assert profile["ctx"] == 16384


def test_parse_launcher_expands_bash_default_values(tmp_path):
    model = _file(tmp_path / "gguf files" / "qwen3-8b.gguf")
    _file(tmp_path / "bin" / "llama-server.exe")
    script = tmp_path / "defaults.sh"
    script.write_text(
        "#!/usr/bin/env bash\n"
        "set -e\n"
        'MODEL_DIR="${MODEL_DIR:-gguf files}"\n'
        'CTX="${CTX:-4096}"\n'
        "./bin/llama-server.exe \\\n"
        '  -m "$MODEL_DIR/qwen3-8b.gguf" \\\n'
        '  -c "$CTX"\n',
        encoding="utf-8",
    )

    profile = engine.parse_llamacpp_launcher(script)[0]

    assert profile["model_path"] == str(model)
    assert profile["ctx"] == 4096


def test_parse_launcher_accepts_inline_flag_values(tmp_path):
    model = _file(tmp_path / "m.gguf")
    mmproj = _file(tmp_path / "mm.gguf")
    script = tmp_path / "inline.bat"
    script.write_text(
        f'llama-server.exe --model="{model}" --mmproj="{mmproj}" '
        "--alias=inline -c=2048 --temp=0.6\n",
        encoding="utf-8",
    )

    profile = engine.parse_llamacpp_launcher(script)[0]

    assert profile["model_path"] == str(model)
    assert profile["mmproj_path"] == str(mmproj)
    assert profile["name"] == "inline"
    assert profile["ctx"] == 2048
    assert profile["extra_args"] == "--temp=0.6"


def test_install_dirs_survive_a_dead_drive(monkeypatch):
    """A disconnected mapped drive raises OSError from exists(); discovery skips it."""
    monkeypatch.setattr(engine, "_is_windows", lambda: True)
    monkeypatch.setattr(engine, "config", {"model": {"llamacpp": {}}})
    real_exists = engine.Path.exists

    def fake_exists(self):  # noqa: ANN001 - mirrors Path.exists
        if str(self) == "E:\\":
            raise OSError(55, "The specified network resource or device is no longer available")
        return real_exists(self)

    monkeypatch.setattr(engine.Path, "exists", fake_exists)

    dirs = engine._llamacpp_install_dirs()

    assert dirs  # the healthy drives are still scanned
    assert all(not str(d).startswith("E:") for d in dirs)


def test_find_llamacpp_server_prefers_configured_then_detected(monkeypatch, tmp_path):
    exe = _file(tmp_path / "install" / "llama-server.exe")
    monkeypatch.setattr(engine, "LLAMACPP_SERVER_EXE", "llama-server.exe")
    monkeypatch.setattr(engine, "_resolve_binary_path", lambda name: None)
    monkeypatch.setattr(engine, "config", {"model": {"llamacpp": {}}})
    monkeypatch.setattr(engine, "_llamacpp_install_dirs", lambda: [tmp_path / "install"])

    assert engine.find_llamacpp_server() == {
        "found": True, "path": str(exe), "source": "detected",
    }

    monkeypatch.setattr(engine, "config", {
        "model": {"llamacpp": {"server_exe": str(exe)}},
    })
    assert engine.find_llamacpp_server()["source"] == "configured"


# ---------------------------------------------------------------------------
# Models already on disk (setup can skip the download)
# ---------------------------------------------------------------------------


def test_find_local_models_prefers_the_saved_model(monkeypatch, tmp_path):
    saved = _file(tmp_path / "saved.gguf")
    monkeypatch.setattr(engine, "config", {"model": {"llamacpp": {
        "gguf_path": str(saved), "gguf_name": "saved", "ctx": 16384,
        "extra_args": "-ngl 99", "server_exe": r"C:\llama\llama-server.exe",
    }}})
    monkeypatch.setattr(engine, "discover_llamacpp_launchers", lambda extra=None: [{
        "id": "abc", "name": "scripted", "model_path": str(tmp_path / "other.gguf"),
        "mmproj_path": None, "ctx": 8192, "extra_args": "", "server_exe": "",
        "vision": False, "available": True, "source_name": "run.bat",
    }])

    models = engine.find_local_models()

    assert [m["name"] for m in models] == ["saved", "scripted"]
    assert models[0]["source"] == "config"
    assert models[0]["extra_args"] == "-ngl 99"
    assert models[0]["fit"]["level"]
    assert models[1]["fit"]["level"]


def test_find_local_models_skips_files_that_are_gone(monkeypatch, tmp_path):
    monkeypatch.setattr(engine, "config", {"model": {"llamacpp": {
        "gguf_path": str(tmp_path / "gone.gguf"),
    }}})
    monkeypatch.setattr(engine, "discover_llamacpp_launchers", lambda extra=None: [{
        "id": "stale", "name": "stale", "model_path": str(tmp_path / "stale.gguf"),
        "mmproj_path": None, "ctx": None, "extra_args": "", "server_exe": "",
        "vision": False, "available": False, "source_name": "old.bat",
    }])

    assert engine.find_local_models() == []


def test_find_local_models_does_not_repeat_the_saved_model(monkeypatch, tmp_path):
    saved = _file(tmp_path / "same.gguf")
    monkeypatch.setattr(engine, "config", {"model": {"llamacpp": {
        "gguf_path": str(saved), "gguf_name": "same", "ctx": 32768,
    }}})
    monkeypatch.setattr(engine, "discover_llamacpp_launchers", lambda extra=None: [{
        "id": "same", "name": "same", "model_path": str(saved),
        "mmproj_path": None, "ctx": 32768, "extra_args": "", "server_exe": "",
        "vision": False, "available": True, "source_name": "run.bat",
    }])

    assert len(engine.find_local_models()) == 1


# ---------------------------------------------------------------------------
# Fit estimate
# ---------------------------------------------------------------------------


def _gguf_string(value: str) -> bytes:
    raw = value.encode("utf-8")
    return struct.pack("<Q", len(raw)) + raw


def _write_gguf(path: Path, metadata: dict) -> Path:
    """Write a GGUF header carrying only metadata (no tensors), for fit tests."""
    def _value(value) -> bytes:
        if isinstance(value, bool):
            return struct.pack("<I?", 7, value)
        if isinstance(value, int):
            if 0 <= value < 2**32:
                return struct.pack("<II", 4, value)
            return struct.pack("<IQ", 10, value)
        if isinstance(value, float):
            return struct.pack("<If", 6, value)
        if isinstance(value, str):
            return struct.pack("<I", 8) + _gguf_string(value)
        if isinstance(value, list):
            body = b"".join(struct.pack("<I", int(item)) for item in value)
            return struct.pack("<IIQ", 9, 4, len(value)) + body
        raise TypeError(value)

    payload = [
        b"GGUF", struct.pack("<IQQ", 3, 0, len(metadata)),
    ]
    for key, value in metadata.items():
        payload += [_gguf_string(key), _value(value)]
    path.write_bytes(b"".join(payload))
    return path


# 4 layers x (2 KV heads x 128 key + 2 KV heads x 128 value) x 2 bytes (f16)
# = 4096 bytes per token.
_GGUF_METADATA = {
    "general.architecture": "testarch",
    "testarch.block_count": 4,
    "testarch.attention.head_count": 8,
    "testarch.attention.head_count_kv": 2,
    "testarch.attention.key_length": 128,
    "testarch.attention.value_length": 128,
    "testarch.embedding_length": 1024,
}


def _fit_hardware(monkeypatch):
    monkeypatch.setattr(engine, "hardware_info", lambda refresh=False: {
        "gpus": [{"name": "Test GPU", "vram_mb": 16384}],
        "vram_total_mb": 16384, "ram_mb": 32768,
    })


def test_fit_reads_kv_cache_from_gguf_metadata(monkeypatch, tmp_path):
    _fit_hardware(monkeypatch)
    model = _write_gguf(tmp_path / "m.gguf", _GGUF_METADATA)

    fit = engine.estimate_model_fit(model, ctx=8192)

    assert fit["kv_mb"] == 32.0
    assert "testarch" in fit["message"]
    assert engine.read_gguf_metadata(model)["general.architecture"] == "testarch"
    # 4096 bytes/token x 16384 tokens = 64 MiB: the estimate scales with ctx.
    assert engine.estimate_model_fit(model, ctx=16384)["kv_mb"] == 64.0


def test_fit_honours_quantized_kv_cache_flags(monkeypatch, tmp_path):
    _fit_hardware(monkeypatch)
    model = _write_gguf(tmp_path / "m.gguf", _GGUF_METADATA)

    q8 = engine.estimate_model_fit(model, ctx=8192, extra_args="-ngl 99 -ctk q8_0 -ctv q8_0")
    inline = engine.estimate_model_fit(
        model, ctx=8192, extra_args="--cache-type-k=q8_0 --cache-type-v=q8_0",
    )

    assert q8["kv_mb"] == 16.0  # one byte per element instead of two
    assert inline["kv_mb"] == 16.0


def test_fit_reads_per_layer_kv_heads(monkeypatch, tmp_path):
    _fit_hardware(monkeypatch)
    model = _write_gguf(tmp_path / "m.gguf", {
        **_GGUF_METADATA,
        "testarch.attention.head_count_kv": [2, 2, 4, 4],
    })

    # (2 + 2 + 4 + 4) heads x (128 key + 128 value) x 2 bytes x 8192 tokens.
    assert engine.estimate_model_fit(model, ctx=8192)["kv_mb"] == 48.0


def test_fit_counts_only_full_attention_layers_in_hybrid_models(monkeypatch, tmp_path):
    _fit_hardware(monkeypatch)
    model = _write_gguf(tmp_path / "m.gguf", {
        **_GGUF_METADATA,
        "testarch.full_attention_interval": 4,
    })

    # One of four layers keeps a KV cache: 4096 / 4 = 1024 bytes per token.
    assert engine.estimate_model_fit(model, ctx=8192)["kv_mb"] == 8.0


def test_fit_falls_back_to_size_heuristic_without_a_header(monkeypatch, tmp_path):
    _fit_hardware(monkeypatch)
    garbage = _file(tmp_path / "garbage.gguf", b"not a gguf header at all")
    truncated = tmp_path / "truncated.gguf"
    truncated.write_bytes(b"GGUF" + struct.pack("<I", 3) + b"\x00\x00")

    assert engine.estimate_model_fit(garbage, ctx=8192)["kv_mb"] == 150.0
    assert engine.estimate_model_fit(truncated, ctx=8192)["kv_mb"] == 150.0
    # Below 8K the heuristic keeps its old 128 MB floor.
    assert engine.estimate_model_fit(garbage, ctx=4096)["kv_mb"] == 128.0


def test_fit_message_explains_moe_sparsity(monkeypatch, tmp_path):
    _fit_hardware(monkeypatch)
    dense = _write_gguf(tmp_path / "dense.gguf", _GGUF_METADATA)
    moe = _write_gguf(tmp_path / "moe.gguf", {
        **_GGUF_METADATA,
        "testarch.expert_count": 8,
        "testarch.expert_used_count": 2,
    })

    dense_message = engine.estimate_model_fit(dense, ctx=8192)["message"]
    moe_message = engine.estimate_model_fit(moe, ctx=8192)["message"]

    assert "testarch" in dense_message
    assert "expert" not in dense_message.lower()
    assert "8 experts" in moe_message and "2" in moe_message


def test_estimate_model_fit_levels(monkeypatch, tmp_path):
    model = _file(tmp_path / "m.gguf", b"x" * (8 * 1024 * 1024))

    monkeypatch.setattr(engine, "hardware_info", lambda refresh=False: {
        "gpus": [{"name": "Test GPU", "vram_mb": 16384}],
        "vram_total_mb": 16384, "ram_mb": 32768,
    })
    assert engine.estimate_model_fit(model, ctx=8192)["level"] == "gpu"

    monkeypatch.setattr(engine, "hardware_info", lambda refresh=False: {
        "gpus": [{"name": "Small GPU", "vram_mb": 128}],
        "vram_total_mb": 128, "ram_mb": 32768,
    })
    assert engine.estimate_model_fit(model, ctx=8192)["level"] == "mixed"

    monkeypatch.setattr(engine, "hardware_info", lambda refresh=False: {
        "gpus": [], "vram_total_mb": 0, "ram_mb": 16384,
    })
    assert engine.estimate_model_fit(model, ctx=8192)["level"] == "cpu"


def test_estimate_model_fit_too_large(monkeypatch, tmp_path):
    model = _file(tmp_path / "big.gguf", b"x" * (16 * 1024 * 1024))
    monkeypatch.setattr(engine, "hardware_info", lambda refresh=False: {
        "gpus": [{"name": "Tiny", "vram_mb": 8}],
        "vram_total_mb": 8, "ram_mb": 8,
    })
    fit = engine.estimate_model_fit(model, ctx=32768)
    assert fit["level"] == "too_large"
    assert "likely fail" in fit["message"]
    assert fit["speed"] == ""


def test_fit_speed_hint_tracks_level_and_size():
    assert engine._speed_hint("gpu", 6 * 1024) == "~15 s per asset"
    assert engine._speed_hint("mixed", 22 * 1024) == "~2.5 min per asset (1-6.5 min)"
    assert engine._speed_hint("cpu", 4 * 1024) == "~30 s per asset"
    # Very large models round to minutes rather than a huge seconds number.
    assert engine._speed_hint("mixed", 90 * 1024) == "~10.5 min per asset (3.5-26.5 min)"
    assert engine._speed_hint("too_large", 22 * 1024) == ""
    assert engine._speed_hint("unknown", 0) == ""


def test_fit_speed_hint_pins_measured_35b_profile():
    # qwen3.6-35b-a3b vision, 21.7 GB at "mixed": 24-file batch from
    # D:\TestFootages, mean 152 s per asset, spread 51.3-383.7 s.
    hint = engine._speed_hint("mixed", 21.7 * 1024)
    assert hint == "~2.5 min per asset (1-6.5 min)"
    typical, spread = hint.removeprefix("~").split(" min per asset (")
    low, high = spread.removesuffix(" min)").split("-")
    # 152 s rounds to 2.5 min: the typical value is the mean, not the low end.
    assert abs(float(typical) * 60 - 152) <= 30
    assert float(low) * 60 <= 51.3 + 10  # covers the shortest asset
    assert float(high) * 60 >= 383.7  # covers the longest asset


# ---------------------------------------------------------------------------
# Reasoning models: empty content retries with thinking disabled
# ---------------------------------------------------------------------------


class _Message:
    def __init__(self, content: str = "", reasoning: str | None = None):
        self.content = content
        self.reasoning_content = reasoning


class _Choice:
    def __init__(self, message: _Message, finish_reason: str = "stop"):
        self.message = message
        self.finish_reason = finish_reason


class _Response:
    def __init__(self, content: str = "", reasoning: str | None = None,
                 finish_reason: str = "stop"):
        self.choices = [_Choice(_Message(content, reasoning), finish_reason)]
        self.usage = None


class _Completions:
    def __init__(self, responses: list[_Response]):
        self._responses = list(responses)
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self._responses.pop(0)


class _Client:
    def __init__(self, responses: list[_Response]):
        self.chat = type("_Chat", (), {"completions": _Completions(responses)})()


def test_reasoning_empty_content_retries_with_thinking_disabled():
    provider = object.__new__(engine_providers.OpenAIProvider)
    client = _Client([
        _Response('{"new_filename": "x"}'),
    ])

    result = engine_providers.OpenAIProvider._ensure_visible_content(
        provider, client, "m", [{"role": "user", "content": "hi"}], 1024,
        _Response("", reasoning="let me think"),
    )

    assert result.choices[0].message.content == '{"new_filename": "x"}'
    assert client.chat.completions.calls == [{
        "model": "m",
        "messages": [{"role": "user", "content": "hi"}],
        "max_tokens": 1024,
        "extra_body": {"chat_template_kwargs": {"enable_thinking": False}},
    }]


def test_reasoning_rejection_keeps_original_response():
    provider = object.__new__(engine_providers.OpenAIProvider)

    class _Rejecting(_Completions):
        def create(self, **kwargs):
            raise RuntimeError("unknown field")

    client = type("_C", (), {"chat": type("_Chat", (), {"completions": _Rejecting([])})()})()
    original = _Response("", reasoning="thinking only")

    result = engine_providers.OpenAIProvider._ensure_visible_content(
        provider, client, "m", [], 1024, original,
    )

    assert result is original


def test_empty_completion_without_reasoning_raises():
    provider = object.__new__(engine_providers.OpenAIProvider)
    with pytest.raises(RuntimeError, match="empty reply"):
        engine_providers.OpenAIProvider._ensure_visible_content(
            provider, _Client([]), "m", [], 1024, _Response(""),
        )


# ---------------------------------------------------------------------------
# Truncated answers and vision capability
# ---------------------------------------------------------------------------


def test_truncated_completion_retries_with_a_bigger_budget():
    provider = object.__new__(engine_providers.OpenAIProvider)
    client = _Client([_Response('{"new_filename": "complete"}')])
    truncated = _Response('{"new_filename": "cut', finish_reason="length")

    result = engine_providers.OpenAIProvider._retry_if_truncated(
        provider, client, "m", [{"role": "user", "content": "hi"}], 1024, truncated,
    )

    assert result.choices[0].message.content == '{"new_filename": "complete"}'
    assert client.chat.completions.calls[0]["max_tokens"] == 2048


def test_truncated_completion_is_retried_inside_the_flow():
    provider = engine_providers.OpenAIProvider()
    truncated = _Response('{"new_filename": "cut', finish_reason="length")
    complete = _Response('{"new_filename": "complete"}')
    client = _Client([complete])
    provider._request_completion = lambda _c, _m, _msgs, _mt: truncated

    result = provider._analyze_messages(
        client, "m", [{"role": "user", "content": "hi"}], 2048,
    )

    assert result["ok"] is True
    assert client.chat.completions.calls[0]["max_tokens"] == 4096


def test_complete_response_is_not_retried():
    provider = object.__new__(engine_providers.OpenAIProvider)
    client = _Client([])
    complete = _Response('{"ok": true}', finish_reason="stop")

    assert engine_providers.OpenAIProvider._retry_if_truncated(
        provider, client, "m", [], 1024, complete,
    ) is complete
    assert client.chat.completions.calls == []


def test_text_only_model_refuses_images_with_a_clear_message():
    provider = engine_providers.LlamaCppProvider(gguf_path="model.gguf", vision=False)

    result = provider.analyze("base64")

    assert result["ok"] is False
    assert result["error"] == "vision_not_supported"
    assert "Vision badge" in result["detail"]
    assert engine_providers._format_ai_error(result) == result["detail"]


def test_llamacpp_vision_known_reports_configuration(monkeypatch, tmp_path):
    monkeypatch.setattr(engine, "config", {"model": {"llamacpp": {}}})
    assert engine._llamacpp_vision_known() is None  # external server may still see

    monkeypatch.setattr(engine, "config", {
        "model": {"llamacpp": {"gguf_path": "m.gguf"}},
    })
    assert engine._llamacpp_vision_known() is False

    mmproj = _file(tmp_path / "mm.gguf")
    monkeypatch.setattr(engine, "config", {
        "model": {"llamacpp": {"gguf_path": "m.gguf", "mmproj_path": str(mmproj)}},
    })
    assert engine._llamacpp_vision_known() is True

    monkeypatch.setattr(engine, "config", {
        "model": {"llamacpp": {"gguf_path": "m.gguf", "vision": True}},
    })
    assert engine._llamacpp_vision_known() is True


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
    assert env["active_vision"] is True


def test_environment_reports_a_text_only_active_model(monkeypatch, tmp_path):
    class _Provider:
        def available_models(self):
            return ["qwen2.5vl:7b", "my-text"]

    monkeypatch.setattr(engine, "_llamacpp_server_running", lambda: True)
    monkeypatch.setattr(engine, "get_provider", lambda name: _Provider())
    monkeypatch.setattr(engine, "_resolve_binary_path", lambda name: r"C:\bin\x.exe")
    monkeypatch.setattr(engine, "config", {
        "model": {"llamacpp": {"gguf_path": str(tmp_path / "text.gguf"),
                               "gguf_name": "my-text"}},
    })

    env = engine.check_environment()

    # Other models on the server may be vision-capable, but the ACTIVE one is not.
    assert env["model_available"] is True
    assert env["active_vision"] is False


def test_environment_active_vision_is_unknown_without_a_configured_model(monkeypatch):
    class _Provider:
        def available_models(self):
            return ["whatever"]

    monkeypatch.setattr(engine, "_llamacpp_server_running", lambda: True)
    monkeypatch.setattr(engine, "get_provider", lambda name: _Provider())
    monkeypatch.setattr(engine, "_resolve_binary_path", lambda name: r"C:\bin\x.exe")
    monkeypatch.setattr(engine, "config", {"model": {"llamacpp": {}}})

    assert engine.check_environment()["active_vision"] is None


# ---------------------------------------------------------------------------
# GGUF metadata in the picker (and its cache)
# ---------------------------------------------------------------------------


def test_gguf_model_info_is_cached_until_the_file_changes(monkeypatch, tmp_path):
    import engine_gguf

    model = _write_gguf(tmp_path / "m.gguf", {
        "general.architecture": "testarch",
        "testarch.context_length": 32768,
    })
    reads: list[Path] = []
    real = engine_gguf._read_metadata

    def _counting(path, keep=None):
        reads.append(Path(path))
        return real(path, keep)

    monkeypatch.setattr(engine_gguf, "_read_metadata", _counting)

    first = engine.gguf_model_info(model)
    second = engine.gguf_model_info(model)

    assert first == second == {"architecture": "testarch", "context_length": 32768}
    assert len(reads) == 1  # the second call came from the cache

    # A different size/mtime is a different cache key: read again.
    _write_gguf(model, {
        "general.architecture": "testarch",
        "testarch.context_length": 16384,
        "testarch.block_count": 2,
    })
    assert engine.gguf_model_info(model)["context_length"] == 16384
    assert len(reads) == 2


def test_discover_models_carries_the_gguf_header_facts(monkeypatch, tmp_path):
    models_dir = tmp_path / "models"
    models_dir.mkdir(parents=True)
    _write_gguf(models_dir / "moe.gguf", {
        "general.architecture": "qwen35moe",
        "qwen35moe.expert_count": 256,
        "qwen35moe.expert_used_count": 8,
        "qwen35moe.context_length": 32768,
    })
    monkeypatch.setattr(engine, "config", {
        "model": {"llamacpp": {"model_dir": str(models_dir)}},
    })

    entry = engine.discover_llamacpp_models()[0]

    assert entry["metadata"] == {
        "architecture": "qwen35moe",
        "expert_count": 256,
        "expert_used_count": 8,
        "context_length": 32768,
    }


def test_launcher_asking_for_more_context_than_trained_warns(monkeypatch, tmp_path):
    model = _write_gguf(tmp_path / "m.gguf", {
        "general.architecture": "testarch",
        "testarch.context_length": 32768,
    })
    script = tmp_path / "run.bat"
    script.write_text(
        f'llama-server.exe -m "{model}" --alias big -c 65536\n', encoding="utf-8",
    )
    monkeypatch.setattr(engine, "_llamacpp_install_dirs", lambda: [tmp_path])
    monkeypatch.setattr(engine, "hardware_info", lambda refresh=False: {
        "gpus": [{"name": "Test GPU", "vram_mb": 16384}],
        "vram_total_mb": 16384, "ram_mb": 32768,
    })

    profile = engine.discover_llamacpp_launchers()[0]

    assert profile["metadata"]["context_length"] == 32768
    assert any("64K" in w and "32K" in w for w in profile["warnings"])
    assert "64K" in profile["fit"]["message"]
    assert "32K" in profile["fit"]["message"]


def test_launcher_within_trained_context_has_no_warning(monkeypatch, tmp_path):
    model = _write_gguf(tmp_path / "m.gguf", {
        "general.architecture": "testarch",
        "testarch.context_length": 32768,
    })
    script = tmp_path / "run.bat"
    script.write_text(f'llama-server.exe -m "{model}" -c 16384\n', encoding="utf-8")
    monkeypatch.setattr(engine, "_llamacpp_install_dirs", lambda: [tmp_path])
    monkeypatch.setattr(engine, "hardware_info", lambda refresh=False: {
        "gpus": [], "vram_total_mb": 0, "ram_mb": 16384,
    })

    profile = engine.discover_llamacpp_launchers()[0]

    assert not any("trained for" in w for w in profile["warnings"])
    assert "trained for" not in profile["fit"]["message"]


# ---------------------------------------------------------------------------
# External / remote server reporting
# ---------------------------------------------------------------------------


def test_loopback_url_detection():
    assert engine._is_loopback_url("http://127.0.0.1:8080/v1") is True
    assert engine._is_loopback_url("http://localhost:8080/v1") is True
    assert engine._is_loopback_url("http://[::1]:8080/v1") is True
    assert engine._is_loopback_url("http://192.168.1.20:8080/v1") is False
    assert engine._is_loopback_url("") is False


def test_llamacpp_status_marks_a_remote_server(monkeypatch):
    monkeypatch.setattr(engine, "_llamacpp_server_running", lambda: True)
    monkeypatch.setattr(engine, "_llamacpp_proc", None)
    monkeypatch.setattr(engine, "_llamacpp_base_url", lambda: "http://10.0.0.5:8080/v1")

    status = engine.llamacpp_status()

    assert status["running"] is True
    assert status["owned"] is False
    assert status["local"] is False


def test_installed_models_drops_local_hints_for_a_remote_server(monkeypatch):
    monkeypatch.setattr(engine, "llamacpp_status", lambda: {
        "running": True, "owned": False,
        "base_url": "http://10.0.0.5:8080/v1", "local": False,
    })
    monkeypatch.setattr(engine, "_llamacpp_model_dir", lambda: Path(r"C:\models"))
    monkeypatch.setattr(engine, "_llamacpp_install_dirs", lambda: [])
    monkeypatch.setattr(engine, "discover_llamacpp_models", lambda dirs=None: [{
        "name": "m", "path": r"C:\models\m.gguf", "size_bytes": 1,
        "vision": False, "mmproj": None, "active": False,
        "fit": {"level": "gpu", "message": "local numbers", "speed": ""},
        "metadata": None,
    }])
    monkeypatch.setattr(engine, "discover_llamacpp_launchers", lambda dirs=None: [{
        "id": "p", "name": "p", "source": "s", "model_path": r"C:\models\m.gguf",
        "fit": {"level": "gpu", "message": "local numbers", "speed": ""},
    }])
    monkeypatch.setattr(engine, "hardware_info", lambda refresh=False: {
        "gpus": [{"name": "Local GPU", "vram_mb": 12288}],
        "vram_total_mb": 12288, "ram_mb": 32768,
    })
    monkeypatch.setattr(engine, "find_llamacpp_server", lambda: {
        "found": False, "path": "", "source": "",
    })

    result = models_route.installed_models()

    assert result.server.local is False
    assert result.hardware.vram_total_mb == 0
    assert result.hardware.gpus == []
    assert result.models[0].fit is None
    assert result.profiles[0].fit is None


# ---------------------------------------------------------------------------
# Path helpers: Windows long paths and macOS Unicode normalisation
# ---------------------------------------------------------------------------


def test_extended_path_prefixes_a_long_windows_path(monkeypatch):
    monkeypatch.setattr(engine, "_is_windows", lambda: True)
    long_path = "C:\\media\\" + "a" * 300

    assert engine.extended_path(long_path) == "\\\\?\\" + long_path


def test_extended_path_leaves_short_and_prefixed_windows_paths(monkeypatch):
    monkeypatch.setattr(engine, "_is_windows", lambda: True)
    short = "C:\\media\\clip.mp4"
    already = "\\\\?\\C:\\media\\" + "a" * 300

    assert engine.extended_path(short) == short
    assert engine.extended_path(already) == already


def test_extended_path_maps_unc_shares(monkeypatch):
    monkeypatch.setattr(engine, "_is_windows", lambda: True)
    unc = "\\\\server\\share\\" + "a" * 300

    assert engine.extended_path(unc) == "\\\\?\\UNC\\server\\share\\" + "a" * 300


def test_extended_path_resolves_a_relative_path_first(monkeypatch, tmp_path):
    import os

    monkeypatch.setattr(engine, "_is_windows", lambda: True)
    monkeypatch.chdir(tmp_path)
    relative = "a" * 300

    assert engine.extended_path(relative) == "\\\\?\\" + os.path.abspath(relative)


def test_extended_path_is_a_no_op_off_windows(monkeypatch):
    monkeypatch.setattr(engine, "_is_windows", lambda: False)
    long_path = "C:\\media\\" + "a" * 300

    assert engine.extended_path(long_path) == long_path


def test_path_key_normalises_nfd_on_macos(monkeypatch):
    monkeypatch.setattr(engine, "_is_macos", lambda: True)

    assert engine._path_key("cafe\u0301.gguf") == engine._path_key("caf\u00e9.gguf")


def test_path_key_keeps_nfd_distinct_elsewhere(monkeypatch):
    monkeypatch.setattr(engine, "_is_macos", lambda: False)

    assert engine._path_key("cafe\u0301.gguf") != engine._path_key("caf\u00e9.gguf")
