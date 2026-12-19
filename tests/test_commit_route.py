"""Tests for POST /api/commit destination handling and undo logging."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import engine
from server.main import app


class _FakeExifToolSession:
    def execute(self, _args):
        return ""

    def execute_batch(self, args):
        return ["" for _ in args]

    def close(self):
        pass


@pytest.fixture
def client(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(engine, "ExifToolSession", lambda: _FakeExifToolSession())
    monkeypatch.setattr(engine, "UNDO_DIR", tmp_path / "undo")
    monkeypatch.setattr(engine, "UNDO_LOG_FILE", tmp_path / "undo" / "undo.jsonl")
    return TestClient(app)


def _asset(path: Path, staged_name: str, category: str = "clips") -> dict:
    return {
        "original_name": path.name,
        "original_path": str(path),
        "staged_name": staged_name,
        "category": category,
        "tags": ["tag"],
        "summary": "summary",
    }


def _file(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x00" * 32)
    return path


def test_commit_without_target_renames_in_place(client, tmp_path: Path):
    a_dir = tmp_path / "a"
    b_dir = tmp_path / "b"
    clip = _file(a_dir / "clip.mp4")
    photo = _file(b_dir / "photo.jpg")

    res = client.post(
        "/api/commit",
        json={
            "assets": [_asset(clip, "clip_two"), _asset(photo, "photo_two")],
            "sort_folders": False,
            "skip_metadata": True,
        },
    )

    assert res.status_code == 200
    body = res.json()
    assert body["committed"] == 2
    assert (a_dir / "clip_two.mp4").exists()
    assert (b_dir / "photo_two.jpg").exists()
    assert not clip.exists()
    assert not photo.exists()
    assert not (Path.cwd() / "clip_two.mp4").exists()


def test_commit_without_target_logs_undo_batch(client, tmp_path: Path):
    a_dir = tmp_path / "a"
    clip = _file(a_dir / "clip.mp4")

    client.post(
        "/api/commit",
        json={
            "assets": [_asset(clip, "clip_two")],
            "sort_folders": False,
            "skip_metadata": True,
        },
    )

    batches = engine.list_undo_batches()
    assert len(batches) == 1
    records = batches[0]["records"]
    assert len(records) == 1
    assert records[0]["original_path"] == str(clip)
    assert records[0]["new_path"].endswith("clip_two.mp4")
    assert records[0]["injected_tags"] == []


def test_rollback_restores_in_place_commit(client, tmp_path: Path):
    a_dir = tmp_path / "a"
    clip = _file(a_dir / "clip.mp4")

    client.post(
        "/api/commit",
        json={
            "assets": [_asset(clip, "clip_two")],
            "sort_folders": False,
            "skip_metadata": True,
        },
    )
    assert (a_dir / "clip_two.mp4").exists()

    res = client.post("/api/rollback")

    assert res.status_code == 200
    assert res.json()["ok"] is True
    assert clip.exists()
    assert not (a_dir / "clip_two.mp4").exists()


class _FailBadExifToolSession:
    """ExifTool fake failing only the batch entry for Bad.mp4 (by new name)."""

    def execute(self, _args):
        return ""

    def execute_batch(self, args_list):
        out = []
        for args in args_list:
            path = str(args[-1]) if args else ""
            out.append("Error: simulated metadata failure" if "bad_new" in path else "")
        return out

    def close(self):
        pass


def test_metadata_failed_file_is_logged_and_rollback_restores_both(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(engine, "ExifToolSession", lambda: _FailBadExifToolSession())
    monkeypatch.setattr(engine, "UNDO_DIR", tmp_path / "undo")
    monkeypatch.setattr(engine, "UNDO_LOG_FILE", tmp_path / "undo" / "undo.jsonl")
    client = TestClient(app)
    a_dir = tmp_path / "a"
    good = _file(a_dir / "Good.mp4")
    bad = _file(a_dir / "Bad.mp4")

    res = client.post(
        "/api/commit",
        json={
            "assets": [_asset(good, "good_new"), _asset(bad, "bad_new")],
            "sort_folders": False,
        },
    )
    assert res.status_code == 200
    body = res.json()
    # Structured per-file truth alongside legacy results strings.
    assert body["committed"] == 1
    assert body["moved_metadata_failed"] == 1
    statuses = {a["status"] for a in body["assets"]}
    assert statuses == {"committed", "moved_metadata_failed"}
    assert body.get("batch_id")
    # Both files moved; both must be in the undo log.
    assert (a_dir / "good_new.mp4").exists()
    assert (a_dir / "bad_new.mp4").exists()
    batches = engine.list_undo_batches()
    assert len(batches[0]["records"]) == 2

    rb = client.post("/api/rollback", json={"batch_id": body["batch_id"]})
    assert rb.json()["ok"] is True
    assert rb.json()["restored"] == 2
    assert good.exists() and bad.exists()
    assert not (a_dir / "good_new.mp4").exists()
    assert not (a_dir / "bad_new.mp4").exists()


def test_rollback_does_not_overwrite_recreated_original(client, tmp_path: Path):
    a_dir = tmp_path / "a"
    clip = _file(a_dir / "clip.mp4")
    clip.write_bytes(b"original")
    client.post(
        "/api/commit",
        json={"assets": [_asset(clip, "clip_two")], "sort_folders": False, "skip_metadata": True},
    )
    clip.write_bytes(b"sentinel-recreated")
    res = client.post("/api/rollback")
    assert res.status_code == 200
    assert clip.read_bytes() == b"sentinel-recreated"  # never overwritten
    restored_elsewhere = [p for p in a_dir.iterdir() if p.name.startswith("clip_1")]
    assert restored_elsewhere and restored_elsewhere[0].read_bytes() == b"original"


def test_partial_rollback_retry_clears_batch(client, tmp_path: Path):
    a_dir = tmp_path / "a"
    one = _file(a_dir / "one.mp4")
    two = _file(a_dir / "two.mp4")
    client.post(
        "/api/commit",
        json={
            "assets": [_asset(one, "one_new"), _asset(two, "two_new")],
            "sort_folders": False,
            "skip_metadata": True,
        },
    )
    (a_dir / "two_new.mp4").unlink()
    first = client.post("/api/rollback").json()
    assert first["ok"] is False and first["restored"] == 1 and first["failed"] == 1
    # Recreate the missing committed file at its new path and retry.
    (a_dir / "two_new.mp4").write_bytes(b"\x00" * 32)
    second = client.post("/api/rollback").json()
    assert second["ok"] is True and second["failed"] == 0
    assert one.exists() and two.exists()
    third = client.post("/api/rollback").json()
    assert third["ok"] is False  # batch consumed, clear message path


def test_pathless_row_is_per_row_error_not_500(client, tmp_path: Path):
    a_dir = tmp_path / "a"
    clip = _file(a_dir / "clip.mp4")
    res = client.post(
        "/api/commit",
        json={
            "assets": [
                _asset(clip, "clip_two"),
                {"original_name": "ghost.mp4", "original_path": "", "staged_name": "ghost_new",
                 "category": "clips", "tags": []},
            ],
            "sort_folders": False,
            "skip_metadata": True,
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["committed"] == 1
    assert body["assets"][1]["status"] == "failed"
    assert (a_dir / "clip_two.mp4").exists()


def test_commit_status_reflected_in_staging(client, tmp_path: Path):
    from server import deps

    previous = list(deps.ACTIVE_STAGING)
    try:
        a_dir = tmp_path / "a"
        clip = _file(a_dir / "clip.mp4")
        asset = _asset(clip, "clip_two")
        assert client.put("/api/staging", json=[asset]).status_code == 200
        res = client.post(
            "/api/commit",
            json={"assets": [asset], "sort_folders": False, "skip_metadata": True},
        )
        assert res.status_code == 200
        staged = client.get("/api/staging").json()["assets"]
        assert staged[0]["commit_status"] == "committed"
    finally:
        deps.set_active_staging(previous)


def test_concurrent_commit_rejected(client, tmp_path: Path):
    from server import deps

    a_dir = tmp_path / "a"
    clip = _file(a_dir / "clip.mp4")
    deps.set_commit_running(True)
    try:
        res = client.post(
            "/api/commit",
            json={"assets": [_asset(clip, "clip_two")], "sort_folders": False, "skip_metadata": True},
        )
        assert res.status_code == 409
        assert clip.exists()  # untouched
    finally:
        deps.set_commit_running(False)


def test_commit_preview_predicts_collisions_and_missing(client, tmp_path: Path):
    a_dir = tmp_path / "a"
    clip = _file(a_dir / "clip one.mp4")
    dupe = _file(a_dir / "clip two.mp4")
    _file(a_dir / "renamed.mp4")  # pre-existing collision at destination
    missing = {"original_name": "ghost.mp4", "original_path": str(a_dir / "ghost.mp4"),
               "staged_name": "ghost_new", "category": "clips", "tags": []}
    res = client.post(
        "/api/commit/preview",
        json={
            "assets": [_asset(clip, "renamed"), _asset(dupe, "renamed"), missing],
            "sort_folders": False,
        },
    )
    assert res.status_code == 200
    body = res.json()
    dests = [a["destination"] for a in body["assets"]]
    assert dests[0].endswith("renamed_1.mp4")  # renamed.mp4 exists on disk
    assert dests[1].endswith("renamed_2.mp4")  # intra-batch allocation
    assert body["assets"][2]["status"] == "missing_source"
    assert body["counts"] == {
        "ready": 2,
        "already_committed": 0,
        "missing_source": 1,
        "invalid": 0,
        "source_changed": 0,
    }
    # Preview must not move anything.
    assert clip.exists() and dupe.exists()


def test_second_commit_skips_already_committed(client, tmp_path: Path):
    from server import deps

    previous = list(deps.ACTIVE_STAGING)
    try:
        a_dir = tmp_path / "a"
        clip = _file(a_dir / "clip.mp4")
        asset = _asset(clip, "clip_two")
        assert client.put("/api/staging", json=[asset]).status_code == 200
        first = client.post(
            "/api/commit",
            json={"assets": [asset], "sort_folders": False, "skip_metadata": True},
        )
        assert first.json()["committed"] == 1
        rows = client.get("/api/staging").json()["assets"]
        second = client.post(
            "/api/commit",
            json={"assets": rows, "sort_folders": False, "skip_metadata": True},
        )
        body = second.json()
        assert body["committed"] == 0
        assert body["already_committed"] == 1
        assert body["assets"][0]["status"] == "already_committed"
        assert (a_dir / "clip_two.mp4").exists()
    finally:
        deps.set_active_staging(previous)


def test_preview_flags_source_changed_since_analysis(client, tmp_path: Path):
    a_dir = tmp_path / "a"
    clip = _file(a_dir / "clip.mp4")
    fresh = _asset(clip, "clip_two")
    fresh["source_mtime"] = clip.stat().st_mtime
    stale = _asset(clip, "clip_two")
    stale["source_mtime"] = clip.stat().st_mtime - 3600
    res = client.post(
        "/api/commit/preview",
        json={"assets": [fresh, stale], "sort_folders": False},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["assets"][0]["status"] == "ready"
    assert body["assets"][1]["status"] == "source_changed"
    assert body["counts"]["source_changed"] == 1


def test_rollback_batches_lists_commits(client, tmp_path: Path):
    a_dir = tmp_path / "a"
    clip = _file(a_dir / "clip.mp4")
    client.post(
        "/api/commit",
        json={"assets": [_asset(clip, "clip_two")], "sort_folders": False, "skip_metadata": True},
    )
    res = client.get("/api/rollback/batches")
    assert res.status_code == 200
    batches = res.json()["batches"]
    assert len(batches) == 1
    assert batches[0]["count"] == 1
    assert batches[0]["batch_id"]


def test_commit_response_keeps_counts_and_assets(client, tmp_path: Path):
    """The response model must not silently drop the structured fields."""
    clip = _file(tmp_path / "a" / "clip.mp4")
    res = client.post(
        "/api/commit",
        json={
            "assets": [_asset(clip, "clip_two")],
            "sort_folders": False,
            "skip_metadata": True,
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert set(body) == {
        "committed",
        "moved_metadata_failed",
        "already_committed",
        "failed",
        "batch_id",
        "results",
        "assets",
    }
    assert body["committed"] == 1
    assert len(body["assets"]) == 1
    assert set(body["assets"][0]) == {"status", "new_path", "error"}
    assert body["assets"][0]["status"] == "committed"
    assert body["assets"][0]["new_path"]


def test_commit_preview_response_keeps_counts_and_entries(client, tmp_path: Path):
    clip = _file(tmp_path / "a" / "clip.mp4")
    body = client.post(
        "/api/commit/preview",
        json={"assets": [_asset(clip, "clip_two")], "sort_folders": False},
    ).json()
    assert set(body) == {"assets", "counts", "total"}
    assert set(body["counts"]) == {
        "ready",
        "already_committed",
        "missing_source",
        "invalid",
        "source_changed",
    }
    assert set(body["assets"][0]) == {
        "original_name",
        "original_path",
        "staged_name",
        "category",
        "destination",
        "status",
        "error",
    }


def test_rollback_response_keeps_contract_keys(client):
    body = client.post("/api/rollback").json()
    assert set(body) == {
        "ok",
        "restored",
        "failed",
        "errors",
        "batch_id",
        "restored_paths",
    }
    assert body["restored_paths"] == []


def test_rollback_batches_response_shape(client, tmp_path: Path):
    clip = _file(tmp_path / "a" / "clip.mp4")
    client.post(
        "/api/commit",
        json={
            "assets": [_asset(clip, "clip_two")],
            "sort_folders": False,
            "skip_metadata": True,
        },
    )
    body = client.get("/api/rollback/batches").json()
    assert set(body) == {"batches"}
    assert set(body["batches"][0]) == {"batch_id", "timestamp", "target_dir", "count"}


def test_commit_with_explicit_target_dir(client, tmp_path: Path):
    a_dir = tmp_path / "a"
    out_dir = tmp_path / "out"
    clip = _file(a_dir / "clip.mp4")

    res = client.post(
        "/api/commit",
        json={
            "assets": [_asset(clip, "clip_two", category="drone")],
            "target_dir": str(out_dir),
            "sort_folders": True,
            "skip_metadata": True,
        },
    )

    assert res.status_code == 200
    assert (out_dir / "drone" / "clip_two.mp4").exists()
    assert not clip.exists()


def test_rollback_errors_hide_raw_exception_text(client, tmp_path: Path, monkeypatch):
    """The rollback result is API-visible: exception detail must stay in the log."""
    a_dir = tmp_path / "a"
    clip = _file(a_dir / "clip.mp4")
    assert client.post(
        "/api/commit",
        json={"assets": [_asset(clip, "clip_two")], "sort_folders": False, "skip_metadata": True},
    ).json()["committed"] == 1

    def boom(*_args, **_kwargs):
        raise RuntimeError("SECRET internal detail")

    monkeypatch.setattr(engine.shutil, "move", boom)
    res = client.post("/api/rollback")
    body = res.json()
    assert body["ok"] is False
    assert body["failed"] == 1
    joined = " ".join(body["errors"])
    assert "RuntimeError" in joined
    assert "SECRET" not in joined


def test_commit_after_preview_race_lands_suffixed(client, tmp_path: Path):
    """A file created between preview and commit must not be overwritten."""
    a_dir = tmp_path / "a"
    clip = _file(a_dir / "clip.mp4")
    preview = client.post(
        "/api/commit/preview",
        json={"assets": [_asset(clip, "clip_two")], "sort_folders": False},
    )
    dest = Path(preview.json()["assets"][0]["destination"])
    _file(dest)  # another process takes the predicted name after the preview

    res = client.post(
        "/api/commit",
        json={
            "assets": [_asset(clip, "clip_two")],
            "sort_folders": False,
            "skip_metadata": True,
        },
    )

    body = res.json()
    assert body["committed"] == 1
    new_path = Path(body["assets"][0]["new_path"])
    assert new_path != dest
    assert new_path.name.startswith("clip_two")
    # The unrelated file that won the race is untouched.
    assert dest.read_bytes() == b"\x00" * 32
    assert not clip.exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows share-lock semantics")
def test_locked_source_file_fails_cleanly_and_retry_succeeds(client, tmp_path: Path):
    """A file open in another app (no FILE_SHARE_DELETE) must fail per row,
    leave no stray copy behind, and succeed once released."""
    a_dir = tmp_path / "a"
    clip = _file(a_dir / "clip.mp4")

    with open(clip, "rb"):
        res = client.post(
            "/api/commit",
            json={
                "assets": [_asset(clip, "clip_two")],
                "sort_folders": False,
                "skip_metadata": True,
            },
        )
        body = res.json()
        assert body["committed"] == 0
        assert body["failed"] == 1
        assert body["assets"][0]["status"] == "failed"
        assert body["assets"][0]["error"]
        assert clip.exists()
        # No half-moved copy may be left at the destination.
        assert not (a_dir / "clip_two.mp4").exists()

    retry = client.post(
        "/api/commit",
        json={
            "assets": [_asset(clip, "clip_two")],
            "sort_folders": False,
            "skip_metadata": True,
        },
    )
    assert retry.json()["committed"] == 1
    assert (a_dir / "clip_two.mp4").exists()
    assert not clip.exists()


def test_cross_drive_commit_moves_file(client, tmp_path: Path):
    """Copy+delete across volumes (shutil.move path) still commits and undoes."""
    import tempfile

    other = Path(tempfile.gettempdir())
    if other.drive.lower() == tmp_path.drive.lower():
        pytest.skip("needs two drives; temp and tmp_path share one here")
    a_dir = tmp_path / "a"
    clip = _file(a_dir / "clip.mp4")
    out_dir = Path(tempfile.mkdtemp(prefix="amr-crossdrive-", dir=other))
    try:
        res = client.post(
            "/api/commit",
            json={
                "assets": [_asset(clip, "clip_two")],
                "target_dir": str(out_dir),
                "sort_folders": False,
                "skip_metadata": True,
            },
        )
        body = res.json()
        assert body["committed"] == 1
        moved = Path(body["assets"][0]["new_path"])
        assert moved.exists() and moved.drive.lower() != tmp_path.drive.lower()
        assert not clip.exists()

        rollback = client.post("/api/rollback")
        assert rollback.status_code == 200
        assert clip.exists()
        assert not moved.exists()
    finally:
        import shutil

        shutil.rmtree(out_dir, ignore_errors=True)


def test_commit_moves_with_extended_paths_but_reports_the_normal_path(tmp_path: Path, monkeypatch):
    """Windows long paths get the \\\\?\\ prefix for the move only, never the result."""
    monkeypatch.setattr(engine, "_is_windows", lambda: True)
    old = tmp_path / ("s" * 220 + ".mp4")
    calls: list[tuple[str, str]] = []
    monkeypatch.setattr(engine.os, "rename", lambda src, dst: calls.append((src, dst)))

    asset = _asset(old, "n" * 220)
    asset["original_path"] = old
    result = engine.execute_commit(asset, tmp_path, False, None, skip_metadata=True)

    assert calls
    source, destination = calls[0]
    assert source.startswith("\\\\?\\")
    assert destination.startswith("\\\\?\\")
    # The staged/reported path stays ordinary (no prefix in the UI or log).
    assert not str(result).startswith("\\\\?\\")
