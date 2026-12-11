"""Leaf-module tests for engine_hashing: explicit parameters, no engine globals."""

from pathlib import Path

import engine_hashing


def _no_binary(name):
    return None


def _ten_seconds(path):
    return 10.0


def _extract_text(path):
    return path.read_text(encoding="utf-8")


def _hash_kwargs(**overrides):
    kwargs = {
        "video_extensions": (),
        "image_extensions": (),
        "audio_extensions": (),
        "document_extensions": (),
        "resolve_binary_path": _no_binary,
        "get_video_duration": _ten_seconds,
        "extract_text_from_file": _extract_text,
    }
    kwargs.update(overrides)
    return kwargs


class TestComputeAssetHash:
    def test_unknown_extension_returns_none(self, tmp_dir):
        path = tmp_dir / "data.xyz"
        path.write_bytes(b"\x00" * 10)
        assert engine_hashing.compute_asset_hash(path, **_hash_kwargs()) is None

    def test_document_hash_uses_supplied_extensions(self, tmp_dir):
        path = tmp_dir / "notes.txt"
        path.write_text("hello world", encoding="utf-8")
        result = engine_hashing.compute_asset_hash(
            path, **_hash_kwargs(document_extensions=(".txt",))
        )
        assert result is not None
        assert result.startswith("sha256:")

    def test_extension_set_controls_routing(self, tmp_dir):
        """A known document suffix is ignored when the caller does not list it."""
        path = tmp_dir / "notes.txt"
        path.write_text("hello world", encoding="utf-8")
        assert engine_hashing.compute_asset_hash(path, **_hash_kwargs()) is None

    def test_audio_hash_without_binary_returns_none(self, tmp_dir):
        path = tmp_dir / "clip.mp3"
        path.write_bytes(b"\x00" * 10)
        assert engine_hashing.compute_asset_hash(
            path, **_hash_kwargs(audio_extensions=(".mp3",))
        ) is None


class TestFindDuplicates:
    def test_injected_hash_fn_used(self):
        assets = [
            {"original_path": Path("a.txt"), "original_name": "a.txt"},
            {"original_path": Path("b.txt"), "original_name": "b.txt"},
        ]
        result = engine_hashing.find_duplicates(
            assets, hash_fn=lambda path: "sha256:deadbeef"
        )
        assert len(result) == 1
        assert result[0]["hash_type"] == "sha256"

    def test_empty_input(self):
        assert engine_hashing.find_duplicates([], hash_fn=lambda path: None) == []


class TestChromaprintSimilarity:
    def test_identical(self):
        fp = "chromaprint:1,2,3:30.0"
        assert engine_hashing._chromaprint_similarity(fp, fp) == 1.0

    def test_malformed(self):
        assert engine_hashing._chromaprint_similarity("bad", "format") == 0.0
