"""Exact duplicates are analyzed once and staged from the first result.

A real editing pack can hold dozens of byte-identical overlays under
different names; analyzing each copy separately costs minutes per file on a
big local model. ``run_analysis`` groups identical inputs before extraction,
analyzes the first file of a group normally, and stages the rest from that
result with a deterministic ``_dupN`` suffix.
"""

from __future__ import annotations

import engine
from server import deps
from server.routes import analysis as analysis_route

_OK = {
    "ok": True,
    "data": {
        "new_filename": "cat_photo_closeup",
        "tags": ["clip"],
        "suggested_category": "uncategorized",
        "overall_visual_summary": "a clip",
        "topic": "misc",
        "description": "a clip",
    },
}


def _run(tmp_path, monkeypatch, files, analyze=None):
    """Run ``run_analysis`` over ``files`` with the AI and FFmpeg mocked.

    Returns (staged rows, AI payloads, extracted paths, emitted events).
    """
    calls: list[str] = []
    extracts: list[str] = []
    events: list[dict] = []

    def fake_analyze(payload, **kwargs):
        calls.append(payload)
        return analyze(len(calls)) if analyze else _OK

    def fake_extract(path, kind, notices=None):
        extracts.append(str(path))
        return "payload"

    monkeypatch.setattr(engine, "save_config", lambda: None)
    monkeypatch.setattr(engine, "_llamacpp_server_running", lambda: True)
    monkeypatch.setattr(analysis_route, "_extract", fake_extract)
    monkeypatch.setattr(engine, "analyze_asset_with_ai", fake_analyze)
    monkeypatch.setattr(engine, "analyze_document_with_ai", fake_analyze)
    monkeypatch.setattr(deps, "DRAFT_FILE", tmp_path / "staging-draft.json")

    deps.set_active_staging([])
    out = analysis_route.run_analysis(
        [str(path) for path in files], None, {}, send_cb=events.append
    )
    return out, calls, extracts, events


def _pair(tmp_path, payload=b"identical bytes", suffix=".jpg"):
    first = tmp_path / f"first{suffix}"
    second = tmp_path / f"second{suffix}"
    first.write_bytes(payload)
    second.write_bytes(payload)
    return first, second


def test_identical_files_get_one_ai_call_and_two_rows(tmp_path, monkeypatch):
    first, second = _pair(tmp_path)

    out, calls, extracts, events = _run(tmp_path, monkeypatch, [first, second])

    assert len(calls) == 1
    assert len(extracts) == 1  # the copy is never extracted either
    assert [row["original_name"] for row in out] == ["first.jpg", "second.jpg"]
    assert out[1]["original_path"] == str(second)
    assert out[1]["staged_name"] == out[0]["staged_name"] + "_dup2"
    assert "duplicate: identical to first.jpg" in out[1]["review_reasons"]
    # The shared result is copied, not aliased: editing one row's tags must
    # not change the other's.
    assert out[1]["tags"] == out[0]["tags"]
    assert out[1]["tags"] is not out[0]["tags"]
    # Every file still reports progress, in input order.
    analyzed = [e for e in events if e["type"] == "asset_analyzed"]
    assert [e["index"] for e in analyzed] == [1, 2]


def test_same_size_different_bytes_still_two_ai_calls(tmp_path, monkeypatch):
    first = tmp_path / "first.jpg"
    second = tmp_path / "second.jpg"
    first.write_bytes(b"aaaa")
    second.write_bytes(b"bbbb")

    out, calls, _extracts, _events = _run(tmp_path, monkeypatch, [first, second])

    assert len(calls) == 2
    assert len(out) == 2
    assert all("_dup" not in row["staged_name"] for row in out)


def test_identical_bytes_different_kinds_are_not_merged(tmp_path, monkeypatch):
    image = tmp_path / "photo.jpg"
    document = tmp_path / "notes.txt"
    image.write_bytes(b"same bytes")
    document.write_bytes(b"same bytes")

    out, calls, _extracts, _events = _run(tmp_path, monkeypatch, [image, document])

    assert len(calls) == 2
    assert len(out) == 2
    assert all("_dup" not in row["staged_name"] for row in out)


