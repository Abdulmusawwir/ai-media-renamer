"""Naming helpers: category validation, filename sanitizing, case styles, templates.

Leaf module of the engine package split; the engine facade re-exports these
names so callers and tests keep working unchanged.
"""

from __future__ import annotations

import base64
import colorsys
import datetime
import io
import re
from collections.abc import Collection
from typing import Any


def normalize_category(raw: str) -> str:
    """Normalize a raw category string: lowercase, replace spaces with underscores, strip unsafe chars.

    Args:
        raw: Raw category string from user input.

    Returns:
        Normalized string (may be empty if input was all special chars).
    """
    normalized = raw.lower().strip().replace(" ", "_")
    safe_chars = [c for c in normalized if c.isalpha() or c.isdigit() or c in ('_', '-')]
    return "".join(safe_chars).strip('_')


def validate_category(raw_category: str | None, allowed_categories: Collection[str]) -> tuple[str, bool]:
    """Normalize and validate a category name against the allowed list.

    The allowed list is supplied by the caller (the ``engine`` facade passes
    the active prompt profile's categories), so this module never reads config.

    Args:
        raw_category: User-provided category string (may be None or empty).
        allowed_categories: Categories accepted for this call.

    Returns:
        A tuple of (normalized_category, was_invalid). was_invalid is True
        if the input fell back to 'uncategorized'.
    """
    if not raw_category or not str(raw_category).strip():
        return 'uncategorized', True
    normalized = normalize_category(str(raw_category))
    if not normalized:
        return 'uncategorized', True
    if normalized in allowed_categories:
        return normalized, False
    return 'uncategorized', True


def sanitize_name(raw_name: str) -> str:
    """Convert a raw AI-generated name into a safe snake_case filename stem.

    Args:
        raw_name: Unprocessed name string from the AI response.

    Returns:
        Cleaned, lowercase, underscore-separated name.
    """
    cleaned = raw_name.lower()
    cleaned = cleaned.replace(" ", "_")
    safe = "".join([c for c in cleaned if c.isalpha() or c.isdigit() or c in ('_', '-')]).strip('_')
    if len(safe.split('_')) < 3:
        safe = f"{safe}_media_asset"
    return safe


# Words that describe the medium rather than the subject: a tag made only of
# these adds nothing a search would use. Multi-word filler such as
# "media_asset" is caught word by word. "stream" is deliberately absent: a
# smoke stream, a water stream or a data stream names a real subject.
GENERIC_TAG_WORDS = frozenset(
    {"abstract", "background", "video", "clip", "image", "media", "asset", "archive"}
)
MAX_TAGS = 8


def _tag_words(text: str) -> list[str]:
    """Lowercase alphanumeric words of a tag (underscores/spaces separate)."""
    return [word for word in re.split(r"[^a-z0-9]+", str(text).lower()) if word]


def normalize_tags(tags: Any, category: str = "", limit: int = MAX_TAGS) -> list[str]:
    """Clean an AI tag list: lowercase, de-duplicated, capped, no noise words.

    The prompt *asks* for this shape, but a model still returns "Particles",
    repeats a word, or tags the category/medium, so the same rules are enforced
    here. A tag is dropped when any of its words is a chosen-category word or a
    generic filler word. First occurrence wins and order is preserved.

    Args:
        tags: Raw tag values from the AI reply (a single string counts as one tag).
        category: The chosen category; its words are never valid tags.
        limit: Maximum number of tags kept.
    """
    if isinstance(tags, str):
        tags = [tags]
    category_words = set(_tag_words(category))
    kept: list[str] = []
    seen: set[str] = set()
    for raw in tags or []:
        if raw is None:
            continue
        tag = str(raw).strip().lower()
        if not tag or tag in seen:
            continue
        words = set(_tag_words(tag))
        if words & category_words or words & GENERIC_TAG_WORDS:
            continue
        seen.add(tag)
        kept.append(tag)
        if len(kept) >= limit:
            break
    return kept


