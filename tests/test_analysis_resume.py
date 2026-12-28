"""The analysis run journal and the resume API.

A backend crash mid-batch leaves a "running" journal on disk; the next start
can read it back (GET /api/analysis/resume) and resume the unprocessed tail
through the normal run flow. Graceful terminal outcomes clear it.
"""

from __future__ import annotations

import json
import os
import time

from fastapi.testclient import TestClient

import engine
from server import deps
from server.main import app
from server.routes import analysis as analysis_route

_OK = {
    "ok": True,
    "data": {
        "new_filename": "cat_photo",
        "tags": ["cat"],
        "suggested_category": "pets",
        "overall_visual_summary": "a cat",
        "topic": "animals",
        "description": "a cat photo",
    },
}


def _make_file(tmp_path, name: str, payload: bytes = b"data"):
    path = tmp_path / name
    path.write_bytes(payload)
    return path


def _drain(ws, limit: int = 20) -> list[dict]:
    events = []
    for _ in range(limit):
        event = ws.receive_json()
        events.append(event)
        if event.get("type") in ("complete", "cancelled", "error"):
            break
    return events


def _patch_engine(monkeypatch, tmp_path, analyze=None):
    monkeypatch.setattr(deps, "DRAFT_FILE", tmp_path / "staging-draft.json")
    monkeypatch.setattr(engine, "_llamacpp_server_running", lambda: True)
    monkeypatch.setattr(engine, "save_config", lambda: None)
    monkeypatch.setattr(analysis_route, "_extract", lambda path, kind, notices=None: "payload")
    monkeypatch.setattr(engine, "analyze_asset_with_ai", analyze or (lambda payload, **kw: _OK))


def test_journal_is_written_updated_and_cleared(tmp_path):
    first = _make_file(tmp_path, "first.jpg")
    second = _make_file(tmp_path, "second.jpg")

    deps.start_run_journal("run-1", [str(first), str(second)])
    journal = deps.read_run_journal()
    assert journal["run_id"] == "run-1"
    assert journal["status"] == "running"
    assert journal["processed"] == 0
    assert [entry["path"] for entry in journal["files"]] == [str(first), str(second)]
    assert journal["files"][0]["size"] == first.stat().st_size

    deps.update_run_journal(processed=1)
    assert deps.read_run_journal()["processed"] == 1

    deps.clear_run_journal()
    assert deps.read_run_journal() is None
    assert not deps.RUN_JOURNAL_FILE.exists()


def test_resume_summary_lists_remaining_and_changed(tmp_path):
    a = _make_file(tmp_path, "a.jpg")
    b = _make_file(tmp_path, "b.jpg")
    c = _make_file(tmp_path, "c.jpg")
    deps.start_run_journal("run-2", [str(a), str(b), str(c)])
    deps.update_run_journal(processed=1)
    # b grew, c was touched: both differ from the journal's snapshot.
    b.write_bytes(b"a much longer payload")
    future = time.time() + 60
    os.utime(c, (future, future))

    body = TestClient(app).get("/api/analysis/resume").json()
    assert body["run_id"] == "run-2"
    assert body["total"] == 3
    assert body["processed"] == 1
    assert body["remaining"] == [str(b), str(c)]
    assert set(body["changed"]) == {str(b), str(c)}
    assert body["started_at"]


def test_a_missing_file_counts_as_changed(tmp_path):
    gone = tmp_path / "gone.jpg"
    gone.write_bytes(b"x")
    deps.start_run_journal("run-3", [str(gone)])
    gone.unlink()

    changed = TestClient(app).get("/api/analysis/resume").json()["changed"]
    assert changed == [str(gone)]


def test_discard_removes_the_journal(tmp_path):
    a = _make_file(tmp_path, "a.jpg")
    deps.start_run_journal("run-4", [str(a)])
    client = TestClient(app)

    assert client.post("/api/analysis/resume/discard").json() == {"discarded": True}
    assert deps.read_run_journal() is None
    assert client.get("/api/analysis/resume").json() is None


def test_a_running_run_is_never_offered_for_resume(tmp_path):
    a = _make_file(tmp_path, "a.jpg")
    deps.start_run_journal("run-5", [str(a)])
    deps.set_analysis_running(True)
    try:
        client = TestClient(app)
        assert client.get("/api/analysis/resume").json() is None
        assert client.post("/api/analysis/resume/discard").status_code == 409
    finally:
        deps.set_analysis_running(False)


