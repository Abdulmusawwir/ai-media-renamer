import copy
import json

from fastapi.testclient import TestClient

from engine import ALLOWED_CATEGORIES, export_staging_csv, export_staging_json, import_staging_csv
from server import deps
from server.main import app
from server.routes import sessions as sessions_routes

SAMPLE_ASSETS = [
    {
        "original_name": "video_001.mp4",
        "staged_name": "golden_hour_aerial_coastline",
        "category": "aerial_drone",
        "tags": ["golden_hour", "coastline", "aerial"],
        "summary": "Aerial drone footage of a coastline at golden hour.",
    },
    {
        "original_name": "photo_002.jpg",
        "staged_name": "mosque_courtyard_fountain",
        "category": "architectural",
        "tags": ["mosque", "courtyard", "fountain"],
        "summary": "Interior courtyard of a mosque with a central fountain.",
    },
]


class TestExportStagingCsv:
    def test_returns_string(self):
        result = export_staging_csv(SAMPLE_ASSETS)
        assert isinstance(result, str)

    def test_contains_column_headers(self):
        result = export_staging_csv(SAMPLE_ASSETS)
        assert "original_name" in result
        assert "proposed_filename" in result
        assert "category" in result
        assert "tags" in result
        assert "summary" in result

    def test_contains_asset_data(self):
        result = export_staging_csv(SAMPLE_ASSETS)
        assert "video_001.mp4" in result
        assert "golden_hour_aerial_coastline" in result
        assert "aerial_drone" in result
        assert "golden_hour, coastline, aerial" in result

    def test_includes_original_path_column(self):
        assets = [{**SAMPLE_ASSETS[0], "original_path": "D:\\media\\video_001.mp4"}]
        result = export_staging_csv(assets)
        assert "original_path" in result.split("\n")[0]
        assert "video_001.mp4" in result

    def test_empty_list_returns_headers_only(self):
        result = export_staging_csv([])
        lines = result.strip().split("\n")
        assert len(lines) == 1
        assert "original_name" in lines[0]


class TestExportStagingJson:
    def test_returns_string(self):
        result = export_staging_json(SAMPLE_ASSETS)
        assert isinstance(result, str)

    def test_valid_json(self):
        result = export_staging_json(SAMPLE_ASSETS)
        parsed = json.loads(result)
        assert isinstance(parsed, list)
        assert len(parsed) == 2

    def test_contains_expected_keys(self):
        result = export_staging_json(SAMPLE_ASSETS)
        parsed = json.loads(result)
        for item in parsed:
            assert "original_name" in item
            assert "proposed_filename" in item
            assert "category" in item
            assert "tags" in item
            assert "summary" in item

    def test_empty_list_returns_empty_array(self):
        result = export_staging_json([])
        assert result == "[]"


