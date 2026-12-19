"""Run one local model over a real media folder and record what it produced.

A throwaway comparison script, kept because it answers the only question that
matters when picking a local model: how does it actually name *my* files, and
how long does it take? It activates a llama.cpp launcher profile through the
app's own activation worker, runs the real analysis pipeline, and writes a
JSON report with per-asset prep/AI seconds plus the staged name, category,
tags, summary or error text.

Everything is isolated: unless ``--data-dir`` is given, the run happens under a
throwaway ``AMR_DATA_DIR`` (removed afterwards), so the user's config, sessions
and staging drafts are never touched. Input media is only ever read.

Example::

    python scripts/model_matrix.py --match "qwen3-vl 8b" --path D:\\media\\clips \\
        --kind vision --limit 5 --out qwen8b.json

Dry run (prints the matched profile and the selected files, loads no model)::

    python scripts/model_matrix.py --match qwen --path D:\\media --dry-run
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Asset kinds that take the vision path vs. the text path, mirroring the app's
# classification (see server/routes/analysis.py::_classify).
VISION_KINDS = frozenset({"image", "video"})
TEXT_KINDS = frozenset({"document", "spreadsheet", "audio"})


class ProfileError(RuntimeError):
    """The requested launcher profile cannot be used."""


def _engine():
    """Import engine late, after ``main`` has pointed AMR_DATA_DIR somewhere safe."""
    import engine

    return engine


# ---------------------------------------------------------------------------
# Input selection
# ---------------------------------------------------------------------------

def expand_paths(values: list[str] | None) -> list[Path]:
    """Flatten repeated / comma-separated ``--path`` values into paths."""
    paths: list[Path] = []
    for value in values or []:
        for part in str(value).split(","):
            part = part.strip().strip('"').strip("'")
            if part:
                paths.append(Path(part).expanduser())
    return paths


def _supported_extensions() -> set[str]:
    """Every media extension the app understands, from the engine's own lists."""
    engine = _engine()
    groups = (
        engine.VIDEO_EXTENSIONS,
        engine.IMAGE_EXTENSIONS,
        engine.AUDIO_EXTENSIONS,
        engine.SPREADSHEET_EXTENSIONS,
        engine.DOCUMENT_EXTENSIONS,
    )
    return {str(ext).lower() for group in groups for ext in group}


def collect_files(paths: list[Path], kind: str = "auto", limit: int | None = None) -> list[Path]:
    """Resolve inputs into a deterministic, filtered media list.

    Folders are walked recursively and only extensions the app understands are
    kept. ``kind`` narrows the result:

    * ``vision`` - images and videos;
    * ``document`` - everything the app sends down the text path (documents,
      spreadsheets and audio);
    * ``auto`` - no narrowing.

    ``limit`` caps the count after filtering. Inputs are never modified.
    """
    engine = _engine()
    supported = _supported_extensions()
    found: list[Path] = []
    seen: set[str] = set()
    for raw in paths:
        path = Path(raw)
        if path.is_dir():
            candidates = sorted(path.rglob("*"), key=lambda p: str(p).lower())
        else:
            candidates = [path]
        for candidate in candidates:
            if not candidate.is_file() or candidate.suffix.lower() not in supported:
                continue
            asset_kind = engine.asset_kind(candidate)
            if kind == "vision" and asset_kind not in VISION_KINDS:
                continue
            if kind == "document" and asset_kind not in TEXT_KINDS:
                continue
            key = os.path.normcase(os.path.abspath(candidate))
            if key in seen:
                continue
            seen.add(key)
            found.append(candidate)
    found.sort(key=lambda p: str(p).lower())
    if limit is not None:
        found = found[: max(0, limit)]
    return found


# ---------------------------------------------------------------------------
# Profile matching
# ---------------------------------------------------------------------------

def match_profile(profiles: list[dict], needle: str) -> dict:
    """Return the first *available* launcher profile whose name contains ``needle``.

    Matching is case-insensitive. Unavailable profiles (their GGUF is gone) are
    rejected by name, and a miss lists what is available so the user can copy a
    real name instead of guessing.
    """
    needle = (needle or "").strip().lower()
    matches = [
        profile for profile in profiles
        if needle and needle in str(profile.get("name") or "").lower()
    ]
    if not matches:
        names = ", ".join(sorted(str(p.get("name") or "?") for p in profiles)) or "(none found)"
        raise ProfileError(f"no launcher profile matches '{needle}'. Available: {names}")
    for profile in matches:
        if profile.get("available", True):
            return profile
    raise ProfileError(
        f"launcher profile '{matches[0]['name']}' is unavailable (model file missing)"
    )


def profile_summary(profile: dict) -> dict:
    """The report's profile block: what was loaded and with which flags."""
    return {
        "id": profile.get("id"),
        "name": profile.get("name"),
        "model_path": profile.get("model_path"),
        "mmproj_path": profile.get("mmproj_path"),
        "ctx": profile.get("ctx"),
        "extra_args": profile.get("extra_args") or "",
        "vision": bool(profile.get("vision")),
    }


