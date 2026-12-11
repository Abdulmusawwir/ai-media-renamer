"""Leaf contract for the extracted commit pipeline.

``engine_commit`` must not read engine module globals: everything it needs is
an explicit parameter. The engine facade supplies the *current* globals at call
time, so ``reload_config()`` rebinding (and monkeypatching) stays effective.
"""

from __future__ import annotations

from pathlib import Path

import engine
import engine_commit

ASSET = {
    "tags": ["sunset"],
    "summary": "A coast at dusk",
    "staged_name": "golden_hour_coast",
    "category": "photos",
}


def _args(
    target: str,
    *,
    document_extensions: tuple[str, ...] = (),
    audio_extensions: tuple[str, ...] = (),
    video_extensions: tuple[str, ...] = (),
) -> list[str]:
    return engine_commit._build_commit_args(
        ASSET,
        Path(target),
        document_extensions=document_extensions,
        audio_extensions=audio_extensions,
        video_extensions=video_extensions,
    )


def test_document_extension_set_skips_exiftool() -> None:
    assert _args("notes.docx", document_extensions=(".docx",)) == []


def test_audio_extension_set_routes_to_id3() -> None:
    args = _args("track.mp3", audio_extensions=(".mp3",))
    assert "-ID3:TIT2=Golden Hour Coast" in args
    assert "-ID3:TALB=A coast at dusk" in args


def test_video_extension_set_adds_quicktime_tags() -> None:
    args = _args("clip.mp4", video_extensions=(".mp4",))
    assert "-QuickTime:Title=Golden Hour Coast" in args
    assert not any(a.startswith("-EXIF:XPTitle=") for a in args)


def test_without_video_extension_falls_back_to_exif() -> None:
    args = _args("clip.mp4")
    assert "-EXIF:XPTitle=Golden Hour Coast" in args
    assert not any(a.startswith("-QuickTime:") for a in args)


def test_safe_stem_strips_traversal() -> None:
    assert engine_commit._safe_stem(r"..\..\evil") == "evil"
    assert engine_commit._safe_stem("") == "unnamed"


def test_facade_passes_current_extension_globals(monkeypatch) -> None:
    monkeypatch.setattr(engine, "VIDEO_EXTENSIONS", ())
    args = engine._build_commit_args(ASSET, Path("clip.mp4"))
    assert not any(a.startswith("-QuickTime:") for a in args)

    monkeypatch.setattr(engine, "VIDEO_EXTENSIONS", (".mp4",))
    args = engine._build_commit_args(ASSET, Path("clip.mp4"))
    assert "-QuickTime:Title=Golden Hour Coast" in args
