"""Naming helpers: category validation, filename sanitizing, case styles, templates.

Leaf module of the engine package split; the engine facade re-exports these
names so callers and tests keep working unchanged.
"""

from __future__ import annotations

import datetime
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