# ---------------------------------------------------------------------------
# Per-asset recording and the report
# ---------------------------------------------------------------------------

class AssetRecorder:
    """Collect per-asset timings and outcomes from the analysis event stream.

    ``run_analysis`` emits ``asset_started`` then ``asset_analyzed`` or
    ``asset_error`` per file. The AI timer hooks mark when the model call
    starts and ends, so ``prep`` (extraction) seconds and ``ai`` seconds are
    measured separately instead of inferred from the asset's total duration.
    Also prints the progress lines the CLI shows.
    """

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._rows: dict[int, dict] = {}
        self._order: list[int] = []
        self._current: dict | None = None
        self._ai_started: float | None = None

    def send(self, event: dict) -> None:
        """``send_cb`` for run_analysis: record the event, then print it."""
        self._record(event)
        self._print(event)

    def _record(self, event: dict) -> None:
        kind = event.get("type")
        index = event.get("index")
        if kind == "asset_started":
            row = {
                "path": event.get("path") or "",
                "name": event.get("name") or "",
                "kind": event.get("kind") or "",
                "started": self._clock(),
                "prep_seconds": None,
                "ai_seconds": 0.0,
                "error": None,
            }
            self._rows[index] = row
            self._order.append(index)
            self._current = row
        elif kind in ("asset_analyzed", "asset_error"):
            row = self._rows.get(index) or self._current
            if row is None:
                return
            if row["prep_seconds"] is None:
                row["prep_seconds"] = self._clock() - row["started"]
            if kind == "asset_error":
                row["error"] = str(event.get("error") or "analysis failed")
            self._current = None

    def _print(self, event: dict) -> None:
        kind = event.get("type")
        if kind == "asset_started":
            print(
                f"[{event.get('index')}/{event.get('total')}] {event.get('name')} "
                f"({event.get('kind')}) ...",
                flush=True,
            )
        elif kind == "asset_analyzed":
            asset = event.get("asset") or {}
            row = self._rows.get(event.get("index")) or {}
            tags = ", ".join(asset.get("tags") or [])
            print(
                f"    -> {asset.get('staged_name')} [{asset.get('category')}]"
                f"{' tags: ' + tags if tags else ''}"
                f"  prep {float(row.get('prep_seconds') or 0):.1f}s"
                f" ai {float(row.get('ai_seconds') or 0):.1f}s",
                flush=True,
            )
        elif kind == "asset_error":
            print(f"    !! {event.get('name')}: {event.get('error')}", flush=True)
        elif kind == "error":
            print(f"ERROR: {event.get('detail')}", flush=True)

    def ai_started(self) -> None:
        if self._current is None or self._ai_started is not None:
            return
        now = self._clock()
        if self._current["prep_seconds"] is None:
            self._current["prep_seconds"] = now - self._current["started"]
        self._ai_started = now

    def ai_finished(self) -> None:
        if self._current is None or self._ai_started is None:
            return
        self._current["ai_seconds"] += self._clock() - self._ai_started
        self._ai_started = None

    def rows(self) -> list[dict]:
        """Finished rows in input order, seconds rounded for the report."""
        result = []
        for index in self._order:
            row = self._rows[index]
            result.append({
                "path": row["path"],
                "name": row["name"],
                "kind": row["kind"],
                "prep_seconds": round(float(row["prep_seconds"] or 0.0), 3),
                "ai_seconds": round(float(row["ai_seconds"]), 3),
                "error": row["error"],
            })
        return result


def build_report(
    profile: dict,
    activation: dict,
    rows: list[dict],
    staging: list[dict],
    run_seconds: float | None = None,
) -> dict:
    """Assemble the JSON report from recorded rows and the staged assets.

    Pure: ``rows`` carries timings/errors, ``staging`` carries the model's
    output per file, and they are joined on ``original_path``.
    """
    staged_by_path = {str(asset.get("original_path") or ""): asset for asset in staging}
    assets = []
    for row in rows:
        staged = staged_by_path.get(row.get("path") or "", {})
        assets.append({
            "path": row.get("path"),
            "name": row.get("name"),
            "kind": row.get("kind"),
            "prep_seconds": row.get("prep_seconds"),
            "ai_seconds": row.get("ai_seconds"),
            "staged_name": staged.get("staged_name"),
            "category": staged.get("category"),
            "tags": list(staged.get("tags") or []),
            "summary": staged.get("summary") or "",
            "profile": staged.get("profile"),
            "error": row.get("error"),
        })
    ok = sum(1 for asset in assets if not asset["error"])
    totals = {
        "assets": len(assets),
        "ok": ok,
        "failed": len(assets) - ok,
        "prep_seconds": round(sum(float(a["prep_seconds"] or 0) for a in assets), 3),
        "ai_seconds": round(sum(float(a["ai_seconds"] or 0) for a in assets), 3),
    }
    if run_seconds is not None:
        totals["run_seconds"] = round(run_seconds, 3)
    return {
        "profile": profile_summary(profile),
        "activation": activation,
        "assets": assets,
        "totals": totals,
    }


