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


class TestExactDuplicateGroups:
    def test_identical_files_grouped_in_input_order(self, tmp_dir):
        a = tmp_dir / "a.bin"
        b = tmp_dir / "b.bin"
        c = tmp_dir / "c.bin"
        a.write_bytes(b"same content")
        b.write_bytes(b"same content")
        c.write_bytes(b"other")

        assert engine_hashing.exact_duplicate_groups([b, c, a]) == [[b, a]]

    def test_same_size_different_bytes_not_grouped(self, tmp_dir):
        a = tmp_dir / "a.bin"
        b = tmp_dir / "b.bin"
        a.write_bytes(b"aaaa")
        b.write_bytes(b"bbbb")

        assert engine_hashing.exact_duplicate_groups([a, b]) == []

    def test_identical_head_and_tail_still_needs_the_full_hash(self, tmp_dir):
        # Same size, same head, same tail, different middle: only the full
        # SHA-256 can tell these apart.
        a = tmp_dir / "a.bin"
        b = tmp_dir / "b.bin"
        a.write_bytes(b"HEAD" + b"x" + b"TAIL")
        b.write_bytes(b"HEAD" + b"y" + b"TAIL")

        assert engine_hashing.exact_duplicate_groups([a, b], sample_bytes=4) == []

    def test_missing_files_and_directories_are_skipped(self, tmp_dir):
        a = tmp_dir / "a.bin"
        b = tmp_dir / "b.bin"
        a.write_bytes(b"x")
        b.write_bytes(b"x")
        missing = tmp_dir / "gone.bin"
        folder = tmp_dir / "folder.jpg"
        folder.mkdir()

        assert engine_hashing.exact_duplicate_groups(
            [a, missing, folder, b]
        ) == [[a, b]]

    def test_unique_size_is_never_opened(self, tmp_dir, monkeypatch):
        a = tmp_dir / "only.bin"
        a.write_bytes(b"unique size")
        sampled = []
        monkeypatch.setattr(
            engine_hashing,
            "_exact_sample_digest",
            lambda *args, **kwargs: sampled.append(args) or "x",
        )

        assert engine_hashing.exact_duplicate_groups([a]) == []
        assert sampled == []

    def test_full_hash_runs_only_after_the_sample_matches(self, tmp_dir, monkeypatch):
        a = tmp_dir / "a.bin"
        b = tmp_dir / "b.bin"
        a.write_bytes(b"aaaa")
        b.write_bytes(b"bbbb")
        full = []
        monkeypatch.setattr(
            engine_hashing,
            "_exact_full_digest",
            lambda path: full.append(path) or "x",
        )

        assert engine_hashing.exact_duplicate_groups([a, b]) == []
        assert full == []


class TestChromaprintSimilarity:
    def test_identical(self):
        fp = "chromaprint:1,2,3:30.0"
        assert engine_hashing._chromaprint_similarity(fp, fp) == 1.0

    def test_malformed(self):
        assert engine_hashing._chromaprint_similarity("bad", "format") == 0.0
