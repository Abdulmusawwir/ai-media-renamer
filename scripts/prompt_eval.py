"""Score a model's naming output against the prompt's own invariants.

The prompt asks the model for short snake_case names, tags that do not repeat
the category, concrete (never generic) words, a non-empty summary and honest
colour words. Nothing checked those rules, so a bad batch looked fine until a
human read every row. This script runs one launcher profile over real media
(reusing ``scripts/model_matrix.py`` for selection, activation and event
recording) and flags every staged asset that breaks a rule.

The checks are pure functions over one staged asset dict plus the allowed
category list - no model, no server, no config - so they are cheap to unit test
and can be reused by any future evaluation front-end.

Examples::

    python scripts/prompt_eval.py --match "qwen3-vl 8b" --path D:\\media\\clips
    python scripts/prompt_eval.py --match "35b" --path D:\\media --limit 5 \\
        --out eval.json
    python scripts/prompt_eval.py --match "35b" --path D:\\media \\
        --expect labels.json

``labels.json`` maps a file name to labelled checks::

    {"clip.mp4": {"category": "landscapes_broll",
                  "must_include": ["forest"],
                  "must_not_include": ["city"]}}
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# The naming leaf module has no config/server side effects, so the checks can
# use the exact colour logic the app uses without importing the engine facade.
from engine_naming import colour_conflict, detect_dominant_colour  # noqa: E402

NAME_MAX_CHARS = 60
NAME_ALLOWED = re.compile(r"^[a-z0-9_]+$")
FILLER_SUFFIXES = frozenset({"fx", "vfx", "effect"})
GENERIC_TAG_WORDS = frozenset({"abstract", "background", "video", "clip", "image"})
BAD_SUMMARY_PREFIXES = ("the asset", "this image", "the footage")
MAX_TAGS = 8


def _words(text: str) -> list[str]:
    """Lowercase alphanumeric words of ``text`` (underscores separate too)."""
    return [word for word in re.split(r"[^a-z0-9]+", str(text).lower()) if word]


def _category_words(category: str) -> set[str]:
    return set(_words(category))


def staged_preview(asset: dict) -> str:
    """The preview image carried by a staged asset, if any."""
    return str(asset.get("preview") or asset.get("base64_data") or "")


def check_asset(asset: dict, allowed_categories) -> list[str]:
    """Return every invariant violation of one staged asset.

    Pure: it reads only the asset dict and the allowed category list. Colour
    checking runs only when the asset carries a decodable preview.

    Args:
        asset: A staging row (``staged_name``, ``category``, ``tags``,
            ``summary`` and optionally ``preview``/``base64_data``).
        allowed_categories: Categories accepted for the active profile.
    """
    violations: list[str] = []
    allowed = {str(category) for category in (allowed_categories or ())}
    category = str(asset.get("category") or "")
    category_words = _category_words(category)

    name = str(asset.get("staged_name") or "")
    if not name:
        violations.append("name: empty")
    else:
        if not NAME_ALLOWED.match(name):
            violations.append(f"name: only a-z, 0-9 and _ allowed in {name!r}")
        if len(name) > NAME_MAX_CHARS:
            violations.append(f"name: {len(name)} chars (max {NAME_MAX_CHARS})")
        words = _words(name)
        repeated = sorted({word for word in words if words.count(word) > 1})
        if repeated:
            violations.append(f"name: repeats word(s) {', '.join(repeated)}")
        shared = sorted(set(words) & category_words)
        if shared:
            violations.append(f"name: repeats category word(s) {', '.join(shared)}")
        if words and words[-1] in FILLER_SUFFIXES:
            violations.append(f"name: filler suffix '{words[-1]}'")

    tags = asset.get("tags") or []
    if not isinstance(tags, list):
        violations.append("tags: not a list")
        tags = []
    if len(tags) > MAX_TAGS:
        violations.append(f"tags: {len(tags)} tags (max {MAX_TAGS})")
    seen: set[str] = set()
    for raw_tag in tags:
        tag = str(raw_tag)
        if not tag:
            violations.append("tags: empty tag")
            continue
        if tag != tag.lower():
            violations.append(f"tags: {tag!r} is not lowercase")
        lowered = tag.lower()
        if lowered in seen:
            violations.append(f"tags: duplicate {tag!r}")
        seen.add(lowered)
        tag_words = set(_words(tag))
        shared = sorted(tag_words & category_words)
        if shared:
            violations.append(f"tags: {tag!r} repeats category word(s) {', '.join(shared)}")
        generic = sorted(tag_words & GENERIC_TAG_WORDS)
        if generic:
            violations.append(f"tags: {tag!r} is generic filler ({', '.join(generic)})")

    if category not in allowed:
        violations.append(f"category: {category!r} is not in the allowed list")

    summary = str(asset.get("summary") or "").strip()
    if not summary:
        violations.append("summary: empty")
    else:
        lowered_summary = summary.lower()
        for prefix in BAD_SUMMARY_PREFIXES:
            if lowered_summary.startswith(prefix):
                violations.append(f"summary: starts with generic {prefix!r}")
                break

    preview = staged_preview(asset)
    if preview:
        name_text = " ".join([name, *(str(tag) for tag in tags)])
        conflict = colour_conflict(name_text, detect_dominant_colour(preview))
        if conflict:
            violations.append(conflict)

    return violations


def check_expectations(asset: dict, expected: dict) -> list[str]:
    """Return labelled-check violations for one asset.

    ``category`` is compared exactly, ``must_include``/``must_not_include``
    are case-insensitive substrings of the staged name.
    """
    if not isinstance(expected, dict):
        return ["expect: mapping is not an object"]
    violations: list[str] = []
    if "category" in expected and asset.get("category") != expected["category"]:
        violations.append(
            f"expect: category {asset.get('category')!r} != {expected['category']!r}"
        )
    name = str(asset.get("staged_name") or "").lower()
    for token in expected.get("must_include") or []:
        if str(token).lower() not in name:
            violations.append(f"expect: name misses {token!r}")
    for token in expected.get("must_not_include") or []:
        if str(token).lower() in name:
            violations.append(f"expect: name contains {token!r}")
    return violations


def load_expectations(path: str | Path) -> dict:
    """Read an ``--expect`` JSON mapping (file name -> labelled checks)."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a JSON object of file name -> checks")
    return data