def test_failed_first_file_analyzes_the_copy_normally(tmp_path, monkeypatch):
    first, second = _pair(tmp_path)

    def analyze(call_number):
        if call_number == 1:
            # Non-retryable: one attempt, no retry pause.
            return {"ok": False, "error": "vision_not_supported", "detail": "no vision"}
        return _OK

    out, calls, _extracts, events = _run(
        tmp_path, monkeypatch, [first, second], analyze=analyze
    )

    assert len(calls) == 2  # the failure is not copied
    assert len(out) == 1
    assert out[0]["original_name"] == "second.jpg"
    assert "_dup" not in out[0]["staged_name"]
    errors = [e for e in events if e["type"] == "asset_error"]
    assert [e["name"] for e in errors] == ["first.jpg"]


def test_group_of_three_gets_dup2_and_dup3(tmp_path, monkeypatch):
    paths = []
    for name in ("a.jpg", "b.jpg", "c.jpg"):
        path = tmp_path / name
        path.write_bytes(b"three of a kind")
        paths.append(path)

    out, calls, _extracts, _events = _run(tmp_path, monkeypatch, paths)

    assert len(calls) == 1
    assert [row["staged_name"] for row in out] == [
        "cat_photo_closeup",
        "cat_photo_closeup_dup2",
        "cat_photo_closeup_dup3",
    ]
    assert "duplicate: identical to a.jpg" in out[1]["review_reasons"]
    assert "duplicate: identical to a.jpg" in out[2]["review_reasons"]


def test_a_duplicate_row_can_be_analyzed_again_on_its_own(tmp_path, monkeypatch):
    first, second = _pair(tmp_path)
    _run(tmp_path, monkeypatch, [first, second])

    # Re-running the copy alone re-extracts from its own path and calls the AI.
    out, calls, extracts, _events = _run(tmp_path, monkeypatch, [second])

    assert len(calls) == 1
    assert extracts == [str(second)]
    assert len(out) == 1
    assert out[0]["original_name"] == "second.jpg"
    assert "_dup" not in out[0]["staged_name"]


def test_distinct_files_with_the_same_ai_name_get_suffixes(tmp_path, monkeypatch):
    paths = []
    for index, name in enumerate(("a.jpg", "b.jpg", "c.jpg")):
        path = tmp_path / name
        path.write_bytes(f"distinct-{index}".encode())
        paths.append(path)

    out, calls, _extracts, _events = _run(tmp_path, monkeypatch, paths)

    assert len(calls) == 3  # different content: one AI call each
    assert [row["staged_name"] for row in out] == [
        "cat_photo_closeup",
        "cat_photo_closeup_2",
        "cat_photo_closeup_3",
    ]
    assert "name collision: also used by a.jpg" in out[1]["review_reasons"]
    assert "name collision: also used by a.jpg" in out[2]["review_reasons"]
    assert "name collision" not in " ".join(out[0]["review_reasons"])


def test_duplicate_rows_keep_their_own_dup_suffix(tmp_path, monkeypatch):
    first, second = _pair(tmp_path)
    third = tmp_path / "third.jpg"
    third.write_bytes(b"different bytes")

    out, calls, _extracts, _events = _run(
        tmp_path, monkeypatch, [first, second, third]
    )

    assert len(calls) == 2  # the identical copy reuses first.jpg's result
    assert [row["staged_name"] for row in out] == [
        "cat_photo_closeup",
        "cat_photo_closeup_dup2",
        "cat_photo_closeup_2",
    ]
    assert "duplicate: identical to first.jpg" in out[1]["review_reasons"]
    assert "name collision: also used by first.jpg" in out[2]["review_reasons"]


def test_staged_tags_are_normalised(tmp_path, monkeypatch):
    def analyze(_call_number):
        return {
            "ok": True,
            "data": {
                **_OK["data"],
                "tags": ["Glow", "glow", "clip", "", "abstract", "Spark"],
            },
        }

    path = tmp_path / "a.jpg"
    path.write_bytes(b"bytes")

    out, _calls, _extracts, _events = _run(tmp_path, monkeypatch, [path], analyze=analyze)

    assert out[0]["tags"] == ["glow", "spark"]


def test_run_log_records_the_prompt_fingerprint(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(engine, "get_active_prompt", lambda: "a fixed prompt")
    expected = engine.prompt_fingerprint()
    path = tmp_path / "a.jpg"
    path.write_bytes(b"bytes")

    with caplog.at_level("INFO", logger="server.routes.analysis"):
        _run(tmp_path, monkeypatch, [path])

    assert f"prompt {expected}" in caplog.text
