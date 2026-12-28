"""Scanned PDFs are read as page images when the active model can see.

A PDF with no usable text layer would otherwise be named from an almost empty
string. When the active model reads images, the first pages are rendered and
sent through the image path; the asset stays a document for staging.
"""

from __future__ import annotations

import base64

import engine
import engine_text
from server import deps
from server.routes import analysis as analysis_route

_OK = {
    "ok": True,
    "data": {
        "new_filename": "scanned_document",
        "tags": ["document"],
        "suggested_category": "uncategorized",
        "overall_visual_summary": "a scanned page",
        "topic": "misc",
        "description": "a scanned page",
    },
}


def _run(
    tmp_path,
    monkeypatch,
    text,
    *,
    vision,
    pages=("page-a", "page-b"),
    suffix=".pdf",
):
    """Run one asset with extraction, rendering and both AI paths stubbed."""
    src = tmp_path / f"asset{suffix}"
    src.write_bytes(b"%PDF-1.4 placeholder")
    calls = {"asset": [], "document": []}
    rendered: list[str] = []

    def fake_asset(payload, **kwargs):
        calls["asset"].append(payload)
        return _OK

    def fake_document(payload, **kwargs):
        calls["document"].append(payload)
        return _OK

    def fake_render(path, max_pages=2):
        rendered.append(str(path))
        return list(pages)

    monkeypatch.setattr(engine, "save_config", lambda: None)
    monkeypatch.setattr(engine, "_llamacpp_server_running", lambda: True)
    monkeypatch.setattr(analysis_route, "_extract", lambda path, kind, notices=None: text)
    monkeypatch.setattr(engine, "active_model_reads_images", lambda: vision)
    monkeypatch.setattr(engine, "render_pdf_pages_to_base64", fake_render)
    monkeypatch.setattr(engine, "analyze_asset_with_ai", fake_asset)
    monkeypatch.setattr(engine, "analyze_document_with_ai", fake_document)
    monkeypatch.setattr(deps, "DRAFT_FILE", tmp_path / "staging-draft.json")

    deps.set_active_staging([])
    out = analysis_route.run_analysis([str(src)], None, {}, send_cb=lambda event: None)
    return out, calls, rendered


def test_short_text_with_vision_uses_page_images(tmp_path, monkeypatch):
    out, calls, rendered = _run(tmp_path, monkeypatch, "page 1", vision=True)

    assert calls["asset"] == [["page-a", "page-b"]]
    assert calls["document"] == []
    assert len(rendered) == 1
    assert len(out) == 1
    assert out[0]["base64_data"] == ""  # still staged as a document


def test_empty_text_with_vision_is_staged(tmp_path, monkeypatch):
    out, calls, _rendered = _run(tmp_path, monkeypatch, "", vision=True)

    assert calls["asset"] == [["page-a", "page-b"]]
    assert calls["document"] == []
    assert len(out) == 1


def test_short_text_without_vision_uses_the_text_path(tmp_path, monkeypatch):
    out, calls, rendered = _run(tmp_path, monkeypatch, "page 1", vision=False)

    assert calls["document"] == ["page 1"]
    assert calls["asset"] == []
    assert rendered == []
    assert len(out) == 1


def test_long_text_never_renders(tmp_path, monkeypatch):
    long_text = "word " * 30
    _out, calls, rendered = _run(tmp_path, monkeypatch, long_text, vision=True)

    assert calls["document"] == [long_text]
    assert calls["asset"] == []
    assert rendered == []


def test_renderer_failure_falls_back_to_text(tmp_path, monkeypatch):
    _out, calls, rendered = _run(
        tmp_path, monkeypatch, "page 1", vision=True, pages=()
    )

    assert len(rendered) == 1
    assert calls["document"] == ["page 1"]
    assert calls["asset"] == []


def test_non_pdf_document_has_no_fallback(tmp_path, monkeypatch):
    _out, calls, rendered = _run(
        tmp_path, monkeypatch, "short note", vision=True, suffix=".txt"
    )

    assert rendered == []
    assert calls["document"] == ["short note"]
    assert calls["asset"] == []


def test_scanned_pdf_row_carries_a_review_reason(tmp_path, monkeypatch):
    out, _calls, _rendered = _run(tmp_path, monkeypatch, "", vision=True)

    assert len(out) == 1
    assert out[0]["review_reasons"] == [
        "scanned PDF - named from its first 2 rendered page(s); check the name"
    ]


def test_thin_pdf_without_vision_carries_a_review_reason(tmp_path, monkeypatch):
    out, _calls, _rendered = _run(tmp_path, monkeypatch, "page 1", vision=False)

    assert out[0]["review_reasons"] == [
        "very little readable text in this PDF - the name may be unreliable"
    ]


def test_healthy_pdf_has_no_pdf_review_reason(tmp_path, monkeypatch):
    out, _calls, _rendered = _run(tmp_path, monkeypatch, "word " * 30, vision=True)

    assert out[0]["review_reasons"] == []


def test_renderer_returns_jpeg_pages(tmp_path):
    import io

    import pypdfium2 as pdfium
    from PIL import Image

    pdf = pdfium.PdfDocument.new()
    try:
        pdf.new_page(200, 120)
        pdf.new_page(200, 120)
        src = tmp_path / "tiny.pdf"
        pdf.save(str(src))
    finally:
        pdf.close()

    pages = engine_text.render_pdf_pages_to_base64(src, max_pages=1, max_edge=64)

    assert len(pages) == 1
    raw = base64.b64decode(pages[0])
    assert raw[:2] == b"\xff\xd8"  # JPEG magic
    with Image.open(io.BytesIO(raw)) as image:
        assert max(image.size) <= 64


def test_renderer_reports_nothing_for_a_broken_file(tmp_path):
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"not a pdf")
    assert engine_text.render_pdf_pages_to_base64(broken) == []
