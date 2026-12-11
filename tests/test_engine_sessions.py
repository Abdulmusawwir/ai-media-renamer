"""Leaf-module tests for engine_sessions: the explicit-parameter API.

The facade contract (monkeypatching ``engine.SESSION_DIR``) is covered by
``test_session.py``. These tests pin the leaf itself: it works from the
parameters it is given and never reads engine module globals.
"""

from pathlib import Path

import engine
import engine_sessions


class TestExplicitSessionDir:
    def test_save_and_list_use_the_given_dir(self, tmp_dir, sample_staged_assets):
        path = engine_sessions.save_session(
            sample_staged_assets, {}, {}, session_dir=tmp_dir
        )
        assert path.parent == tmp_dir
        assert path.exists()

        listed = engine_sessions.list_sessions(session_dir=tmp_dir)
        assert len(listed) == 1
        assert listed[0]["path"] == path
        assert listed[0]["asset_count"] == len(sample_staged_assets)

    def test_list_sessions_missing_dir_is_empty(self, tmp_dir):
        assert engine_sessions.list_sessions(session_dir=tmp_dir / "nope") == []

    def test_leaf_ignores_engine_global(self, tmp_dir, monkeypatch, sample_staged_assets):
        """A patched engine.SESSION_DIR must not leak into direct leaf calls."""
        elsewhere = tmp_dir / "elsewhere"
        monkeypatch.setattr(engine, "SESSION_DIR", elsewhere)

        path = engine_sessions.save_session(
            sample_staged_assets, {}, {}, session_dir=tmp_dir
        )
        assert path.parent == tmp_dir
        assert not elsewhere.exists()
        assert engine_sessions.list_sessions(session_dir=tmp_dir)[0]["path"] == path

    def test_load_and_delete_roundtrip(self, tmp_dir, sample_staged_assets):
        asset = dict(sample_staged_assets[0])
        asset["original_path"] = str(Path(asset["original_path"]))
        Path(asset["original_path"]).write_bytes(b"\x00")
        path = engine_sessions.save_session(
            [asset], {}, {"case_style": "snake_case"}, session_dir=tmp_dir
        )

        loaded = engine_sessions.load_session(path)
        assert len(loaded["staged_assets"]) == 1
        assert loaded["settings"]["case_style"] == "snake_case"

        assert engine_sessions.delete_session(path) is True
        assert not path.exists()
        assert engine_sessions.delete_session(path) is True  # missing file is fine