def _singular_word(word: str) -> str:
    """Cheap singular of a lowercase word, only for category matching.

    Category words are compared loosely so "particle" in a name still matches
    a "particles_dust" category. The rules are deliberately conservative (no
    stemmer): the common English plural endings are folded, everything else
    is left alone.
    """
    if len(word) > 3 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith(("sses", "shes", "ches", "xes", "zes")):
        return word[:-2]
    if len(word) > 2 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _matches_category_word(token: str, category_word: str) -> bool:
    """True when a name token is a category word, tolerating singular/plural."""
    if token == category_word:
        return True
    return _singular_word(token) == _singular_word(category_word)


def strip_category_words(name: str, category: str) -> str:
    """Drop the chosen category's words from a staged name.

    The vision model tends to repeat the category inside the filename
    ("sunset_aerial_coastline" in ``aerial_drone``); the category is already
    stored on the row, so the repetition only wastes characters. Tokens are
    compared with the same word split ``normalize_tags`` uses, tolerating a
    singular/plural difference ("particle" vs "particles").

    Guards keep this conservative: an empty or ``uncategorized`` category
    strips nothing, and a name that would drop below two words (or keep only
    filler such as the ``_media_asset`` padding) is returned unchanged - the
    result is never empty, and the first/subject word always survives because
    the whole original is kept.

    Args:
        name: Staged name (snake_case, no file extension).
        category: The validated category for the asset.

    Returns:
        The name without category words, or the original when stripping
        would leave it too thin.
    """
    words = [word for word in str(name).split("_") if word]
    category_words = set(_tag_words(category)) - {"uncategorized"}
    if not words or not category_words:
        return name
    kept = [
        word
        for word in words
        if not any(_matches_category_word(word, cw) for cw in category_words)
    ]
    # Never thin the name out: a one-word stem (or only filler left, such as
    # sanitize_name's "_media_asset" padding) keeps the original, so the first
    # subject word always survives.
    non_subject = GENERIC_TAG_WORDS
    if len(kept) < 2 or all(word in non_subject for word in kept):
        return name
    return "_".join(kept)


def apply_case_style(name: str, style: str) -> str:
    """Transform a name string to the specified case style.

    Args:
        name: Input name to transform.
        style: One of 'snake_case', 'camelCase', 'kebab-case', 'pascal_case',
               'lowercase', or 'title_case'.

    Returns:
        Name formatted in the requested case style.
    """
    if style == "snake_case":
        return name.lower().replace("-", "_").replace(" ", "_")
    elif style == "camelCase":
        parts = name.replace("-", "_").replace(" ", "_").split("_")
        return parts[0].lower() + "".join(p.capitalize() for p in parts[1:])
    elif style == "kebab-case":
        return name.lower().replace("_", "-").replace(" ", "-")
    elif style == "pascal_case":
        parts = name.replace("-", "_").replace(" ", "_").split("_")
        return "".join(p.capitalize() for p in parts)
    elif style == "lowercase":
        return name.lower().replace("_", "").replace("-", "").replace(" ", "")
    elif style == "title_case":
        parts = name.replace("-", "_").replace(" ", "_").split("_")
        return " ".join(p.capitalize() for p in parts if p)
    else:
        return name


def truncate_filename(name: str, max_chars: int) -> str:
    """Truncate a filename stem to max_chars, stripping trailing separators.

    Args:
        name: Filename stem to truncate.
        max_chars: Maximum character count; 0 or negative means no limit.

    Returns:
        Possibly truncated name with trailing underscores/hyphens removed.
    """
    if max_chars <= 0 or len(name) <= max_chars:
        return name
    return name[:max_chars].rstrip("_-")


def _template_date() -> str:
    """Return today's date in ISO format for use in naming templates."""
    return datetime.date.today().isoformat()


