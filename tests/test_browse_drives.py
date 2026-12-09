"""The folder picker must expose drive roots so users can change volumes."""

from __future__ import annotations

from fastapi.testclient import TestClient

from server.main import app


def test_browse_includes_drives():
    response = TestClient(app).get("/api/browse")
    assert response.status_code == 200
    data = response.json()
    drives = data.get("drives")
    assert isinstance(drives, list)
    assert all(isinstance(drive, str) and drive.endswith(":\\") for drive in drives)


def _make_folder(tmp_path):
    for name in ("alpha", "beta", "gamma"):
        (tmp_path / name).mkdir()
    for name in ("keep.jpg", "other.txt", "notes.md"):
        (tmp_path / name).write_bytes(b"x")
    return tmp_path


def test_browse_limit_reports_totals_and_truncated(tmp_path):
    folder = _make_folder(tmp_path)
    response = TestClient(app).get("/api/browse", params={"path": str(folder), "limit": 2})
    assert response.status_code == 200
    data = response.json()
    assert len(data["folders"]) == 2
    assert len(data["files"]) == 2
    assert data["total_folders"] == 3
    assert data["total_files"] == 3
    assert data["truncated"] is True


def test_browse_without_limit_returns_everything(tmp_path):
    folder = _make_folder(tmp_path)
    response = TestClient(app).get("/api/browse", params={"path": str(folder)})
    data = response.json()
    assert len(data["folders"]) == 3
    assert len(data["files"]) == 3
    assert data["truncated"] is False


def test_browse_offset_pages_per_list(tmp_path):
    folder = _make_folder(tmp_path)
    response = TestClient(app).get(
        "/api/browse", params={"path": str(folder), "limit": 1, "offset": 1}
    )
    data = response.json()
    assert [f["name"] for f in data["folders"]] == ["beta"]
    assert data["total_folders"] == 3
    assert data["truncated"] is True


def test_browse_recursive_q_finds_nested(tmp_path):
    folder = _make_folder(tmp_path)
    nested = folder / "alpha" / "deep"
    nested.mkdir()
    (nested / "needle.jpg").write_bytes(b"x")
    shallow = TestClient(app).get("/api/browse", params={"path": str(folder), "q": "needle"})
    assert shallow.json()["files"] == []
    deep = TestClient(app).get(
        "/api/browse", params={"path": str(folder), "q": "needle", "recursive": "true"}
    )
    assert [f["name"] for f in deep.json()["files"]] == ["needle.jpg"]


def test_browse_q_filters_server_side(tmp_path):
    folder = _make_folder(tmp_path)
    response = TestClient(app).get("/api/browse", params={"path": str(folder), "q": "keep"})
    data = response.json()
    assert [f["name"] for f in data["files"]] == ["keep.jpg"]
    assert data["folders"] == []
    assert data["total_files"] == 1
    assert data["truncated"] is False
