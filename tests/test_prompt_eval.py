"""Tests for scripts/prompt_eval.py.

The script is loaded from its path (``scripts/`` is not a package), the same
way it would run. Every check is a pure function over a fabricated asset dict,
so no model, server or config is ever touched.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "prompt_eval.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("prompt_eval", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["prompt_eval"] = module
    spec.loader.exec_module(module)
    return module


prompt_eval = _load_script()

ALLOWED = ["abstract_art", "particles_dust"]


def _asset(**patch) -> dict:
    asset = {
        "original_name": "clip.jpg",
        "original_path": r"C:\media\clip.jpg",
        "staged_name": "pink_heart_glow",
        "category": "abstract_art",
        "tags": ["heart", "glow"],
        "summary": "A glowing pink heart on black.",
    }
    asset.update(patch)
    return asset


def _png_b64(colour: tuple[int, int, int]) -> str:
    import base64
    import io

    image_module = pytest.importorskip("PIL.Image")
    image = image_module.new("RGB", (32, 32), (0, 0, 0))
    for x in range(8, 24):
        for y in range(8, 24):
            image.putpixel((x, y), colour)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode()


# ---------------------------------------------------------------------------
# Staged-name invariants
# ---------------------------------------------------------------------------

def test_clean_asset_has_no_violations():
    assert prompt_eval.check_asset(_asset(), ALLOWED) == []


def test_name_must_be_snake_case_ascii():
    violations = prompt_eval.check_asset(_asset(staged_name="Pink-Heart Glow"), ALLOWED)
    assert any(v.startswith("name: only a-z") for v in violations)


def test_name_is_capped_at_60_chars():
    violations = prompt_eval.check_asset(_asset(staged_name="a" * 61), ALLOWED)
    assert any("max 60" in v for v in violations)


def test_name_must_not_repeat_the_category():
    violations = prompt_eval.check_asset(
        _asset(staged_name="abstract_art_glow"), ALLOWED
    )
    assert any("repeats category word" in v for v in violations)


def test_name_must_not_end_with_a_filler_suffix():
    for suffix in ("fx", "vfx", "effect"):
        violations = prompt_eval.check_asset(
            _asset(staged_name=f"heart_glow_{suffix}"), ALLOWED
        )
        assert any("filler suffix" in v for v in violations)


def test_name_must_not_repeat_a_word():
    violations = prompt_eval.check_asset(_asset(staged_name="soft_soft_glow"), ALLOWED)
    assert any("repeats word" in v for v in violations)


# ---------------------------------------------------------------------------
# Tag invariants
# ---------------------------------------------------------------------------

def test_tags_are_capped_at_eight():
    violations = prompt_eval.check_asset(
        _asset(tags=[f"tag{i}" for i in range(9)]), ALLOWED
    )
    assert any("max 8" in v for v in violations)


def test_tags_must_be_lowercase_unique_and_concrete():
    violations = prompt_eval.check_asset(
        _asset(tags=["Heart", "heart", "background", "abstract"]), ALLOWED
    )
    assert any("not lowercase" in v for v in violations)
    assert any("duplicate" in v for v in violations)
    assert any("generic filler" in v for v in violations)
    assert any("repeats category word" in v for v in violations)


# ---------------------------------------------------------------------------
# Category, summary and colour
# ---------------------------------------------------------------------------

def test_category_must_be_allowed():
    violations = prompt_eval.check_asset(_asset(category="music"), ALLOWED)
    assert any("not in the allowed list" in v for v in violations)


def test_summary_must_be_present_and_not_generic():
    assert "summary: empty" in prompt_eval.check_asset(_asset(summary=""), ALLOWED)
    for prefix in ("The asset shows", "This image shows", "The footage shows"):
        violations = prompt_eval.check_asset(_asset(summary=f"{prefix} a heart."), ALLOWED)
        assert any("starts with generic" in v for v in violations)


def test_colour_conflict_is_a_violation_only_when_a_preview_exists():
    pink = _png_b64((255, 105, 180))
    with_preview = _asset(
        staged_name="red_heart_glow", tags=["red"], base64_data=pink
    )
    violations = prompt_eval.check_asset(with_preview, ALLOWED)
    assert any(v.startswith("colour:") for v in violations)

    # Same words, no preview: nothing to compare against, so nothing is said.
    without_preview = _asset(staged_name="red_heart_glow", tags=["red"])
    assert prompt_eval.check_asset(without_preview, ALLOWED) == []


# ---------------------------------------------------------------------------
# Labelled expectations
# ---------------------------------------------------------------------------

def test_load_expectations_reads_the_mapping(tmp_path):
    path = tmp_path / "labels.json"
    labels = {"clip.jpg": {"category": "abstract_art", "must_include": ["pink"]}}
    path.write_text(json.dumps(labels), encoding="utf-8")
    assert prompt_eval.load_expectations(path) == labels


def test_load_expectations_rejects_a_non_object(tmp_path):
    path = tmp_path / "labels.json"
    path.write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError):
        prompt_eval.load_expectations(path)


def test_check_expectations_compares_category_and_name():
    expected = {
        "category": "particles_dust",
        "must_include": ["city"],
        "must_not_include": ["glow"],
    }
    violations = prompt_eval.check_expectations(_asset(), expected)
    assert any("category" in v for v in violations)
    assert any("misses 'city'" in v for v in violations)
    assert any("contains 'glow'" in v for v in violations)


def test_check_expectations_passes_when_labels_match():
    expected = {"category": "abstract_art", "must_include": ["pink"], "must_not_include": ["city"]}
    assert prompt_eval.check_expectations(_asset(), expected) == []


def test_evaluate_assets_combines_invariants_and_labels():
    rows = prompt_eval.evaluate_assets(
        [_asset()],
        categories_for=lambda asset: ALLOWED,
        expectations={"clip.jpg": {"category": "abstract_art", "must_include": ["pink"]}},
    )
    assert rows[0]["clean"] is True
    assert rows[0]["violations"] == []
    assert rows[0]["expectations"] == []

    totals = prompt_eval.score_rows(rows)
    assert totals == {"assets": 1, "clean": 1, "violations": 0}
    assert prompt_eval.score_line(totals) == "1/1 assets clean, 0 violations"


def test_evaluate_assets_counts_every_violation():
    rows = prompt_eval.evaluate_assets(
        [_asset(staged_name="Abstract_Art_Art", category="abstract_art")],
        allowed_categories=["particles_dust"],
    )
    totals = prompt_eval.score_rows(rows)
    assert totals["clean"] == 0
    assert totals["violations"] >= 3  # charset, repeated word, category words, category
    assert prompt_eval.score_line(totals).endswith("violations")