def apply_naming_template(template_string: str, asset_data: dict[str, Any]) -> str:
    """Apply a naming template by substituting placeholders from asset data.

    Args:
        template_string: Template with {category}, {topic}, {description}, {date}.
        asset_data: Dictionary containing asset metadata keys.

    Returns:
        Formatted filename stem, or the fallback name if template produces nothing.
    """
    category = asset_data.get('category', 'uncategorized')
    topic = asset_data.get('topic', '') or ''
    description = asset_data.get('description', '') or ''
    fallback = asset_data.get('new_filename', '')

    if not topic and not description:
        # Strip category prefix from fallback if present
        if fallback.lower().startswith(category.lower() + "_"):
            fallback = fallback[len(category) + 1:]
        return fallback

    result = template_string
    result = result.replace("{category}", category)
    result = result.replace("{topic}", topic)
    result = result.replace("{description}", description)
    result = result.replace("{date}", _template_date())

    while "__" in result:
        result = result.replace("__", "_")
    while "--" in result:
        result = result.replace("--", "-")
    result = result.strip("_-")

    if not result or result == template_string:
        return fallback

    return result


# ---------------------------------------------------------------------------
# Preview colour / detail checks
#
# The vision model cannot always be trusted on colour (a pink heart renamed
# "red"). These helpers read the preview pixels instead: cheap, pure, no AI
# call, so the analysis route can flag a likely mistake for human review
# without blocking the run.
# ---------------------------------------------------------------------------

# Small vocabulary the detector can return. "black" is deliberately absent:
# an overlay that is mostly black has no visible colour and returns None.
COLOUR_VOCABULARY = (
    "red",
    "pink",
    "magenta",
    "orange",
    "yellow",
    "green",
    "teal",
    "cyan",
    "blue",
    "violet",
    "purple",
    "white",
    "grey",
)

# A pixel dimmer than this on every channel is treated as background: video
# overlays and glows sit on black, and counting that black would let a mostly
# empty frame claim a colour.
_VISIBLE_CHANNEL_MIN = 40
# ... and if barely anything is visible, claim nothing at all.
_MIN_VISIBLE_PIXELS = 16
_MIN_VISIBLE_FRACTION = 0.02

# Hue histogram: 12 buckets of 30 degrees, each pixel weighted by
# saturation x brightness. A frame whose winning bucket holds no more than
# half of that weight is genuinely multi-coloured and gets no colour name.
_HUE_BUCKET_COUNT = 12
_HUE_BUCKET_DEGREES = 360.0 / _HUE_BUCKET_COUNT
_DOMINANT_SHARE_MIN = 0.5
# A hue family counts as "present" for the multi-colour detector from a
# quarter of the weighted pixels: a two-colour gradient splits roughly in half,
# while noise on a single-colour frame stays far below this.
_HUE_FAMILY_SHARE_MIN = 0.25

# Luminance variance under which a frame counts as flat/empty (no detail).
_FLAT_VARIANCE_THRESHOLD = 20.0

# Pairs a human would call a real mistake in either direction. Anything else
# (green vs blue, red vs orange) is too subjective to flag.
# cyan <-> blue is deliberately NOT here: they are adjacent hues (measured
# frames put cyan at ~172-204 degrees and blue at ~214-221) and real cyan
# frames were flagged in both directions, so a mismatch is not confident.
_CONFUSABLE_COLOUR_PAIRS = (
    frozenset({"pink", "red"}),
    frozenset({"magenta", "purple"}),
    frozenset({"orange", "yellow"}),
)
# Neutral words never produce a review reason, whatever the frame shows.
_NEUTRAL_COLOUR_WORDS = frozenset({"black", "white", "grey"})


def _preview_pixels(preview_b64: str) -> list[tuple[int, int, int]] | None:
    """Decode a base64 JPEG/PNG preview into a small RGB pixel list.

    Returns None for an empty payload, a data: URI with no data, undecodable
    bytes, or a text preview (documents/audio), so callers can treat "no
    picture" and "could not read it" the same way.
    """
    if not preview_b64:
        return None
    payload = str(preview_b64).strip()
    if payload.startswith("data:"):
        _, _, payload = payload.partition(",")
    try:
        raw = base64.b64decode(payload, validate=False)
    except (ValueError, TypeError):
        return None
    try:
        from PIL import Image  # lazy: only visual assets ever need it

        with Image.open(io.BytesIO(raw)) as image:
            small = image.convert("RGB")
            small.thumbnail((64, 64))
            # tobytes() avoids the deprecated Image.getdata() API.
            packed = small.tobytes()
            return [
                (packed[i], packed[i + 1], packed[i + 2])
                for i in range(0, len(packed), 3)
            ]
    except Exception:
        return None