class TestImportStagingCsv:
    def test_parses_valid_csv(self):
        csv_data = (
            "original_name,proposed_filename,category,tags,summary\n"
            'pic.png,desert_sunset,landscapes_broll,"sunset, desert",warm colors\n'
        )
        assets, warnings = import_staging_csv(csv_data, ALLOWED_CATEGORIES)
        assert len(assets) == 1
        assert assets[0]["original_name"] == "pic.png"
        assert assets[0]["staged_name"] == "desert_sunset"
        assert assets[0]["category"] == "landscapes_broll"
        assert assets[0]["tags"] == ["sunset", "desert"]
        assert len(warnings) == 0

    def test_invalid_category_falls_back(self):
        csv_data = "original_name,proposed_filename,category,tags,summary\npic.png,foobar,bogus_category,test,desc\n"
        assets, warnings = import_staging_csv(csv_data, ALLOWED_CATEGORIES)
        assert assets[0]["category"] == "uncategorized"
        assert len(warnings) == 1
        assert "unknown category" in warnings[0]

    def test_empty_csv_returns_empty(self):
        csv_data = "original_name,proposed_filename,category,tags,summary\n"
        assets, warnings = import_staging_csv(csv_data, ALLOWED_CATEGORIES)
        assert len(assets) == 0
        assert len(warnings) == 0

    def test_multiple_tags_parsed(self):
        csv_data = (
            "original_name,proposed_filename,category,tags,summary\n"
            'f.mov,clip,landscapes_broll,"tag1, tag2, tag3",desc\n'
        )
        assets, _ = import_staging_csv(csv_data, ALLOWED_CATEGORIES)
        assert assets[0]["tags"] == ["tag1", "tag2", "tag3"]

    def test_empty_category_becomes_uncategorized(self):
        csv_data = "original_name,proposed_filename,category,tags,summary\nf.mov,clip,,tag1,desc\n"
        assets, warnings = import_staging_csv(csv_data, ALLOWED_CATEGORIES)
        assert assets[0]["category"] == "uncategorized"

    def test_original_path_preserved_when_column_present(self):
        csv_data = (
            "original_name,proposed_filename,category,tags,summary,original_path\n"
            "clip.mp4,desert_sunset,landscapes_broll,t1,desc,D:\\a\\clip.mp4\n"
        )
        assets, _ = import_staging_csv(csv_data, ALLOWED_CATEGORIES)
        assert assets[0]["original_path"] == "D:\\a\\clip.mp4"

    def test_original_path_defaults_empty_for_legacy_csv(self):
        csv_data = (
            "original_name,proposed_filename,category,tags,summary\n"
            "clip.mp4,desert_sunset,landscapes_broll,t1,desc\n"
        )
        assets, _ = import_staging_csv(csv_data, ALLOWED_CATEGORIES)
        assert assets[0]["original_path"] == ""

    def test_garbage_header_yields_no_assets_and_warning(self):
        assets, warnings = import_staging_csv("not,a,valid\n1,2,3\n", ALLOWED_CATEGORIES)
        assert assets == []
        assert any("header" in w.lower() for w in warnings)

    def test_blank_original_name_rows_are_skipped_with_warning(self):
        csv_data = (
            "original_name,proposed_filename,category,tags,summary\n"
            ",blank_name,landscapes_broll,t,desc\n"
            "real.mp4,real_one,landscapes_broll,t,desc\n"
        )
        assets, warnings = import_staging_csv(csv_data, ALLOWED_CATEGORIES)
        assert [a["original_name"] for a in assets] == ["real.mp4"]
        assert any("original_name" in w for w in warnings)

    def test_case_insensitive_category_normalization(self):
        csv_data = "original_name,proposed_filename,category,tags,summary\nf.mov,clip,Aerial_Drone,test,desc\n"
        assets, _ = import_staging_csv(csv_data, ALLOWED_CATEGORIES)
        assert assets[0]["category"] == "aerial_drone"


class TestCsvFormulaInjection:
    def test_export_neutralizes_formula_cells(self):
        assets = [{
            "original_name": "=cmd()",
            "staged_name": "+SUM(A1:A9)",
            "category": "@import",
            "tags": ["-danger", "=danger2"],
            "summary": "@HYPERLINK",
        }]
        result = export_staging_csv(assets)
        assert "'=cmd()" in result
        assert "'+SUM(A1:A9)" in result
        assert "'@import" in result
        # The joined tags cell starts with "-danger", so the leading quote
        # neutralizes the whole cell (Excel only evaluates the first char).
        assert "'-danger, =danger2" in result
        assert "'@HYPERLINK" in result

    def test_import_neutralizes_formula_cells(self):
        csv_data = (
            "original_name,proposed_filename,category,tags,summary\n"
            "=cmd(),+SUM(A1:A9),@import,\"-danger, =danger2\",@HYPERLINK\n"
        )
        assets, _ = import_staging_csv(csv_data, ALLOWED_CATEGORIES)
        assert assets[0]["original_name"] == "'=cmd()"
        assert assets[0]["staged_name"] == "'+SUM(A1:A9)"
        assert assets[0]["tags"] == ["'-danger", "'=danger2"]
        assert assets[0]["summary"] == "'@HYPERLINK"

    def test_import_rejects_path_separators_in_proposed_filename(self):
        csv_data = (
            "original_name,proposed_filename,category,tags,summary\n"
            "safe.mp4,../../etc/passwd,landscapes_broll,tag,desc\n"
        )
        assets, warnings = import_staging_csv(csv_data, ALLOWED_CATEGORIES)
        assert assets[0]["staged_name"] == ""
        assert any("path separators" in w for w in warnings)

    def test_plain_values_unchanged(self):
        assets = [{
            "original_name": "plain.mp4",
            "staged_name": "normal_name",
            "category": "landscapes_broll",
            "tags": ["ok"],
            "summary": "fine text",
        }]
        result = export_staging_csv(assets)
        assert "plain.mp4" in result
        assert "normal_name" in result
        assert "'plain.mp4" not in result


