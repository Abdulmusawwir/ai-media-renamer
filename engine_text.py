"""Text extraction for documents (PDF, DOCX, XLSX, CSV, PPTX, plain/RTF).

Extracted from engine.py as the first leaf module of the package split.
Re-exported from engine so engine.* callers and tests keep working.
"""

from __future__ import annotations

import re
from pathlib import Path


def extract_text_pdf(path: Path) -> str | None:
    """Extract text from a PDF file using pdfplumber.

    Args:
        path: Path to the PDF file.

    Returns:
        Extracted text, or None on failure.
    """
    try:
        import logging
        logging.getLogger("pdfminer").setLevel(logging.ERROR)
        import pdfplumber
        text_parts: list[str] = []
        with pdfplumber.open(path) as pdf:
            for page in pdf.pages:
                page_text = page.extract_text()
                if page_text:
                    text_parts.append(page_text)
        return "\n\n".join(text_parts).strip() or None
    except Exception:
        return None


def render_pdf_pages_to_base64(
    path: Path, max_pages: int = 2, max_edge: int = 1024
) -> list[str]:
    """Render the first pages of a PDF to base64 JPEG images.

    A scanned PDF has no text layer, so text extraction returns nothing useful
    and the model would have to name the file from an almost empty string.
    Rendering the pages lets the caller send them to a vision model instead.
    Any failure (unreadable file, missing pdfium, a broken page) yields an empty
    list so the caller keeps its text-only behaviour.

    Args:
        path: Path to the PDF file.
        max_pages: Upper bound on the number of pages rendered.
        max_edge: Maximum pixel dimension of the longest edge.

    Returns:
        Base64-encoded JPEG strings, one per rendered page; [] on failure.
    """
    try:
        # Bounded even if a caller asks for many pages: this runs per asset
        # inside the analysis loop.
        limit = max(0, min(int(max_pages), 10))
        if limit == 0:
            return []
        import base64
        import io

        import pypdfium2 as pdfium

        pages: list[str] = []
        pdf = pdfium.PdfDocument(str(path))
        try:
            for index in range(min(len(pdf), limit)):
                page = pdf[index]
                try:
                    width, height = page.get_size()
                    longest = max(float(width), float(height), 1.0)
                    scale = max_edge / longest
                    bitmap = page.render(scale=scale)
                    try:
                        # Copy so the image survives closing the bitmap's buffer.
                        image = bitmap.to_pil().copy()
                    finally:
                        bitmap.close()
                finally:
                    page.close()
                if image.mode != "RGB":
                    image = image.convert("RGB")
                image.thumbnail((max_edge, max_edge))
                buffer = io.BytesIO()
                image.save(buffer, format="JPEG", quality=90)
                pages.append(base64.b64encode(buffer.getvalue()).decode("utf-8"))
        finally:
            pdf.close()
        return pages
    except Exception:
        return []


def extract_text_docx(path: Path) -> str | None:
    """Extract text from a DOCX file using python-docx.

    Args:
        path: Path to the DOCX file.

    Returns:
        Extracted text, or None on failure.
    """
    try:
        from docx import Document
        doc = Document(str(path))
        paragraphs = [p.text for p in doc.paragraphs if p.text.strip()]
        return "\n".join(paragraphs).strip() or None
    except Exception:
        return None


def extract_text_xlsx(path: Path) -> str | None:
    """Extract text from an XLSX file using openpyxl.

    Args:
        path: Path to the XLSX file.

    Returns:
        Extracted text with sheet names as headers, or None on failure.
    """
    try:
        from openpyxl import load_workbook
        wb = load_workbook(str(path), read_only=True, data_only=True)
        parts: list[str] = []
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            rows: list[str] = []
            for row in ws.iter_rows(values_only=True):
                cells = [str(c) for c in row if c is not None]
                if cells:
                    rows.append(" | ".join(cells))
            if rows:
                parts.append(f"[{sheet_name}]\n" + "\n".join(rows))
        wb.close()
        return "\n\n".join(parts).strip() or None
    except Exception:
        return None


def extract_text_csv(path: Path) -> str | None:
    """Extract text from a CSV file.

    Args:
        path: Path to the CSV file.

    Returns:
        CSV content as text, or None on failure.
    """
    try:
        import csv
        text_parts: list[str] = []
        with open(path, encoding='utf-8', errors='replace') as f:
            reader = csv.reader(f)
            for row in reader:
                if any(cell.strip() for cell in row):
                    text_parts.append(" | ".join(cell.strip() for cell in row))
        return "\n".join(text_parts).strip() or None
    except Exception:
        return None


