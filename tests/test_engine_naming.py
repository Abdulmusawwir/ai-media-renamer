"""Tests for the engine_naming leaf module and its engine facade."""

import base64
import io

import pytest

import engine
import engine_naming


def test_validate_category_uses_explicit_allowed_list():
    """validate_category accepts/rejects against the list passed in, not config."""
    allowed = {"x"}

    assert engine_naming.validate_category("x", allowed_categories=allowed) == ("x", False)
    assert engine_naming.validate_category("X", allowed_categories=allowed) == ("x", False)
    assert engine_naming.validate_category("y", allowed_categories=allowed) == ("uncategorized", True)
    assert engine_naming.validate_category(None, allowed_categories=allowed) == ("uncategorized", True)


def test_facade_validate_category_reads_active_list_at_call_time(monkeypatch):
    """engine.validate_category follows the active categories on every call."""
    monkeypatch.setattr(engine, "get_active_categories", lambda: ("only_this",))
    assert engine.validate_category("only_this") == ("only_this", False)
    assert engine.validate_category("something_else") == ("uncategorized", True)

    # Rebinding the active list changes the result without recreating the wrapper.
    monkeypatch.setattr(engine, "get_active_categories", lambda: ("something_else",))
    assert engine.validate_category("only_this") == ("uncategorized", True)
    assert engine.validate_category("something_else") == ("something_else", False)


def test_facade_reexports_leaf_functions():
    """engine re-exports the leaf functions by assignment, keeping identity."""
    assert engine.sanitize_name is engine_naming.sanitize_name
    assert engine.normalize_category is engine_naming.normalize_category
    assert engine.normalize_tags is engine_naming.normalize_tags
    assert engine.detect_dominant_colour is engine_naming.detect_dominant_colour
    assert engine.colour_conflict is engine_naming.colour_conflict
    assert engine.preview_is_flat is engine_naming.preview_is_flat


def test_normalize_tags_lowercases_strips_and_keeps_order():
    assert engine_naming.normalize_tags(["  Glow ", "SPARK", "soft Light"]) == [
        "glow",
        "spark",
        "soft light",
    ]


def test_normalize_tags_drops_duplicates_case_insensitively():
    """First occurrence wins: its position and (lowercased) text are kept."""
    assert engine_naming.normalize_tags(["Glow", "spark", "glow", "SPARK"]) == [
        "glow",
        "spark",
    ]


def test_normalize_tags_drops_empty_values():
    assert engine_naming.normalize_tags(["", "   ", None, "spark"]) == ["spark"]


def test_normalize_tags_drops_category_words():
    assert engine_naming.normalize_tags(
        ["particles", "dust_motes", "spark", "red"], category="particles_dust"
    ) == ["spark", "red"]


def test_normalize_tags_drops_generic_filler():
    assert engine_naming.normalize_tags(
        ["abstract", "background", "video", "clip", "image", "dark_background", "spark"]
    ) == ["spark"]


def test_normalize_tags_caps_at_eight():
    tags = [f"tag{i}" for i in range(10)]
    assert engine_naming.normalize_tags(tags) == tags[:8]


def test_normalize_tags_accepts_a_single_string():
    assert engine_naming.normalize_tags("Glow") == ["glow"]


def test_normalize_tags_empty_list():
    assert engine_naming.normalize_tags([]) == []


def test_prompt_fingerprint_is_stable_and_reacts_to_a_changed_block(monkeypatch):
    monkeypatch.setattr(engine, "get_active_prompt", lambda: "prompt with block A")
    first = engine.prompt_fingerprint()

    assert first == engine.prompt_fingerprint()
    assert len(first) == 8

    monkeypatch.setattr(engine, "get_active_prompt", lambda: "prompt with block B")
    assert engine.prompt_fingerprint() != first


def _png_b64(
    colour: tuple[int, int, int],
    *,
    background: tuple[int, int, int] = (0, 0, 0),
    size: tuple[int, int] = (32, 32),
    box: tuple[int, int, int, int] = (8, 8, 24, 24),
) -> str:
    """A small PNG preview: ``colour`` inside ``box`` on ``background``."""
    image_module = pytest.importorskip("PIL.Image")
    image = image_module.new("RGB", size, background)
    for x in range(box[0], box[2]):
        for y in range(box[1], box[3]):
            image.putpixel((x, y), colour)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode()


def test_detect_dominant_colour_reads_the_blob():
    assert engine_naming.detect_dominant_colour(_png_b64((255, 105, 180))) == "pink"
    assert engine_naming.detect_dominant_colour(_png_b64((0, 255, 255))) == "cyan"


def test_detect_dominant_colour_black_frame_is_none():
    """A black overlay must never claim "black" - nothing is visible."""
    assert (
        engine_naming.detect_dominant_colour(
            _png_b64((0, 0, 0), background=(0, 0, 0), box=(0, 0, 0, 0))
        )
        is None
    )


def test_detect_dominant_colour_rejects_garbage():
    assert engine_naming.detect_dominant_colour("") is None
    assert engine_naming.detect_dominant_colour("not-base64!!") is None
    assert engine_naming.detect_dominant_colour(base64.b64encode(b"nope").decode()) is None


@pytest.mark.parametrize(
    ("name", "detected", "expected"),
    [
        ("red_heart", "pink", "colour: name says red, frame looks pink"),
        ("pink_heart", "red", "colour: name says pink, frame looks red"),
        ("cyan_glow", "blue", "colour: name says cyan, frame looks blue"),
        ("blue_glow", "cyan", "colour: name says blue, frame looks cyan"),
        ("magenta_orb", "purple", "colour: name says magenta, frame looks purple"),
        ("purple_orb", "magenta", "colour: name says purple, frame looks magenta"),
        ("orange_sun", "yellow", "colour: name says orange, frame looks yellow"),
        ("yellow_sun", "orange", "colour: name says yellow, frame looks orange"),
        # Agreeing names, neutral words, unrelated pairs and no detection
        # never produce a reason.
        ("pink_heart", "pink", None),
        ("red_heart", "pink red", None),
        ("black_frame", "pink", None),
        ("red_heart", "white", None),
        ("green_field", "blue", None),
        ("red_heart", None, None),
    ],
)
def test_colour_conflict_only_flags_confident_pairs(name, detected, expected):
    assert engine_naming.colour_conflict(name, detected) == expected


def test_preview_is_flat_distinguishes_blank_from_detailed():
    blank = _png_b64((30, 30, 30), background=(30, 30, 30), box=(0, 0, 0, 0))
    detailed = _png_b64((255, 255, 255))
    assert engine_naming.preview_is_flat(blank) is True
    assert engine_naming.preview_is_flat(detailed) is False
    assert engine_naming.preview_is_flat("") is False