def evaluate_assets(
    assets,
    categories_for=None,
    allowed_categories=(),
    expectations: dict | None = None,
) -> list[dict]:
    """Check each staged asset; returns one row per asset with its violations.

    ``categories_for`` (optional callable asset -> category list) lets a mixed
    batch use each asset's own profile; otherwise ``allowed_categories`` is
    used for every asset.
    """
    expectations = expectations or {}
    rows: list[dict] = []
    for asset in assets:
        allowed = (
            categories_for(asset) if categories_for is not None else allowed_categories
        )
        violations = list(check_asset(asset, allowed))
        name = str(asset.get("original_name") or Path(str(asset.get("original_path") or "")).name)
        expected = expectations.get(name)
        labelled = check_expectations(asset, expected) if expected is not None else []
        rows.append(
            {
                "name": name,
                "path": asset.get("original_path"),
                "staged_name": asset.get("staged_name"),
                "category": asset.get("category"),
                "tags": list(asset.get("tags") or []),
                "summary": asset.get("summary") or "",
                "violations": violations,
                "expectations": labelled,
                "clean": not violations and not labelled,
            }
        )
    return rows


def score_rows(rows) -> dict:
    """Totals for the final line: assets, clean assets and all violations."""
    rows = list(rows)
    clean = sum(1 for row in rows if row.get("clean"))
    violations = sum(
        len(row.get("violations") or []) + len(row.get("expectations") or [])
        for row in rows
    )
    return {"assets": len(rows), "clean": clean, "violations": violations}


def score_line(totals: dict) -> str:
    """``9/10 assets clean, 3 violations`` for the CLI and the report."""
    return (
        f"{totals['clean']}/{totals['assets']} assets clean, "
        f"{totals['violations']} violations"
    )