class TestStagingDraftAndPayload:
    """PUT /api/staging merge-preserves thumbnails; draft file persists
    staging (without base64) across a backend restart."""

    ROW = {
        "original_path": "D:\\a\\clip.mp4",
        "original_name": "clip.mp4",
        "staged_name": "one",
        "category": "clips",
        "tags": [],
        "base64_data": "AAAA",
    }

    def test_put_preserves_thumbnails_when_client_strips_them(self, tmp_path, monkeypatch):
        import copy as _copy

        from server import deps as _deps

        monkeypatch.setattr(_deps, "DRAFT_FILE", tmp_path / "staging-draft.json")
        previous = _copy.deepcopy(_deps.ACTIVE_STAGING)
        try:
            client = TestClient(app)
            assert client.put("/api/staging", json=[self.ROW]).status_code == 200
            stripped = {k: v for k, v in self.ROW.items() if k != "base64_data"}
            assert client.put("/api/staging", json=[stripped]).status_code == 200
            # Default GET strips thumbnails (slim payload); opt-in returns them.
            plain = client.get("/api/staging").json()["assets"]
            assert plain[0]["base64_data"] == ""
            staged = client.get(
                "/api/staging", params={"include_thumbs": "true"}
            ).json()["assets"]
            assert staged[0]["base64_data"] == "AAAA"
        finally:
            _deps.set_active_staging(previous)

    def test_draft_roundtrip_excludes_base64(self, tmp_path, monkeypatch):
        import copy as _copy

        from server import deps as _deps

        monkeypatch.setattr(_deps, "DRAFT_FILE", tmp_path / "staging-draft.json")
        previous = _copy.deepcopy(_deps.ACTIVE_STAGING)
        try:
            _deps.set_active_staging([dict(self.ROW)])
            _deps.write_staging_draft()
            _deps.set_active_staging([])
            assert _deps.load_staging_draft() == 1
            loaded = _deps.get_active_staging()
            assert loaded[0]["original_name"] == "clip.mp4"
            assert "base64_data" not in loaded[0]
        finally:
            _deps.set_active_staging(previous)


class TestStagingPreviewCap:
    """Long batches keep only the newest base64 previews in memory."""

    def test_only_the_newest_previews_stay(self):
        import copy as _copy

        from server import deps as _deps

        previous = _copy.deepcopy(_deps.ACTIVE_STAGING)
        try:
            rows = [
                {
                    "original_path": f"D:\\a\\{i}.mp4",
                    "original_name": f"{i}.mp4",
                    "base64_data": "AAAA",
                }
                for i in range(_deps.STAGING_PREVIEW_CAP + 2)
            ]
            _deps.set_active_staging(rows)
            staged = _deps.get_active_staging()
            assert len(staged) == _deps.STAGING_PREVIEW_CAP + 2
            # Oldest two were blanked; the newest cap kept their previews.
            assert staged[0]["base64_data"] == ""
            assert staged[1]["base64_data"] == ""
            assert all(r["base64_data"] == "AAAA" for r in staged[2:])
        finally:
            _deps.set_active_staging(previous)

    def test_rows_without_previews_do_not_consume_the_budget(self):
        from server import deps as _deps

        rows = [
            {"original_path": "D:\\a\\text.txt", "base64_data": ""},
            {"original_path": "D:\\a\\one.mp4", "base64_data": "AAAA"},
            {"original_path": "D:\\a\\two.mp4", "base64_data": "BBBB"},
        ]
        assert _deps.cap_staging_previews(rows, cap=1) == 1
        assert [r["base64_data"] for r in rows] == ["", "", "BBBB"]