def extract_text_pptx(path: Path) -> str | None:
    """Extract text from a PPTX file using python-pptx.

    Args:
        path: Path to the PPTX file.

    Returns:
        Extracted text with slide numbers as headers, or None on failure.
    """
    try:
        from pptx import Presentation
        prs = Presentation(str(path))
        parts: list[str] = []
        for i, slide in enumerate(prs.slides, 1):
            slide_texts: list[str] = []
            for shape in slide.shapes:
                if shape.has_text_frame:
                    for paragraph in shape.text_frame.paragraphs:
                        text = paragraph.text.strip()
                        if text:
                            slide_texts.append(text)
            if slide_texts:
                parts.append(f"[Slide {i}]\n" + "\n".join(slide_texts))
        return "\n\n".join(parts).strip() or None
    except Exception:
        return None


_RTF_SKIP_GROUPS = frozenset({
    "fonttbl", "colortbl", "stylesheet", "info", "pict", "object",
    "header", "footer", "generator", "listtable", "listoverridetable",
    "rsidtbl", "xmlnstbl", "themedata", "datastore",
})


def _strip_rtf_control_words(text: str) -> str:
    """Convert a minimal RTF document to readable plain text.

    Handles the pieces real exports actually use: destination groups (font,
    colour and style tables) are dropped, ``\\par``/``\\line`` become newlines,
    ``\\tab`` becomes a tab, ``\\'hh`` hex bytes are decoded as Windows-1252 and
    ``\\uN?`` Unicode escapes become characters. Unrecognised control words are
    skipped rather than leaking into AI prompts.
    """
    out: list[str] = []
    stack: list[bool] = []
    skipping = False
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "{":
            stack.append(skipping)
            i += 1
            continue
        if ch == "}":
            skipping = stack.pop() if stack else False
            i += 1
            continue
        if ch != "\\":
            if not skipping:
                out.append(ch)
            i += 1
            continue

        if i + 1 < n and text[i + 1] in "\\{}":
            if not skipping:
                out.append(text[i + 1])
            i += 2
            continue
        if i + 3 < n and text[i + 1] == "'":
            pair = text[i + 2:i + 4]
            if re.fullmatch(r"[0-9a-fA-F]{2}", pair):
                if not skipping:
                    out.append(bytes([int(pair, 16)]).decode("cp1252", errors="replace"))
                i += 4
                continue
        match = re.match(r"\\u(-?\d+)\??", text[i:])
        if match:
            if not skipping:
                out.append(chr(int(match.group(1)) & 0xFFFF))
            i += match.end()
            continue
        match = re.match(r"\\([a-zA-Z]+)(-?\d+)? ?", text[i:])
        if match:
            word = match.group(1)
            if word in _RTF_SKIP_GROUPS:
                skipping = True
            elif not skipping:
                out.append("\n" if word in {"par", "line"} else "\t" if word == "tab" else "")
            i += match.end()
            continue
        i += 1
    return "".join(out).replace("\r\n", "\n")


def _decode_text_bytes(raw: bytes) -> str:
    """Decode a plain-text file, preferring UTF-8 but accepting legacy bytes."""
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        try:
            return raw.decode("utf-16")
        except UnicodeDecodeError:
            pass
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    # cp1252 keeps typographic punctuation (e.g. 0x97 = em dash) that a strict
    # UTF-8 read would replace with U+FFFD.
    return raw.decode("cp1252", errors="replace")


def extract_text_plain(path: Path) -> str | None:
    """Extract text from TXT, MD and RTF files.

    Args:
        path: Path to the text file.

    Returns:
        File content as text, or None on failure.
    """
    try:
        text = _decode_text_bytes(path.read_bytes()).replace("\r\n", "\n").replace("\r", "\n")
        if path.suffix.lower() == ".rtf":
            text = _strip_rtf_control_words(text)
        return text.strip() or None
    except Exception:
        return None


_TEXT_EXTRACTORS: dict[str, callable] = {
    '.pdf': extract_text_pdf,
    '.docx': extract_text_docx,
    '.xlsx': extract_text_xlsx,
    '.csv': extract_text_csv,
    '.pptx': extract_text_pptx,
    '.txt': extract_text_plain,
    '.md': extract_text_plain,
    '.rtf': extract_text_plain,
}


def extract_text_from_file(file_path: Path) -> str | None:
    """Extract text content from a document file.

    Routes to the appropriate extractor based on file extension.

    Args:
        file_path: Path to the document file.

    Returns:
        Extracted text, or None if unsupported or extraction failed.
    """
    ext = file_path.suffix.lower()
    extractor = _TEXT_EXTRACTORS.get(ext)
    if extractor:
        return extractor(file_path)
    return None