# ---------------------------------------------------------------------------
# Real run
# ---------------------------------------------------------------------------

def _install_ai_timers(recorder: AssetRecorder):
    """Wrap the engine's analyze functions so the recorder can time them.

    ``run_analysis`` looks the functions up on ``engine`` for every asset, so
    swapping the module attributes is enough. Returns a callable that puts the
    originals back.
    """
    engine = _engine()
    originals = {}
    for name in ("analyze_asset_with_ai", "analyze_document_with_ai"):
        original = getattr(engine, name)
        originals[name] = original

        def timed(*args, _fn=original, **kwargs):
            recorder.ai_started()
            try:
                return _fn(*args, **kwargs)
            finally:
                recorder.ai_finished()

        setattr(engine, name, timed)

    def restore() -> None:
        for name, original in originals.items():
            setattr(engine, name, original)

    return restore


def activate_profile(profile: dict) -> dict:
    """Load ``profile`` through the app's own activation worker.

    The HTTP route only starts a thread; calling the worker directly keeps the
    script linear (one model at a time) while using the exact same load /
    restart / rollback path as the app.
    """
    from server.routes.models import _activation_snapshot, _run_activation
    from server.schemas import ModelActivateRequest

    ctx = profile.get("ctx") or "default"
    print(f"Activating {profile['name']} ({ctx} ctx) - this can take minutes ...", flush=True)
    started = time.monotonic()
    _run_activation(ModelActivateRequest(profile_id=profile["id"]))
    status = _activation_snapshot()
    seconds = round(time.monotonic() - started, 3)
    print(f"Activation {status.state}: {status.message} ({seconds:.1f}s)", flush=True)
    if status.state != "done":
        raise RuntimeError(f"model activation failed: {status.message}")
    return {"state": status.state, "message": status.message, "seconds": seconds}


def _run(args: argparse.Namespace) -> int:
    engine = _engine()
    profile = match_profile(engine.discover_llamacpp_launchers(), args.match)
    files = collect_files(expand_paths(args.path), args.kind, args.limit)

    if args.dry_run:
        vision = "vision" if profile.get("vision") else "text"
        print(
            f"Matched profile: {profile['name']} "
            f"({profile.get('ctx') or 'default'} ctx, {vision})",
            flush=True,
        )
        print(f"Would analyze {len(files)} file(s):", flush=True)
        for path in files:
            print(f"  {path}", flush=True)
        return 0

    if not files:
        print("No supported media files matched the selection.", file=sys.stderr)
        return 2

    from server.routes.analysis import run_analysis

    activation = activate_profile(profile)
    recorder = AssetRecorder()
    restore = _install_ai_timers(recorder)
    settings = {
        "template_string": None,
        "case_style": engine.DEFAULT_CASE_STYLE,
        "max_chars": engine.DEFAULT_MAX_FILENAME_CHARS,
    }
    print(f"Analyzing {len(files)} file(s) with '{profile['name']}' ...", flush=True)
    started = time.monotonic()
    try:
        staging = run_analysis(
            [str(path) for path in files], None, settings, send_cb=recorder.send
        )
    finally:
        restore()
        if not args.keep_server:
            engine.stop_llamacpp_server()
    run_seconds = time.monotonic() - started

    report = build_report(profile, activation, recorder.rows(), staging, run_seconds)
    out = Path(args.out).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    totals = report["totals"]
    print(
        f"Wrote {out}: {totals['assets']} asset(s), {totals['ok']} ok, "
        f"{totals['failed']} failed, {totals['run_seconds']:.1f}s",
        flush=True,
    )
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Compare one local llama.cpp model over a media folder.",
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
    parser.add_argument(
        "--kind", choices=("auto", "vision", "document"), default="auto",
        help="auto = every supported file; document = the text path (docs, sheets, audio)",
    )
    parser.add_argument("--out", default="model-matrix.json", help="JSON report path")
    parser.add_argument(
        "--dry-run", action="store_true",
        help="print the matched profile and selected files, load nothing",
    )
    parser.add_argument(
        "--keep-server", action="store_true",
        help="leave the model server running instead of stopping it at the end",
    )
    parser.add_argument(
        "--data-dir", default=None,
        help="reuse this data folder instead of a throwaway one (kept, not deleted)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    # Point the app at an isolated data root BEFORE engine is imported: config,
    # logs, staging drafts and the run journal then land there, never in the
    # user's %APPDATA% profile. engine reads AMR_DATA_DIR at import time, which
    # is why this cannot be done after the first engine import.
    created_data_dir: Path | None = None
    if args.data_dir:
        data_dir = Path(args.data_dir).expanduser()
        data_dir.mkdir(parents=True, exist_ok=True)
    else:
        data_dir = Path(tempfile.mkdtemp(prefix="amr-model-matrix-"))
        created_data_dir = data_dir
    os.environ["AMR_DATA_DIR"] = str(data_dir)
    print(f"Data dir: {data_dir}", flush=True)

    try:
        return _run(args)
    except ProfileError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        if created_data_dir is not None:
            shutil.rmtree(created_data_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