class TestDiagnosticsAndThumbnail:
    def test_diagnostics_bundle_has_no_raw_data_dir(self):
        import engine as _engine

        resp = TestClient(app).get("/api/diagnostics")
        assert resp.status_code == 200
        body = resp.json()
        assert body["version"] == _engine.VERSION
        assert isinstance(body["disk_free_bytes"], int)
        assert str(_engine.USER_DATA_DIR) not in json.dumps(body)
        assert "config" in body and "environment" in body

    def test_diagnostics_response_keeps_contract_keys(self):
        body = TestClient(app).get("/api/diagnostics").json()
        assert set(body) == {
            "version",
            "environment",
            "config",
            "disk_free_bytes",
            "recent_logs",
        }
        assert set(body["environment"]) == {
            "ffmpeg",
            "exiftool",
            "llamacpp_running",
            "model_available",
            "active_vision",
            "text_model_available",
            "vision_models",
            "text_models",
            "errors",
        }
        for entry in body["recent_logs"]:
            assert set(entry) == {"file", "lines"}

    def test_setup_plan_reports_disk_free(self):
        resp = TestClient(app).get("/api/setup/plan")
        assert resp.status_code == 200
        assert isinstance(resp.json()["disk_free_bytes"], int)

    def _with_staged(self, path: str):
        import copy as _copy

        previous = _copy.deepcopy(deps.ACTIVE_STAGING)
        deps.set_active_staging(
            [{"original_name": "pic.jpg", "original_path": path, "staged_name": "x"}]
        )
        return previous

    def test_thumbnail_regenerates_for_image(self, tmp_path, monkeypatch):
        import engine as _engine

        monkeypatch.setattr(
            _engine, "process_image_to_base64", lambda p: "data:image/jpeg;base64,zz"
        )
        img = tmp_path / "pic.jpg"
        img.write_bytes(b"x")
        previous = self._with_staged(str(img))
        try:
            resp = TestClient(app).post("/api/assets/thumbnail", json={"path": str(img)})
            assert resp.status_code == 200
            assert resp.json()["base64_data"].startswith("data:image")
        finally:
            deps.set_active_staging(previous)

    def test_thumbnail_serves_a_row_whose_preview_was_capped(self, tmp_path, monkeypatch):
        """A blanked in-memory preview is regenerated from the file on disk."""
        import copy as _copy

        import engine as _engine

        monkeypatch.setattr(
            _engine, "process_image_to_base64", lambda p: "data:image/jpeg;base64,zz"
        )
        img = tmp_path / "pic.jpg"
        img.write_bytes(b"x")
        previous = _copy.deepcopy(deps.ACTIVE_STAGING)
        deps.set_active_staging(
            [
                {
                    "original_name": "pic.jpg",
                    "original_path": str(img),
                    "staged_name": "x",
                    "base64_data": "AAAA",
                }
            ]
        )
        try:
            deps.cap_staging_previews(deps.ACTIVE_STAGING, cap=0)
            assert deps.get_active_staging()[0]["base64_data"] == ""
            resp = TestClient(app).post("/api/assets/thumbnail", json={"path": str(img)})
            assert resp.status_code == 200
            assert resp.json()["base64_data"].startswith("data:image")
        finally:
            deps.set_active_staging(previous)

    def test_thumbnail_rejects_unstaged_path(self, tmp_path):
        """The endpoint must not become a read-any-file oracle."""
        outside = tmp_path / "outside.jpg"
        outside.write_bytes(b"x")
        resp = TestClient(app).post("/api/assets/thumbnail", json={"path": str(outside)})
        assert resp.status_code == 403

    def test_thumbnail_missing_file_404(self, tmp_path):
        missing = str(tmp_path / "nope.jpg")
        previous = self._with_staged(missing)
        try:
            resp = TestClient(app).post("/api/assets/thumbnail", json={"path": missing})
            assert resp.status_code == 404
        finally:
            deps.set_active_staging(previous)


class TestSessionSettingsRoundtrip:
    def test_save_then_load_returns_settings(self, tmp_path, monkeypatch):
        import copy as _copy
        from pathlib import Path as _Path

        import engine as _engine

        monkeypatch.setattr(_engine, "SESSION_DIR", tmp_path)
        monkeypatch.setattr(sessions_routes, "SESSION_DIR", tmp_path)
        previous = _copy.deepcopy(deps.ACTIVE_STAGING)
        try:
            client = TestClient(app)
            real_file = tmp_path / "clip.mp4"
            real_file.write_bytes(b"x")
            row = {**TestStagingDraftAndPayload.ROW, "original_path": str(real_file)}
            assert client.put("/api/staging", json=[row]).status_code == 200
            saved = client.post(
                "/api/sessions",
                json={"settings": {"case_style": "kebab-case", "profile": "cinematography"}},
            )
            assert saved.status_code == 200
            filename = _Path(saved.json()["path"]).name
            loaded = client.get(f"/api/sessions/{filename}").json()
            assert loaded["asset_count"] == 1
            assert loaded["settings"]["case_style"] == "kebab-case"
            assert loaded["settings"]["profile"] == "cinematography"
        finally:
            deps.set_active_staging(previous)