# ---------------------------------------------------------------------------
# Runner (reuses scripts/model_matrix.py)
# ---------------------------------------------------------------------------

def _load_model_matrix():
    """Import ``scripts/model_matrix.py`` by path (scripts/ is not a package)."""
    if "model_matrix" in sys.modules:
        return sys.modules["model_matrix"]
    spec = importlib.util.spec_from_file_location(
        "model_matrix", ROOT / "scripts" / "model_matrix.py"
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("could not load scripts/model_matrix.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["model_matrix"] = module
    spec.loader.exec_module(module)
    return module


def _run(args: argparse.Namespace) -> int:
    model_matrix = _load_model_matrix()
    engine = model_matrix._engine()
    profile = model_matrix.match_profile(engine.discover_llamacpp_launchers(), args.match)
    files = model_matrix.collect_files(
        model_matrix.expand_paths(args.path), "auto", args.limit
    )
    if not files:
        print("No supported media files matched the selection.", file=sys.stderr)
        return 2

    from server.routes.analysis import run_analysis

    activation = model_matrix.activate_profile(profile)
    recorder = model_matrix.AssetRecorder()
    restore = model_matrix._install_ai_timers(recorder)
    settings = {
        "template_string": None,
        "case_style": engine.DEFAULT_CASE_STYLE,
        "max_chars": engine.DEFAULT_MAX_FILENAME_CHARS,
    }
    print(f"Analyzing {len(files)} file(s) with '{profile['name']}' ...", flush=True)
    try:
        staging = run_analysis(
            [str(path) for path in files], None, settings, send_cb=recorder.send
        )
    finally:
        restore()
        engine.stop_llamacpp_server()

    expectations = load_expectations(args.expect) if args.expect else {}
    rows = evaluate_assets(
        staging,
        categories_for=lambda asset: engine.get_profile_categories(
            asset.get("profile") or engine.get_active_profile()
        ),
        expectations=expectations,
    )
    totals = score_rows(rows)

    print("", flush=True)
    for row in rows:
        problems = [*(row["violations"]), *(row["expectations"])]
        if not problems:
            continue
        print(f"{row['name']}: {row['staged_name']} [{row['category']}]", flush=True)
        for problem in problems:
            print(f"  - {problem}", flush=True)
    print(score_line(totals), flush=True)

    if args.out:
        report = {
            "profile": model_matrix.profile_summary(profile),
            "activation": activation,
            "assets": rows,
            "score": totals,
        }
        out = Path(args.out).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(f"Wrote {out}", flush=True)
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Score one local model's naming output against the prompt invariants.",
    )
    parser.add_argument(
        "--match", required=True,
        help="case-insensitive substring of a launcher profile name",
    )
    parser.add_argument(
        "--path", action="append", default=[], required=True,
        help="folder or file to analyze; repeat it or separate values with commas",
    )
    parser.add_argument("--limit", type=int, default=None, help="cap the number of assets")
    parser.add_argument("--out", default=None, help="JSON report path (optional)")
    parser.add_argument(
        "--expect", default=None,
        help="JSON mapping file name -> {category, must_include, must_not_include}",
    )
    parser.add_argument(
        "--data-dir", default=None,
        help="reuse this data folder instead of a throwaway one (kept, not deleted)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    # Same isolation as model_matrix: point AMR_DATA_DIR somewhere safe BEFORE
    # engine is imported (it reads the env at import time).
    created_data_dir: Path | None = None
    if args.data_dir:
        data_dir = Path(args.data_dir).expanduser()
        data_dir.mkdir(parents=True, exist_ok=True)
    else:
        data_dir = Path(tempfile.mkdtemp(prefix="amr-prompt-eval-"))
        created_data_dir = data_dir
    os.environ["AMR_DATA_DIR"] = str(data_dir)

    try:
        return _run(args)
    except Exception as exc:  # model_matrix.ProfileError and real failures
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        if created_data_dir is not None:
            shutil.rmtree(created_data_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