def test_corrupt_journal_reads_as_none(tmp_path):
    deps.RUN_JOURNAL_FILE.parent.mkdir(parents=True, exist_ok=True)
    deps.RUN_JOURNAL_FILE.write_text("{definitely not json", encoding="utf-8")

    assert deps.read_run_journal() is None
    assert TestClient(app).get("/api/analysis/resume").json() is None


def test_journal_advances_per_asset_and_a_completed_run_leaves_nothing(monkeypatch, tmp_path):
    snapshots: list[int | None] = []

    def fake_analyze(payload, **kwargs):
        journal = deps.read_run_journal()
        snapshots.append(journal["processed"] if journal else None)
        return _OK

    _patch_engine(monkeypatch, tmp_path, analyze=fake_analyze)
    first = _make_file(tmp_path, "first.jpg", b"\xff\xd8one")
    second = _make_file(tmp_path, "second.jpg", b"\xff\xd8two")

    client = TestClient(app)
    with client.websocket_connect("/api/analyze/stream") as ws:
        ws.send_json({"files": [str(first), str(second)], "profile": None, "settings": {}})
        events = _drain(ws)

    assert events[-1]["type"] == "complete"
    # Written before the first asset (0 done) and advanced after each one.
    assert snapshots == [0, 1]
    assert deps.read_run_journal() is None
    assert client.get("/api/analysis/resume").json() is None


def _isolated_journal(monkeypatch, tmp_path):
    """Point both journal halves at tmp_path so a test owns them."""
    monkeypatch.setattr(deps, "RUN_JOURNAL_FILE", tmp_path / "analysis-run.json")
    monkeypatch.setattr(deps, "RUN_JOURNAL_STATE_FILE", tmp_path / "analysis-run.state.json")


def test_per_asset_update_keeps_the_remaining_list_correct(monkeypatch, tmp_path):
    _isolated_journal(monkeypatch, tmp_path)
    files = [_make_file(tmp_path, f"{i}.jpg") for i in range(4)]
    paths = [str(p) for p in files]
    deps.start_run_journal("run-split", paths)
    # The file list is written once and never touched again by progress.
    header_after_start = deps.RUN_JOURNAL_FILE.read_bytes()

    for index in range(1, 4):
        deps.update_run_journal(processed=index)
        assert deps.RUN_JOURNAL_FILE.read_bytes() == header_after_start

    body = TestClient(app).get("/api/analysis/resume").json()
    assert body["processed"] == 3
    assert body["remaining"] == paths[3:]
    assert deps.read_run_journal()["status"] == "running"

    deps.update_run_journal(status="stopped")
    assert deps.read_run_journal()["status"] == "stopped"


def test_legacy_single_file_journal_still_resumes(monkeypatch, tmp_path):
    _isolated_journal(monkeypatch, tmp_path)
    files = [_make_file(tmp_path, f"{i}.jpg") for i in range(3)]
    legacy = {
        "version": 1,
        "run_id": "legacy-run",
        "started_at": "2026-01-01T00:00:00+00:00",
        "status": "running",
        "total": 3,
        "processed": 1,
        "files": [
            {"path": str(p), "size": p.stat().st_size, "mtime": p.stat().st_mtime}
            for p in files
        ],
    }
    deps.RUN_JOURNAL_FILE.write_text(json.dumps(legacy), encoding="utf-8")
    assert not deps.RUN_JOURNAL_STATE_FILE.exists()

    body = TestClient(app).get("/api/analysis/resume").json()
    assert body["run_id"] == "legacy-run"
    assert body["processed"] == 1
    assert body["remaining"] == [str(p) for p in files[1:]]


def test_discard_removes_both_journal_parts(monkeypatch, tmp_path):
    _isolated_journal(monkeypatch, tmp_path)
    deps.start_run_journal("run-discard", [str(_make_file(tmp_path, "a.jpg"))])
    deps.update_run_journal(processed=1)
    assert deps.RUN_JOURNAL_FILE.exists()
    assert deps.RUN_JOURNAL_STATE_FILE.exists()

    assert TestClient(app).post("/api/analysis/resume/discard").json() == {"discarded": True}
    assert not deps.RUN_JOURNAL_FILE.exists()
    assert not deps.RUN_JOURNAL_STATE_FILE.exists()
    assert deps.read_run_journal() is None


def test_corrupt_state_reads_as_none(monkeypatch, tmp_path):
    _isolated_journal(monkeypatch, tmp_path)
    deps.start_run_journal("run-corrupt", [str(_make_file(tmp_path, "a.jpg"))])
    deps.RUN_JOURNAL_STATE_FILE.write_text("{not json", encoding="utf-8")

    assert deps.read_run_journal() is None
    assert TestClient(app).get("/api/analysis/resume").json() is None
