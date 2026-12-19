"""Tests for scripts/model_matrix.py.

The script is loaded from its path (``scripts/`` is not a package), the same
way it would run, without ever loading a model.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "model_matrix.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("model_matrix", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["model_matrix"] = module
    spec.loader.exec_module(module)
    return module


model_matrix = _load_script()


# ---------------------------------------------------------------------------
# Input selection
# ---------------------------------------------------------------------------

def test_expand_paths_splits_commas():
    paths = model_matrix.expand_paths(["a.png,b.mp4", ' "c.txt" '])
    assert [p.name for p in paths] == ["a.png", "b.mp4", "c.txt"]


def test_collect_files_filters_kind_and_limit(tmp_path):
    for name in ("a.png", "b.mp4", "c.txt", "d.pdf", "e.xyz"):
        (tmp_path / name).write_bytes(b"x")

    everything = model_matrix.collect_files([tmp_path])
    assert [p.name for p in everything] == ["a.png", "b.mp4", "c.txt", "d.pdf"]

    vision = model_matrix.collect_files([tmp_path], kind="vision")
    assert [p.name for p in vision] == ["a.png", "b.mp4"]

    documents = model_matrix.collect_files([tmp_path], kind="document")
    assert [p.name for p in documents] == ["c.txt", "d.pdf"]

    limited = model_matrix.collect_files([tmp_path], limit=2)
    assert [p.name for p in limited] == ["a.png", "b.mp4"]

    # A single file input is accepted too.
    assert model_matrix.collect_files([tmp_path / "c.txt"]) == [tmp_path / "c.txt"]


# ---------------------------------------------------------------------------
# Profile matching
# ---------------------------------------------------------------------------

def test_match_profile_is_case_insensitive():
    profiles = [
        {"name": "Qwen3-VL 8B", "available": True},
        {"name": "Other Model", "available": True},
    ]
    assert model_matrix.match_profile(profiles, "qWeN3-vl") is profiles[0]


def test_match_profile_reports_available_names():
    profiles = [
        {"name": "Qwen3-VL 8B", "available": True},
        {"name": "Other Model", "available": True},
    ]
    with pytest.raises(model_matrix.ProfileError) as excinfo:
        model_matrix.match_profile(profiles, "missing")
    message = str(excinfo.value)
    assert "Qwen3-VL 8B" in message
    assert "Other Model" in message


def test_match_profile_rejects_unavailable():
    profiles = [{"name": "Gone Model", "available": False}]
    with pytest.raises(model_matrix.ProfileError, match="unavailable"):
        model_matrix.match_profile(profiles, "gone")


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

def test_build_report_rows_and_totals():
    rows = [
        {
            "path": r"C:\media\a.png", "name": "a.png", "kind": "image",
            "prep_seconds": 0.5, "ai_seconds": 2.0, "error": None,
        },
        {
            "path": r"C:\media\b.mp4", "name": "b.mp4", "kind": "video",
            "prep_seconds": 1.5, "ai_seconds": 0.0, "error": "ffmpeg failed",
        },
    ]
    staging = [{
        "original_path": r"C:\media\a.png",
        "staged_name": "forest_path",
        "category": "landscapes_broll",
        "tags": ["forest"],
        "summary": "A path in the forest.",
        "profile": "cinematography",
    }]

    report = model_matrix.build_report(
        {"id": "abc", "name": "Qwen3-VL 8B", "ctx": 8192},
        {"state": "done", "message": "loaded", "seconds": 12.5},
        rows,
        staging,
        run_seconds=30.0,
    )

    assert report["profile"]["name"] == "Qwen3-VL 8B"
    assert report["activation"]["seconds"] == 12.5
    first, second = report["assets"]
    assert first["staged_name"] == "forest_path"
    assert first["tags"] == ["forest"]
    assert first["profile"] == "cinematography"
    assert second["staged_name"] is None
    assert second["error"] == "ffmpeg failed"
    assert report["totals"] == {
        "assets": 2,
        "ok": 1,
        "failed": 1,
        "prep_seconds": 2.0,
        "ai_seconds": 2.0,
        "run_seconds": 30.0,
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def test_dry_run_subprocess_writes_no_report(tmp_path):
    # A data dir with one fake launcher is all dry-run needs: it never loads
    # the model, so the GGUF only has to exist for the profile to be available.
    data = tmp_path / "data"
    models = data / "models"
    models.mkdir(parents=True)
    (models / "matrix-test-model.gguf").write_bytes(b"GGUF")
    (models / "matrix-test-launcher.bat").write_text(
        "@echo off\nllama-server.exe -m matrix-test-model.gguf -c 2048\n",
        encoding="utf-8",
    )
    media = tmp_path / "media"
    media.mkdir()
    (media / "clip.png").write_bytes(b"x")
    (media / "notes.txt").write_text("hello", encoding="utf-8")
    out = tmp_path / "report.json"

    result = subprocess.run(
        [
            sys.executable, str(SCRIPT), "--dry-run",
            "--match", "MATRIX-TEST",
            "--path", str(media),
            "--data-dir", str(data),
            "--out", str(out),
        ],
        capture_output=True,
        text=True,
        cwd=ROOT,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert not out.exists()
    assert "matrix-test-model" in result.stdout
    assert "clip.png" in result.stdout
    assert "notes.txt" in result.stdout