def _classify_colour(hue: float, saturation: float, value: float) -> str:
    """Map a mean HSV colour to one name from COLOUR_VOCABULARY."""
    if saturation < 0.12:
        return "white" if value >= 0.7 else "grey"
    if hue < 15 or hue >= 345:
        # Light, washed-out red reads as pink to a human.
        return "pink" if value >= 0.75 and saturation <= 0.55 else "red"
    if hue < 40:
        return "orange"
    if hue < 70:
        return "yellow"
    if hue < 160:
        return "green"
    if hue < 185:
        # Teal and cyan share a hue; a bright pixel is cyan, a muted one teal.
        return "cyan" if value >= 0.75 else "teal"
    if hue < 205:
        return "cyan"
    if hue < 245:
        return "blue"
    if hue < 265:
        return "violet"
    if hue < 290:
        return "purple"
    if hue < 325:
        # Magenta and purple share a hue; brightness is what separates them.
        return "purple" if value < 0.75 else "magenta"
    return "pink"


def _hue_histogram(
    pixels: list[tuple[int, int, int]],
) -> tuple[list[float], list[float], list[float], list[float], int, float] | None:
    """Weighted hue-bucket histogram shared by the colour detectors.

    Near-black pixels are skipped (overlays sit on black) and every remaining
    pixel adds saturation x brightness to its 30-degree hue bucket, with the
    hue/saturation/value sums kept for a per-bucket mean.

    Returns ``(weights, hue_sums, sat_sums, val_sums, visible, val_total)`` or
    None when too few visible pixels exist to judge the frame.
    """
    weights = [0.0] * _HUE_BUCKET_COUNT
    hue_sums = [0.0] * _HUE_BUCKET_COUNT
    sat_sums = [0.0] * _HUE_BUCKET_COUNT
    val_sums = [0.0] * _HUE_BUCKET_COUNT
    visible = 0
    val_total = 0.0
    for r, g, b in pixels:
        if max(r, g, b) < _VISIBLE_CHANNEL_MIN:
            continue
        hue, saturation, value = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
        hue_deg = hue * 360.0
        weight = saturation * value
        bucket = min(int(hue_deg / _HUE_BUCKET_DEGREES), _HUE_BUCKET_COUNT - 1)
        weights[bucket] += weight
        hue_sums[bucket] += hue_deg * weight
        sat_sums[bucket] += saturation * weight
        val_sums[bucket] += value * weight
        val_total += value
        visible += 1
    if visible < _MIN_VISIBLE_PIXELS or visible / len(pixels) < _MIN_VISIBLE_FRACTION:
        return None
    return weights, hue_sums, sat_sums, val_sums, visible, val_total


def detect_dominant_colour(preview_b64: str) -> str | None:
    """Return the dominant colour name of a preview, or None when uncertain.

    Near-black pixels are ignored (overlays are mostly black). The remaining
    pixels are bucketed into ``_HUE_BUCKET_COUNT`` hue buckets weighted by
    saturation x brightness and the heaviest bucket wins. Averaging hues
    instead would blend a red subject with warm highlights into pink (and the
    reverse), so a histogram keeps each hue family separate. The winner must
    also own more than half of the weighted pixels: a balanced two-colour
    frame is not confidently one colour, and returns None. A black frame
    never claims "black" because nothing is visible.
    """
    pixels = _preview_pixels(preview_b64)
    if not pixels:
        return None
    histogram = _hue_histogram(pixels)
    if histogram is None:
        return None
    weights, hue_sums, sat_sums, val_sums, visible, val_total = histogram
    weight_total = sum(weights)
    if weight_total <= 0.0:
        # Achromatic frame (grey/white): no hue carries weight, so classify
        # by brightness alone.
        return _classify_colour(0.0, 0.0, val_total / visible)
    best = max(range(_HUE_BUCKET_COUNT), key=lambda index: weights[index])
    if weights[best] / weight_total <= _DOMINANT_SHARE_MIN:
        return None
    return _classify_colour(
        hue_sums[best] / weights[best],
        sat_sums[best] / weights[best],
        val_sums[best] / weights[best],
    )


