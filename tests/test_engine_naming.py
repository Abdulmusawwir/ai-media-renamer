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
    assert engine.strip_category_words is engine_naming.strip_category_words
    assert engine.detect_dominant_colour is engine_naming.detect_dominant_colour
    assert engine.dominant_colours is engine_naming.dominant_colours
    assert engine.colour_conflict is engine_naming.colour_conflict
    assert engine.preview_is_flat is engine_naming.preview_is_flat


@pytest.mark.parametrize(
    ("name", "category", "expected"),
    [
        # The five real category-repeating names from the 24-file eval run.
        ("purple_light_particles", "particles_dust", "purple_light"),
        ("cyan_falling_particles", "particles_dust", "cyan_falling"),
        (
            "geometric_star_lime_green_radial",
            "geometric_elements",
            "star_lime_green_radial",
        ),
        ("sunset_aerial_coastline", "aerial_drone", "sunset_coastline"),
        ("closeup_climbing_carabiner", "macro_closeup", "climbing_carabiner"),
        # Singular/plural tolerance: "particle" matches "particles".
        ("red_particle_glow", "particles_dust", "red_glow"),
        # A name that IS only the category word is kept, never emptied.
        ("particles_dust", "particles_dust", "particles_dust"),
        # Fewer than two words would remain -> the original (and its first,
        # subject word) is kept.
        ("particles_glow", "particles_dust", "particles_glow"),
        # Meaningful use: every token is category vocabulary, so nothing is
        # stripped and the descriptive name survives.
        ("water_splash", "water_liquid_splashes", "water_splash"),
        # No category -> nothing to strip.
        ("red_heart_glow", "uncategorized", "red_heart_glow"),
        ("red_heart_glow", "", "red_heart_glow"),
    ],
)
def test_strip_category_words(name, category, expected):
    assert engine_naming.strip_category_words(name, category) == expected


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


def test_normalize_tags_drops_media_asset_and_archive():
    """The medium words the model padded real names with are filler too."""
    assert engine_naming.normalize_tags(
        ["media_asset", "asset", "archive", "spark"]
    ) == ["spark"]


def test_filler_list_is_shared_with_the_name_guard():
    """The name guard uses the same set: a filler-only name is never thinned."""
    for word in ("media", "asset", "archive"):
        assert word in engine_naming.GENERIC_TAG_WORDS
    assert engine_naming.strip_category_words("media_asset", "abstract_art") == "media_asset"
    assert engine_naming.strip_category_words("archive", "abstract_art") == "archive"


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


def _png_b64_regions(size, regions) -> str:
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


def test_detect_dominant_colour_reads_the_blob():
    assert engine_naming.detect_dominant_colour(_png_b64((255, 105, 180))) == "pink"
    assert engine_naming.detect_dominant_colour(_png_b64((0, 255, 255))) == "cyan"


def test_detect_dominant_colour_distinguishes_cyan_from_blue():
    """Synthetic pure hues land on the expected side of the boundary."""
    assert engine_naming.detect_dominant_colour(_png_b64((0, 255, 255))) == "cyan"
    assert engine_naming.detect_dominant_colour(_png_b64((0, 0, 255))) == "blue"


def test_detect_dominant_colour_keeps_red_with_warm_highlights():
    """A red subject plus a little orange must not average into pink."""
    preview = _png_b64_regions(
        (20, 20),
        [((0, 0, 20, 18), (255, 0, 0)), ((0, 18, 20, 20), (255, 165, 0))],
    )
    assert engine_naming.detect_dominant_colour(preview) == "red"


def test_detect_dominant_colour_balanced_frame_is_none():
    """No hue owns more than half -> no confident colour."""
    preview = _png_b64_regions(
        (40, 20),
        [((0, 0, 20, 20), (255, 0, 0)), ((20, 0, 40, 20), (0, 0, 255))],
    )
    assert engine_naming.detect_dominant_colour(preview) is None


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


