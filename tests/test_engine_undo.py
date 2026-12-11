"""Leaf contract for the extracted undo log / rollback subsystem.

``engine_undo`` must not read engine module globals: the undo directory, the
undo log file and the ExifTool factory are explicit parameters. The engine
facade supplies the *current* globals at call time, so ``reload_config()``
rebinding (and monkeypatching) stays effective.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import engine
import engine_undo


class _FakeExif:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.closed = False

    def execute(self, args: list[str]) -> str:
        self.calls.append(args)
        return ""

    def close(self) -> None:
        self.closed = True


def _undo_paths(tmp_path: Path) -> tuple[Path, Path]:
    undo_dir = tmp_path / "undo"
    return undo_dir, undo_dir / "undo.jsonl"


def _moved_record(tmp_path: Path, *, injected_tags: list[str] | None = None) -> dict:
    orig = tmp_path / "source" / "video.mp4"
    orig.parent.mkdir(parents=True)
    orig.write_bytes(b"\x00" * 64)
    dest = tmp_path / "dest" / "renamed_video.mp4"
    dest.parent.mkdir(parents=True)
    shutil.copy2(str(orig), str(dest))
    orig.unlink()
    return {
        "original_path": str(orig),
        "new_path": str(dest),
        "category": "test",
        "tags": [],
        "injected_tags": injected_tags or [],
    }


def test_leaf_roundtrip_with_explicit_paths(tmp_path: Path) -> None:
    undo_dir, undo_log_file = _undo_paths(tmp_path)
    record = _moved_record(tmp_path, injected_tags=["EXIF:XPTitle"])

    written = engine_undo.log_commit_batch(
        "batch-1", str(tmp_path / "dest"), [record],
        undo_dir=undo_dir, undo_log_file=undo_log_file,
    )
    assert written == undo_log_file
    assert [b["batch_id"] for b in engine_undo.list_undo_batches(undo_log_file=undo_log_file)] == ["batch-1"]

    exif = _FakeExif()
    result = engine_undo.rollback_last_batch(
        undo_dir=undo_dir, undo_log_file=undo_log_file, exif_factory=lambda: exif,
    )
    assert result["ok"] is True
    assert result["restored"] == 1
    assert Path(record["original_path"]).exists()
    assert not Path(record["new_path"]).exists()
    assert engine_undo.list_undo_batches(undo_log_file=undo_log_file) == []
    assert exif.closed is True


def test_leaf_ignores_engine_globals(tmp_path: Path, monkeypatch) -> None:
    """Patched engine globals must not leak into direct leaf calls."""
    undo_dir, undo_log_file = _undo_paths(tmp_path)
    monkeypatch.setattr(engine, "UNDO_DIR", tmp_path / "other")
    monkeypatch.setattr(engine, "UNDO_LOG_FILE", tmp_path / "other" / "undo.jsonl")

    engine_undo.log_commit_batch(
        "leaf", str(tmp_path), [],
        undo_dir=undo_dir, undo_log_file=undo_log_file,
    )

    assert undo_log_file.exists()
    assert not (tmp_path / "other" / "undo.jsonl").exists()


def test_leaf_skips_exif_factory_when_no_tags(tmp_path: Path) -> None:
    undo_dir, undo_log_file = _undo_paths(tmp_path)
    record = _moved_record(tmp_path)

    def _unexpected_factory() -> _FakeExif:
        raise AssertionError("ExifTool must not be constructed without injected tags")

    engine_undo.log_commit_batch(
        "no-exif", str(tmp_path / "dest"), [record],
        undo_dir=undo_dir, undo_log_file=undo_log_file,
    )
    result = engine_undo.rollback_last_batch(
        undo_dir=undo_dir, undo_log_file=undo_log_file, exif_factory=_unexpected_factory,
    )
    assert result["ok"] is True
    assert result["restored"] == 1


def test_leaf_reports_exif_start_failure_without_exception_text(tmp_path: Path) -> None:
    undo_dir, undo_log_file = _undo_paths(tmp_path)
    record = _moved_record(tmp_path, injected_tags=["EXIF:XPTitle"])

    def _broken_factory() -> _FakeExif:
        raise RuntimeError("secret path C:/internal/tool.exe")

    engine_undo.log_commit_batch(
        "broken", str(tmp_path / "dest"), [record],
        undo_dir=undo_dir, undo_log_file=undo_log_file,
    )
    result = engine_undo.rollback_last_batch(
        undo_dir=undo_dir, undo_log_file=undo_log_file, exif_factory=_broken_factory,
    )
    assert result["ok"] is False
    assert result["failed"] == 1
    assert "Could not start ExifTool" in result["errors"][0]
    assert "secret path" not in result["errors"][0]


def test_facade_passes_current_globals(tmp_path: Path, monkeypatch) -> None:
    undo_dir, undo_log_file = _undo_paths(tmp_path)
    monkeypatch.setattr(engine, "UNDO_DIR", undo_dir)
    monkeypatch.setattr(engine, "UNDO_LOG_FILE", undo_log_file)
    exif = _FakeExif()
    monkeypatch.setattr(engine, "ExifToolSession", lambda: exif)

    record = _moved_record(tmp_path, injected_tags=["EXIF:XPTitle"])
    engine.log_commit_batch("facade", str(tmp_path / "dest"), [record])
    assert undo_log_file.exists()
    assert len(engine.list_undo_batches()) == 1

    result = engine.rollback_last_batch()
    assert result["ok"] is True
    assert exif.calls and exif.calls[0][-1] == record["original_path"]