def dominant_colours(preview_b64: str, limit: int = 2) -> list[str]:
    """Return the strongest colour families of a preview, strongest first.

    A gradient overlay (a pink-to-cyan wing) has no majority hue, so the
    single-colour detector stays silent while both wings are obvious to a
    human. Every hue bucket holding at least ``_HUE_FAMILY_SHARE_MIN`` of the
    weighted visible pixels is classified with the same vocabulary and
    de-duplicated by name, capped at ``limit``. The share ordering makes the
    first entry the primary family whenever :func:`detect_dominant_colour`
    has one.

    Achromatic frames (grey/white) and black or unreadable previews return
    ``[]``: there is no hue family to name.
    """
    pixels = _preview_pixels(preview_b64)
    if not pixels or limit <= 0:
        return []
    histogram = _hue_histogram(pixels)
    if histogram is None:
        return []
    weights, hue_sums, sat_sums, val_sums, _visible, _val_total = histogram
    weight_total = sum(weights)
    if weight_total <= 0.0:
        return []
    families: list[str] = []
    for index in sorted(range(_HUE_BUCKET_COUNT), key=lambda i: weights[i], reverse=True):
        if weights[index] / weight_total < _HUE_FAMILY_SHARE_MIN:
            break
        name = _classify_colour(
            hue_sums[index] / weights[index],
            sat_sums[index] / weights[index],
            val_sums[index] / weights[index],
        )
        if name not in families:
            families.append(name)
        if len(families) >= limit:
            break
    return families


def _colour_words_in(text: str) -> set[str]:
    """Colour names mentioned in free text (filename/tags), gray normalised."""
    words = set(re.findall(r"[a-z]+", str(text).lower()))
    found = {w for w in words if w in COLOUR_VOCABULARY}
    if "gray" in words:
        found.add("grey")
    return found


def _detected_families(detected: str | list[str] | None) -> list[str]:
    """Normalise a detector result (one name or several) into a clean list."""
    if detected is None:
        return []
    values = [detected] if isinstance(detected, str) else list(detected)
    families: list[str] = []
    for value in values:
        name = str(value or "").strip().lower()
        if name and name not in families:
            families.append(name)
    return families


def colour_conflict(name_text: str, detected: str | list[str] | None) -> str | None:
    """Flag a confident colour mismatch between generated text and the frame.

    ``detected`` is one colour name or the list from
    :func:`dominant_colours`. A name may list several colours
    ("red_pink"): as long as one of them matches ANY detected family the name
    is not wrong, so only a name whose colour words all disagree can be
    flagged. Only the pairs in _CONFUSABLE_COLOUR_PAIRS are reported, both
    directions, and never for black/white/grey or when detection returned
    nothing. Returns a human-readable reason, or None when the name agrees
    (or is not specific).
    """
    families = [
        family
        for family in _detected_families(detected)
        if family not in _NEUTRAL_COLOUR_WORDS
    ]
    if not families:
        return None
    named = _colour_words_in(name_text)
    if not named or named.intersection(families):
        return None
    looks = " and ".join(families)
    for word in sorted(named - _NEUTRAL_COLOUR_WORDS):
        if any(
            frozenset({word, family}) in _CONFUSABLE_COLOUR_PAIRS
            for family in families
        ):
            return f"colour: name says {word}, frame looks {looks}"
    return None


def preview_is_flat(preview_b64: str, threshold: float = _FLAT_VARIANCE_THRESHOLD) -> bool:
    """True when a preview has almost no luminance detail (blank/flat frame).

    A cheap variance check over the decoded preview - the video/asset is never
    re-read. Undecodable or empty previews return False: "cannot tell" must
    not turn into a review flag.
    """
    pixels = _preview_pixels(preview_b64)
    if not pixels:
        return False
    total = len(pixels)
    lum_sum = 0.0
    lum_sq_sum = 0.0
    for r, g, b in pixels:
        luminance = 0.299 * r + 0.587 * g + 0.114 * b
        lum_sum += luminance
        lum_sq_sum += luminance * luminance
    mean = lum_sum / total
    variance = max(0.0, lum_sq_sum / total - mean * mean)
    return variance < threshold
