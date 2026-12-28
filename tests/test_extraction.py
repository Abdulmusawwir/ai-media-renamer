"""Integration tests for FFmpeg/ExifTool extraction (skipped if tools missing)."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

import engine
from engine import (
    _NO_WINDOW,
    _has_audio_track,
    asset_kind,
    describe_extraction_failure,
    extended_path,
    extract_audio_from_video,
    process_image_to_base64,
    process_video_to_base64,
    transcribe_audio,
)
from server.routes import analysis as analysis_route
from server.routes.analysis import _classify

_HAS_FFMPEG = shutil.which("ffmpeg") is not None
_HAS_EXIFTOOL = shutil.which("exiftool") is not None


def _create_test_video(path: Path, duration: float = 2.0, with_audio: bool = True) -> bool:
    """Create a tiny synthetic test video via FFmpeg."""
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", f"color=c=black:s=64x64:d={duration}",
    ]
    if with_audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}"]
        cmd += ["-shortest"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p"]
    if with_audio:
        cmd += ["-c:a", "aac", "-b:a", "128k"]
    cmd += [str(path)]
    try:
        result = subprocess.run(cmd, capture_output=True, creationflags=_NO_WINDOW)
        return result.returncode == 0 and path.exists()
    except Exception:
        return False


def _create_test_image(path: Path) -> bool:
    """Create a tiny synthetic test image via FFmpeg."""
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "color=c=red:s=32x32:d=1",
        "-frames:v", "1",
        str(path),
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, creationflags=_NO_WINDOW)
        return result.returncode == 0 and path.exists()
    except Exception:
        return False


@pytest.mark.skipif(not _HAS_FFMPEG, reason="FFmpeg not installed")
class TestVideoExtraction:
    def test_process_video_to_base64_returns_string(self, tmp_path: Path):
        video = tmp_path / "test.mp4"
        assert _create_test_video(video)
        result = process_video_to_base64(video, hw_accel=None)
        assert isinstance(result, str)
        assert len(result) > 100

    def test_process_video_no_audio(self, tmp_path: Path):
        video = tmp_path / "test_no_audio.mp4"
        assert _create_test_video(video, with_audio=False)
        result = process_video_to_base64(video, hw_accel=None)
        assert isinstance(result, str)

    def test_has_audio_track_true(self, tmp_path: Path):
        video = tmp_path / "test_audio.mp4"
        assert _create_test_video(video, with_audio=True)
        assert _has_audio_track(video) is True

    def test_has_audio_track_false(self, tmp_path: Path):
        video = tmp_path / "test_no_audio.mp4"
        assert _create_test_video(video, with_audio=False)
        assert _has_audio_track(video) is False

    def test_extract_audio_from_video(self, tmp_path: Path):
        video = tmp_path / "test.mp4"
        assert _create_test_video(video, with_audio=True)
        wav = extract_audio_from_video(video)
        assert wav is not None
        assert wav.exists()
        assert wav.suffix == ".wav"
        wav.unlink()

    def test_extract_audio_no_track(self, tmp_path: Path):
        video = tmp_path / "test_no_audio.mp4"
        assert _create_test_video(video, with_audio=False)
        wav = extract_audio_from_video(video)
        assert wav is None


@pytest.mark.skipif(not _HAS_FFMPEG, reason="FFmpeg not installed")
class TestVideoCpuFallback:
    def test_fallback_retries_cpu_and_logs(self, tmp_path: Path, monkeypatch):
        video = tmp_path / "test.mp4"
        fallback_log: dict[str, bool] = {}
        attempts = []

        def fake_extract(path, hw_accel):
            attempts.append(hw_accel)
            return None if hw_accel == "cuda" else "ZmFrZQ=="

        monkeypatch.setattr("engine._extract_frame_to_base64", fake_extract)
        monkeypatch.setattr("engine.get_video_duration", lambda p: 10.0)

        result = process_video_to_base64(video, "cuda", fallback_log)

        assert result == "ZmFrZQ=="
        assert attempts == ["cuda", None]
        assert video.name in fallback_log

    def test_no_fallback_when_hw_succeeds(self, tmp_path: Path, monkeypatch):
        video = tmp_path / "test.mp4"
        fallback_log: dict[str, bool] = {}
        attempts = []

        def fake_extract(path, hw_accel):
            attempts.append(hw_accel)
            return "ZmFrZQ=="

        monkeypatch.setattr("engine._extract_frame_to_base64", fake_extract)
        monkeypatch.setattr("engine.get_video_duration", lambda p: 10.0)

        result = process_video_to_base64(video, "cuda", fallback_log)

        assert result == "ZmFrZQ=="
        assert attempts == ["cuda"]
        assert fallback_log == {}

    def test_plain_cpu_does_not_log_fallback(self, tmp_path: Path, monkeypatch):
        video = tmp_path / "test.mp4"
        fallback_log: dict[str, bool] = {}

        def fake_extract(path, hw_accel):
            return "ZmFrZQ=="

        monkeypatch.setattr("engine._extract_frame_to_base64", fake_extract)
        monkeypatch.setattr("engine.get_video_duration", lambda p: 10.0)

        result = process_video_to_base64(video, None, fallback_log)

        assert result == "ZmFrZQ=="
        assert fallback_log == {}


@pytest.mark.skipif(not _HAS_FFMPEG, reason="FFmpeg not installed")
class TestImageExtraction:
    def test_process_image_to_base64_returns_string(self, tmp_path: Path):
        img = tmp_path / "test.png"
        assert _create_test_image(img)
        result = process_image_to_base64(img)
        assert isinstance(result, str)
        assert len(result) > 100


class TestPillowFallback:
    """FFmpeg cannot decode every still; Pillow covers the rest."""

    def test_falls_back_to_pil_when_ffmpeg_fails(self, tmp_path: Path, monkeypatch):
        Image = pytest.importorskip("PIL.Image")  # noqa: N806 - the module's name
        image = tmp_path / "still.png"
        Image.new("RGB", (48, 32), "red").save(image)

        def boom(*_args, **_kwargs):
            raise subprocess.CalledProcessError(1, "ffmpeg")

        monkeypatch.setattr("engine.subprocess.run", boom)
        result = process_image_to_base64(image)
        assert isinstance(result, str)
        assert len(result) > 100

    def test_heic_decodes_when_pillow_heif_is_installed(self, tmp_path: Path):
        pytest.importorskip("pillow_heif")
        Image = pytest.importorskip("PIL.Image")  # noqa: N806 - the module's name
        heic = tmp_path / "photo.heic"
        Image.new("RGB", (40, 30), "blue").save(heic, format="HEIF")
        result = process_image_to_base64(heic)
        assert isinstance(result, str)
        assert len(result) > 100

    def test_garbage_returns_none_even_with_pil(self, tmp_path: Path):
        garbage = tmp_path / "garbage.png"
        garbage.write_bytes(b"not an image at all")
        assert process_image_to_base64(garbage) is None


@pytest.mark.skipif(not _HAS_FFMPEG, reason="FFmpeg not installed")
class TestLongPathExtraction:
    def test_process_video_to_base64_from_a_path_over_260_chars(self, tmp_path: Path):
        video = tmp_path / "short.mp4"
        assert _create_test_video(video, duration=2.0, with_audio=False)

        nested = tmp_path
        first_dir: Path | None = None
        while len(str(nested / "clip.mp4")) <= 260:
            nested = nested / ("nested_folder_" + "x" * 24)
            if first_dir is None:
                first_dir = nested
        try:
            try:
                nested.mkdir(parents=True, exist_ok=True)
                long_video = nested / "clip.mp4"
                shutil.move(str(video), str(long_video))
            except OSError:
                pytest.skip("long paths (>260 chars) are not enabled here")
            assert len(str(long_video)) > 260
            if os.name == "nt":
                # Long enough to need the \\?\ prefix for a real filesystem
                # call, yet FFmpeg reads the plain path: no prefix is needed.
                assert extended_path(long_video) != str(long_video)
            result = process_video_to_base64(long_video, hw_accel=None)
            assert isinstance(result, str)
            assert len(result) > 100
        finally:
            if first_dir is not None:
                shutil.rmtree(first_dir, ignore_errors=True)


class TestExtractionFailureMessages:
    """Listed formats must not pretend they work: failures name the format."""

    def test_heic_failure_names_the_format_and_hints(self, tmp_path: Path):
        heic = tmp_path / "photo.heic"
        heic.write_bytes(b"not really heic")
        assert asset_kind(heic) == "image"
        assert _classify(heic) == ("image", False)
        # Real extraction fails (garbage bytes decode nowhere), but the
        # message must not depend on this build's HEIC support.
        assert process_image_to_base64(heic) is None
        message = describe_extraction_failure(heic, "image")
        assert ".heic" in message
        assert "convert" in message.lower()

    def test_heic_failure_with_a_decoder_blames_the_file(self, monkeypatch):
        monkeypatch.setattr("engine._heic_decoder_available", lambda: True)
        message = describe_extraction_failure("photo.heic", "image")
        assert ".heic" in message
        assert "corrupt" in message and "unsupported variant" in message
        assert "HEIF support" not in message
        assert "convert" in message.lower()

    def test_heic_failure_without_a_decoder_asks_for_heif_support(self, monkeypatch):
        monkeypatch.setattr("engine._heic_decoder_available", lambda: False)
        message = describe_extraction_failure("photo.heic", "image")
        assert ".heic" in message
        assert "HEIF support" in message

    def test_heic_decoder_probe_never_raises(self, monkeypatch):
        import engine

        def boom(*_args, **_kwargs):
            raise OSError("ffmpeg is gone")

        monkeypatch.setattr(engine, "_HEIC_DECODER_CACHE", None)
        monkeypatch.setattr(engine.subprocess, "run", boom)
        assert engine._heic_decoder_available() is False
        assert engine._HEIC_DECODER_CACHE is False
        monkeypatch.setattr(engine, "_HEIC_DECODER_CACHE", None)

    def test_video_failure_keeps_the_generic_message(self, tmp_path: Path):
        clip = tmp_path / "clip.mp4"
        clip.write_bytes(b"not really mp4")
        assert asset_kind(clip) == "video"
        assert _classify(clip) == ("video", False)
        assert describe_extraction_failure(clip, "video") == "extraction failed"

    def test_plain_image_failure_still_names_the_extension(self, tmp_path: Path):
        png = tmp_path / "broken.png"
        png.write_bytes(b"not really png")
        message = describe_extraction_failure(png, "image")
        assert ".png" in message
        assert "convert" not in message.lower()


class TestWhisperModelSize:
    """The configured Whisper size reaches WhisperModel, always from the allow-list."""

    @pytest.fixture(autouse=True)
    def _fake_faster_whisper(self, monkeypatch):
        loaded: list[str] = []

        class FakeWhisperModel:
            def __init__(self, size, **kwargs):
                loaded.append(size)

            def transcribe(self, path, **kwargs):
                return [], types.SimpleNamespace(language="en", duration=1.0)

        fake = types.ModuleType("faster_whisper")
        fake.WhisperModel = FakeWhisperModel
        monkeypatch.setitem(sys.modules, "faster_whisper", fake)
        monkeypatch.setattr(engine, "_whisper_model_cache", {})
        self.loaded = loaded

    @staticmethod
    def _audio(tmp_path: Path) -> Path:
        path = tmp_path / "note.wav"
        path.write_bytes(b"not really audio")
        return path

    def test_unset_config_uses_base(self, tmp_path, monkeypatch):
        monkeypatch.delitem(engine.config["model"], "whisper_model", raising=False)
        engine.transcribe_audio(self._audio(tmp_path))
        assert self.loaded == ["base"]

    def test_configured_value_is_passed_to_whisper_model(self, tmp_path, monkeypatch):
        monkeypatch.setitem(engine.config["model"], "whisper_model", "medium")
        engine.transcribe_audio(self._audio(tmp_path))
        assert self.loaded == ["medium"]

    def test_invalid_config_falls_back_to_base(self, tmp_path, monkeypatch):
        monkeypatch.setitem(engine.config["model"], "whisper_model", "C:/models/evil")
        engine.transcribe_audio(self._audio(tmp_path))
        assert self.loaded == ["base"]

    def test_explicit_argument_wins_over_config(self, tmp_path, monkeypatch):
        monkeypatch.setitem(engine.config["model"], "whisper_model", "medium")
        engine.transcribe_audio(self._audio(tmp_path), model_size="tiny")
        assert self.loaded == ["tiny"]


@pytest.mark.skipif(not _HAS_FFMPEG, reason="FFmpeg not installed")
class TestTranscribeAudio:
    def test_transcribe_missing_file(self):
        result = transcribe_audio("/nonexistent/path.wav")
        assert result["text"] == ""
        assert "error" in result

    def test_transcribe_returns_dict(self, tmp_path: Path):
        video = tmp_path / "test.mp4"
        assert _create_test_video(video, with_audio=True, duration=2.0)
        wav = extract_audio_from_video(video)
        assert wav is not None
        result = transcribe_audio(wav, model_size="tiny")
        assert "text" in result
        assert "language" in result
        assert "duration" in result
        wav.unlink()


class TestNonEnglishAudioHint:
    """A non-English detection adds one log line; the transcript is untouched."""

    HINT = "non-English audio detected"

    def _extract(self, tmp_path, monkeypatch, result, notices=None):
        monkeypatch.setattr(engine, "detect_hw_accel", lambda: None)
        monkeypatch.setattr(engine, "transcribe_audio", lambda path: result)
        path = tmp_path / "note.wav"
        path.write_bytes(b"not really audio")
        return analysis_route._extract(path, "audio", notices)

    def _hints(self, caplog):
        return [
            record.getMessage()
            for record in caplog.records
            if self.HINT in record.getMessage()
        ]

    def test_non_english_detection_logs_the_line_once(self, tmp_path, monkeypatch, caplog):
        result = {"text": "salam duniya", "language": "ur", "duration": 1.0}
        with caplog.at_level(logging.INFO, logger="server.routes.analysis"):
            text = self._extract(tmp_path, monkeypatch, result)
        assert text == "salam duniya"  # the transcript itself is unchanged
        hints = self._hints(caplog)
        assert len(hints) == 1, hints
        assert "(ur)" in hints[0]
        assert "larger Whisper model" in hints[0]

    def test_english_detection_logs_nothing(self, tmp_path, monkeypatch, caplog):
        result = {"text": "hello world", "language": "en", "duration": 1.0}
        with caplog.at_level(logging.INFO, logger="server.routes.analysis"):
            text = self._extract(tmp_path, monkeypatch, result)
        assert text == "hello world"
        assert self._hints(caplog) == []

    def test_non_english_with_small_model_adds_a_row_notice(
        self, tmp_path, monkeypatch
    ):
        """The visible warning: a review reason, not only a log line."""
        monkeypatch.setitem(engine.config["model"], "whisper_model", "base")
        notices: list[str] = []
        result = {"text": "salam duniya", "language": "ur", "duration": 1.0}
        text = self._extract(tmp_path, monkeypatch, result, notices)
        assert text == "salam duniya"
        assert len(notices) == 1
        assert "Urdu" in notices[0]  # plain language name, not the code
        assert "'base'" in notices[0]
        assert "Settings" in notices[0]

    def test_non_english_with_larger_model_adds_no_notice(
        self, tmp_path, monkeypatch
    ):
        """A user who already upgraded made the trade-off; do not nag."""
        monkeypatch.setitem(engine.config["model"], "whisper_model", "medium")
        notices: list[str] = []
        result = {"text": "salam duniya", "language": "ur", "duration": 1.0}
        self._extract(tmp_path, monkeypatch, result, notices)
        assert notices == []

    def test_english_adds_no_notice(self, tmp_path, monkeypatch):
        monkeypatch.setitem(engine.config["model"], "whisper_model", "tiny")
        notices: list[str] = []
        result = {"text": "hello world", "language": "en", "duration": 1.0}
        self._extract(tmp_path, monkeypatch, result, notices)
        assert notices == []