def test_dominant_colours_names_both_wings_in_share_order():
    """A gradient splits the frame: both families, the stronger share first."""
    mostly_pink = _png_b64_regions(
        (40, 20),
        [((0, 0, 30, 20), (255, 105, 180)), ((30, 0, 40, 20), (0, 255, 255))],
    )
    assert engine_naming.dominant_colours(mostly_pink) == ["pink", "cyan"]

    mostly_cyan = _png_b64_regions(
        (40, 20),
        [((0, 0, 20, 20), (255, 105, 180)), ((20, 0, 40, 20), (0, 255, 255))],
    )
    assert engine_naming.dominant_colours(mostly_cyan) == ["cyan", "pink"]


def test_dominant_colours_single_colour_frame_yields_one():
    assert engine_naming.dominant_colours(_png_b64((255, 105, 180))) == ["pink"]


def test_dominant_colours_respects_the_limit():
    preview = _png_b64_regions(
        (40, 20),
        [((0, 0, 30, 20), (255, 105, 180)), ((30, 0, 40, 20), (0, 255, 255))],
    )
    assert engine_naming.dominant_colours(preview, limit=1) == ["pink"]


def test_dominant_colours_balanced_grey_is_empty():
    """A grey frame has no hue family - neutrals are not a colour cluster."""
    grey = _png_b64((128, 128, 128), background=(128, 128, 128), box=(0, 0, 32, 32))
    assert engine_naming.dominant_colours(grey) == []


def test_dominant_colours_black_frame_is_empty():
    black = _png_b64((0, 0, 0), background=(0, 0, 0), box=(0, 0, 0, 0))
    assert engine_naming.dominant_colours(black) == []


def test_dominant_colours_rejects_garbage():
    assert engine_naming.dominant_colours("") == []
    assert engine_naming.dominant_colours("not-base64!!") == []


@pytest.mark.parametrize(
    ("name", "detected", "expected"),
    [
        ("red_heart", "pink", "colour: name says red, frame looks pink"),
        ("pink_heart", "red", "colour: name says pink, frame looks red"),
        ("magenta_orb", "purple", "colour: name says magenta, frame looks purple"),
        ("purple_orb", "magenta", "colour: name says purple, frame looks magenta"),
        ("orange_sun", "yellow", "colour: name says orange, frame looks yellow"),
        ("yellow_sun", "orange", "colour: name says yellow, frame looks orange"),
        # Agreeing names, neutral words, unrelated pairs and no detection
        # never produce a reason.
        ("pink_heart", "pink", None),
        # cyan and blue are adjacent hues: a mismatch is a weak warning, never
        # a confident conflict (real cyan frames were flagged both ways).
        ("cyan_glow", "blue", None),
        ("blue_glow", "cyan", None),
        ("red_heart", "pink red", None),
        # A multi-colour name is not wrong when any of its colours matches.
        ("red_pink_heart", "pink", None),
        ("red_pink_heart", "red", None),
        ("red_blue_heart", "pink", "colour: name says red, frame looks pink"),
        ("black_frame", "pink", None),
        ("red_heart", "white", None),
        ("green_field", "blue", None),
        ("red_heart", None, None),
    ],
)
def test_colour_conflict_only_flags_confident_pairs(name, detected, expected):
    assert engine_naming.colour_conflict(name, detected) == expected


def test_cyan_name_on_cyan_frame_is_never_flagged():
    detected = engine_naming.dominant_colours(_png_b64((0, 255, 255)))
    assert "cyan" in detected
    assert engine_naming.colour_conflict("cyan_wings", detected) is None
    # The pair is a weak warning at most: a blue name on a cyan frame is not a
    # confident error, and neither is the reverse.
    assert engine_naming.colour_conflict("blue_wings", detected) is None


def test_colour_conflict_accepts_several_detected_families():
    """Any matching family clears the name; the reason names every family."""
    assert engine_naming.colour_conflict("red_heart", ["pink", "cyan"]) == (
        "colour: name says red, frame looks pink and cyan"
    )
    assert engine_naming.colour_conflict("cyan_glow", ["pink", "cyan"]) is None
    assert engine_naming.colour_conflict("red_heart", []) is None


def test_preview_is_flat_distinguishes_blank_from_detailed():
    blank = _png_b64((30, 30, 30), background=(30, 30, 30), box=(0, 0, 0, 0))
    detailed = _png_b64((255, 255, 255))
    assert engine_naming.preview_is_flat(blank) is True
    assert engine_naming.preview_is_flat(detailed) is False
    assert engine_naming.preview_is_flat("") is False
