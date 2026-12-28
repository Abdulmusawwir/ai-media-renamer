"""Deterministic review reasons attached to staged assets by ``_build_asset``.

The vision model cannot always be trusted on colour (a pink heart named "red",
a cyan glow named "blue"), and a blank frame carries no detail to name. These
checks are cheap, pure and never call the AI.
"""

from __future__ import annotations

import base64
import io
from pathlib import Path

import pytest

import engine
from server.routes.analysis import _build_asset


def _png_b64(
    colour: tuple[int, int, int],
    *,
    background: tuple[int, int, int] = (0, 0, 0),
    size: tuple[int, int] = (32, 32),
    box: tuple[int, int, int, int] = (8, 8, 24, 24),
) -> str:
    image_module = pytest.importorskip("PIL.Image")
    image = image_module.new("RGB", size, background)
    for x in range(box[0], box[2]):
        for y in range(box[1], box[3]):
            image.putpixel((x, y), colour)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode()


@pytest.fixture
def asset_path(tmp_path: Path) -> Path:
    path = tmp_path / "clip.jpg"
    path.write_bytes(b"x")
    return path


def _ai(**patch) -> dict:
    data = {
        "new_filename": "pink_heart_glow",
        "tags": ["pink"],
        "suggested_category": "uncategorized",
        "overall_visual_summary": "",
        "topic": "",
        "description": "",
    }
    data.update(patch)
    return data


def test_colour_conflict_becomes_a_review_reason(asset_path):
    asset = _build_asset(
        asset_path,
        _ai(new_filename="red_heart_glow", tags=["red"]),
        False,
        "image",
        _png_b64((255, 105, 180)),
    )
    assert asset["review_reasons"] == ["colour: name says red, frame looks pink"]


def _png_regions(size, regions) -> str:
    """A small PNG preview painted from ``(box, colour)`` regions."""
    image_module = pytest.importorskip("PIL.Image")
    image = image_module.new("RGB", size, (0, 0, 0))
    for box, colour in regions:
        for x in range(box[0], box[2]):
            for y in range(box[1], box[3]):
                image.putpixel((x, y), colour)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode()


def test_two_cluster_frame_names_both_colours(asset_path):
    """A pink/cyan gradient is reviewed against both wings, not one average."""
    preview = _png_regions(
        (40, 20),
        [((0, 0, 30, 20), (255, 105, 180)), ((30, 0, 40, 20), (0, 255, 255))],
    )
    asset = _build_asset(
        asset_path, _ai(new_filename="red_heart_glow", tags=["red"]), False, "image", preview
    )
    assert asset["review_reasons"] == [
        "colour: name says red, frame looks pink and cyan"
    ]


def test_two_cluster_frame_agrees_with_one_family(asset_path):
    """Naming either wing is enough - the name is not wrong."""
    preview = _png_regions(
        (40, 20),
        [((0, 0, 30, 20), (255, 105, 180)), ((30, 0, 40, 20), (0, 255, 255))],
    )
    asset = _build_asset(
        asset_path, _ai(new_filename="cyan_glow", tags=["cyan"]), False, "image", preview
    )
    assert asset["review_reasons"] == []


def test_agreeing_name_keeps_reasons_empty(asset_path):
    asset = _build_asset(
        asset_path, _ai(), False, "image", _png_b64((255, 105, 180))
    )
    assert asset["review_reasons"] == []


def test_flat_frame_is_flagged(asset_path):
    blank = _png_b64((0, 0, 0), background=(0, 0, 0), box=(0, 0, 0, 0))
    asset = _build_asset(asset_path, _ai(), False, "image", blank)
    assert asset["review_reasons"] == ["frame: little or no visible detail"]


def test_video_preview_is_never_called_flat(asset_path):
    """A single sampled video frame is not evidence of an empty video."""
    blank = _png_b64((0, 0, 0), background=(0, 0, 0), box=(0, 0, 0, 0))
    asset = _build_asset(asset_path, _ai(), False, "video", blank)
    assert asset["review_reasons"] == []


def test_text_asset_has_no_review_reasons(asset_path):
    asset = _build_asset(asset_path, _ai(), True, "document", "plain document text")
    assert asset["review_reasons"] == []


def test_no_preview_has_no_review_reasons(asset_path):
    asset = _build_asset(asset_path, _ai(), False, "image", "")
    assert asset["review_reasons"] == []


def test_category_words_are_stripped_and_flagged(asset_path, monkeypatch):
    """A name repeating its category loses those words and says so."""
    monkeypatch.setattr(
        engine, "get_active_categories", lambda: ("particles_dust", "uncategorized")
    )
    asset = _build_asset(
        asset_path,
        _ai(new_filename="purple_light_particles", suggested_category="particles_dust"),
        False,
        "image",
        "",
    )
    assert asset["category"] == "particles_dust"
    assert asset["staged_name"] == "purple_light"
    assert asset["review_reasons"] == ["name cleaned: removed category word(s)"]


def test_category_only_name_is_left_alone(asset_path, monkeypatch):
    """Stripping must never leave an empty or filler-only name."""
    monkeypatch.setattr(
        engine, "get_active_categories", lambda: ("particles_dust", "uncategorized")
    )
    asset = _build_asset(
        asset_path,
        _ai(new_filename="particles_dust", suggested_category="particles_dust"),
        False,
        "image",
        "",
    )
    assert asset["staged_name"] == "particles_dust_media_asset"
    assert "name cleaned: removed category word(s)" not in asset["review_reasons"]


def test_caller_notices_become_review_reasons_on_text_assets(asset_path):
    """Extraction warnings (weak transcript, scanned PDF) ride on the row."""
    asset = _build_asset(
        asset_path, _ai(), True, "document", "plain document text",
        notices=["scanned PDF - named from its first 3 rendered page(s); check the name"],
    )
    assert asset["review_reasons"] == [
        "scanned PDF - named from its first 3 rendered page(s); check the name"
    ]


def test_duplicate_notices_are_stamped_once(asset_path):
    asset = _build_asset(
        asset_path, _ai(), True, "audio", "salam duniya",
        notices=["same warning", "same warning", ""],
    )
    assert asset["review_reasons"] == ["same warning"]


def test_uncategorized_name_is_not_cleaned(asset_path):
    asset = _build_asset(asset_path, _ai(new_filename="red_heart_glow"), False, "image", "")
    assert asset["staged_name"] == "red_heart_glow"
    assert "name cleaned: removed category word(s)" not in asset["review_reasons"]
