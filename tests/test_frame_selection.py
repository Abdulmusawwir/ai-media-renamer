"""Frame selection for video analysis: the most informative frame, not just
the midpoint, with the old midpoint kept as the fallback."""

from __future__ import annotations

import subprocess

import pytest

import engine


class _Completed:
    def __init__(self, stdout: bytes = b""):
        self.stdout = stdout
        self.returncode = 0


def test_frame_detail_score_ranks_flat_below_structured(monkeypatch):
    outputs = {
        0.1: bytes([0] * (32 * 18)),          # pure black
        0.2: bytes([255] * (32 * 18)),        # pure white
        0.3: bytes([0, 255] * (32 * 18 // 2)),  # half black, half white
    }

    def fake_run(cmd, **kwargs):
        marker = float(cmd[cmd.index("-ss") + 1])
        return _Completed(outputs[marker])

    monkeypatch.setattr(engine.subprocess, "run", fake_run)

    flat = engine._frame_detail_score("v.mp4", 0.1)
    bright = engine._frame_detail_score("v.mp4", 0.2)
    content = engine._frame_detail_score("v.mp4", 0.3)

    assert content > flat
    assert content > bright
    assert flat == 0


def test_frame_detail_score_is_zero_when_extraction_fails(monkeypatch):
    def failing(cmd, **kwargs):
        raise subprocess.CalledProcessError(1, cmd)

    monkeypatch.setattr(engine.subprocess, "run", failing)

    assert engine._frame_detail_score("v.mp4", 1.0) == 0.0


def test_best_frame_offset_picks_the_most_detailed_sample(monkeypatch):
    monkeypatch.setattr(engine, "get_video_duration", lambda path: 10.0)
    scores = {1.5: 0.0, 3.0: 0.0, 5.0: 1.0, 7.0: 9.5, 8.5: 2.0}
    seen: list[float] = []

    def fake_score(video_path, offset, hw_accel=None):
        seen.append(offset)
        return scores.get(round(offset, 1), 0.0)

    monkeypatch.setattr(engine, "_frame_detail_score", fake_score)

    assert engine._best_frame_offset("v.mp4") == pytest.approx(7.0)
    # Every configured sample point was considered.
    assert len(seen) == len(engine._VIDEO_SAMPLE_FRACTIONS)


def test_best_frame_offset_falls_back_to_midpoint(monkeypatch):
    monkeypatch.setattr(engine, "get_video_duration", lambda path: 4.0)
    monkeypatch.setattr(engine, "_frame_detail_score", lambda *a, **k: 0.0)

    assert engine._best_frame_offset("v.mp4") == 2.0


def test_best_frame_offset_without_duration_probe(monkeypatch):
    # get_video_duration returns 10.0 when ffprobe fails, so sampling still
    # yields a sane offset and never a negative seek.
    monkeypatch.setattr(engine, "get_video_duration", lambda path: 0.0)
    monkeypatch.setattr(engine, "_frame_detail_score", lambda *a, **k: 0.0)

    assert engine._best_frame_offset("v.mp4") == 1.0


class TestMultiFrameSelection:
    """Two frames from different windows cover motion a single frame misses."""

    def test_returns_one_distinct_offset_per_window(self, monkeypatch):
        monkeypatch.setattr(engine, "get_video_duration", lambda path: 10.0)
        # Detail always peaks at the end of the current window.
        monkeypatch.setattr(
            engine, "_frame_detail_score",
            lambda video_path, offset, hw_accel=None: offset,
        )

        offsets = engine._video_frame_offsets("v.mp4", frame_count=2)

        assert len(offsets) == 2
        assert len(set(offsets)) == 2
        assert offsets[0] < 5.0 <= offsets[1]

    def test_offsets_stay_distinct_on_a_short_clip(self, monkeypatch):
        monkeypatch.setattr(engine, "get_video_duration", lambda path: 0.4)
        monkeypatch.setattr(engine, "_frame_detail_score", lambda *a, **k: 1.0)

        offsets = engine._video_frame_offsets("v.mp4", frame_count=3)

        assert len(offsets) == 3
        assert len(set(offsets)) == 3

    def test_frame_count_is_clamped_to_one_through_five(self, monkeypatch):
        monkeypatch.setattr(engine, "get_video_duration", lambda path: 10.0)
        monkeypatch.setattr(engine, "_frame_detail_score", lambda *a, **k: 0.0)
        monkeypatch.setattr(
            engine, "hardware_info",
            lambda refresh=False: {"vram_total_mb": 8 * 1024, "ram_mb": 32768, "gpus": []},
        )
        monkeypatch.setitem(engine.config, "preview", {})

        assert len(engine._video_frame_offsets("v.mp4", frame_count=0)) == 1
        assert len(engine._video_frame_offsets("v.mp4", frame_count=-2)) == 1
        assert len(engine._video_frame_offsets("v.mp4", frame_count=6)) == 5
        assert len(engine._video_frame_offsets("v.mp4", frame_count=9)) == 5
        assert len(engine._video_frame_offsets("v.mp4", frame_count=None)) == 2

    def test_clamp_video_frame_count_bounds(self):
        assert engine._clamp_video_frame_count(0) == 1
        assert engine._clamp_video_frame_count(-3) == 1
        assert engine._clamp_video_frame_count(3) == 3
        assert engine._clamp_video_frame_count(5) == 5
        assert engine._clamp_video_frame_count(6) == 5
        assert engine._clamp_video_frame_count(9) == 5

    def test_process_video_frames_extracts_each_offset(self, monkeypatch):
        monkeypatch.setattr(engine, "get_video_duration", lambda path: 10.0)
        monkeypatch.setattr(engine, "_frame_detail_score", lambda *a, **k: 0.0)
        monkeypatch.setattr(
            engine, "_extract_frame_at_offset_to_base64",
            lambda path, offset, hw_accel: f"frame@{offset}",
        )

        frames = engine.process_video_to_base64_frames("v.mp4", None, frame_count=2)

        assert len(frames) == 2
        assert len(set(frames)) == 2

    def test_process_video_to_base64_still_returns_one_frame(self, monkeypatch):
        monkeypatch.setattr(engine, "get_video_duration", lambda path: 10.0)
        monkeypatch.setattr(engine, "_frame_detail_score", lambda *a, **k: 1.0)
        monkeypatch.setattr(
            engine, "_extract_frame_at_offset_to_base64",
            lambda path, offset, hw_accel: f"frame@{offset}",
        )

        result = engine.process_video_to_base64("v.mp4", None)

        assert isinstance(result, str)
        assert result.startswith("frame@")


class TestHardwareSuggestedFrames:
    """The default frame count follows the machine, explicit choices win."""

    @pytest.mark.parametrize(
        ("vram_mb", "expected"),
        [
            (4 * 1024, 1),
            (8 * 1024, 2),
            (15 * 1024, 2),
            (16 * 1024, 3),
            (31 * 1024, 3),
            (32 * 1024, 4),
            (64 * 1024, 4),
        ],
    )
    def test_vram_mapping(self, monkeypatch, vram_mb, expected):
        monkeypatch.setattr(
            engine, "hardware_info",
            lambda refresh=False: {"vram_total_mb": vram_mb, "ram_mb": 64 * 1024, "gpus": []},
        )
        assert engine.suggested_video_frames() == expected

    @pytest.mark.parametrize(
        ("ram_mb", "expected"),
        [(16 * 1024, 1), (32 * 1024, 2), (64 * 1024, 3), (128 * 1024, 3)],
    )
    def test_ram_fallback_without_a_gpu(self, monkeypatch, ram_mb, expected):
        monkeypatch.setattr(
            engine, "hardware_info",
            lambda refresh=False: {"vram_total_mb": 0, "ram_mb": ram_mb, "gpus": []},
        )
        assert engine.suggested_video_frames() == expected

    def test_unknown_hardware_stays_at_one_frame(self, monkeypatch):
        monkeypatch.setattr(
            engine, "hardware_info",
            lambda refresh=False: {"vram_total_mb": 0, "ram_mb": 0, "gpus": []},
        )
        assert engine.suggested_video_frames() == 1

    def test_effective_count_auto_vs_explicit(self, monkeypatch):
        monkeypatch.setattr(
            engine, "hardware_info",
            lambda refresh=False: {"vram_total_mb": 16 * 1024, "ram_mb": 32768, "gpus": []},
        )

        monkeypatch.setitem(engine.config, "preview", {})
        assert engine.effective_video_frame_count() == 3  # no key -> auto

        monkeypatch.setitem(engine.config, "preview", {"video_frames": 0})
        assert engine.effective_video_frame_count() == 3  # 0 -> auto sentinel

        monkeypatch.setitem(engine.config, "preview", {"video_frames": 5})
        assert engine.effective_video_frame_count() == 5  # explicit wins

        monkeypatch.setitem(engine.config, "preview", {"video_frames": 9})
        assert engine.effective_video_frame_count() == 5  # clamped