class TestBulkEditRoute:
    """POST /api/staging/bulk keys on full path (DESIGN.md rule 10).

    Two staged files can share a basename in different folders; selecting
    one by path must not bulk-edit the other. Bare names remain accepted
    for older clients.
    """

    ASSETS = [
        {
            "original_path": "D:\\a\\clip.mp4",
            "original_name": "clip.mp4",
            "staged_name": "one",
            "category": "uncategorized",
            "tags": [],
        },
        {
            "original_path": "D:\\b\\clip.mp4",
            "original_name": "clip.mp4",
            "staged_name": "two",
            "category": "uncategorized",
            "tags": [],
        },
    ]

    def _run_bulk(self, selected, assets=None):
        previous = copy.deepcopy(deps.ACTIVE_STAGING)
        try:
            client = TestClient(app)
            put = client.put("/api/staging", json=copy.deepcopy(assets or self.ASSETS))
            assert put.status_code == 200
            resp = client.post(
                "/api/staging/bulk",
                json={"selected": selected, "updates": {"category": "landscapes_broll"}},
            )
            assert resp.status_code == 200
            staged = client.get("/api/staging").json()["assets"]
            return resp.json(), staged
        finally:
            deps.set_active_staging(previous)

    def test_path_selection_edits_only_that_file(self):
        body, staged = self._run_bulk(["D:\\a\\clip.mp4"])
        assert body["applied"] == 1
        categories = {a["original_path"]: a["category"] for a in staged}
        assert categories["D:\\a\\clip.mp4"] == "landscapes_broll"
        assert categories["D:\\b\\clip.mp4"] == "uncategorized"

    def test_asset_id_selects_one_pathless_duplicate(self):
        # CSV-imported rows have no path; the import route stamps each with
        # an asset_id, and bulk must be able to address exactly one of two
        # same-named rows by it (DESIGN.md rule 10).
        assets = [
            {**self.ASSETS[0], "original_path": "", "asset_id": "csv-aaa"},
            {**self.ASSETS[1], "original_path": "", "asset_id": "csv-bbb"},
        ]
        body, staged = self._run_bulk(["csv-aaa"], assets)
        assert body["applied"] == 1
        by_id = {a["asset_id"]: a["category"] for a in staged}
        assert by_id["csv-aaa"] == "landscapes_broll"
        assert by_id["csv-bbb"] == "uncategorized"

    def test_csv_import_stamps_unique_asset_ids(self):
        previous = copy.deepcopy(deps.ACTIVE_STAGING)
        try:
            client = TestClient(app)
            csv_text = (
                "original_name,proposed_filename,category,tags,summary\n"
                "clip.mp4,one,landscapes_broll,,desc\n"
                "clip.mp4,two,landscapes_broll,,desc\n"
            )
            resp = client.post("/api/staging/import", json={"csv": csv_text})
            assert resp.status_code == 200
            staged = client.get("/api/staging").json()["assets"]
            ids = [a["asset_id"] for a in staged]
            assert len(ids) == 2
            assert len(set(ids)) == 2
            assert all(i.startswith("csv-") for i in ids)
        finally:
            deps.set_active_staging(previous)

    def test_headers_only_import_does_not_wipe_staging(self):
        previous = copy.deepcopy(deps.ACTIVE_STAGING)
        try:
            client = TestClient(app)
            keep = {**self.ASSETS[0]}
            assert client.put("/api/staging", json=[keep]).status_code == 200
            resp = client.post(
                "/api/staging/import",
                json={"csv": "original_name,proposed_filename,category,tags,summary\n"},
            )
            assert resp.status_code == 400
            staged = client.get("/api/staging").json()["assets"]
            assert [a["original_name"] for a in staged] == ["clip.mp4"]
        finally:
            deps.set_active_staging(previous)

    def test_bare_name_does_not_match_pathed_rows(self):
        # The frontend sends path/id keys only; a bare basename must never
        # hit pathed duplicates (that was the original duplicate bug).
        body, staged = self._run_bulk(["clip.mp4"])
        assert body["applied"] == 0
        assert all(a["category"] == "uncategorized" for a in staged)

    def test_bare_name_still_matches_legacy_pathless_rows(self):
        assets = [
            {"original_path": "", "original_name": "clip.mp4", "staged_name": "one",
             "category": "uncategorized", "tags": []},
            {"original_path": "", "original_name": "clip.mp4", "staged_name": "two",
             "category": "uncategorized", "tags": []},
        ]
        body, staged = self._run_bulk(["clip.mp4"], assets)
        assert body["applied"] == 2
        assert all(a["category"] == "landscapes_broll" for a in staged)

    def test_path_matching_is_case_insensitive(self):
        body, staged = self._run_bulk(["d:\\A\\CLIP.MP4"])
        assert body["applied"] == 1
        categories = {a["original_path"]: a["category"] for a in staged}
        assert categories["D:\\a\\clip.mp4"] == "landscapes_broll"
