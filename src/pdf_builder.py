"""A4 ruled/unruled/grid PDF assembler with invisible searchable text layer and PDF text extractor."""

from __future__ import annotations

import base64
import io
import re
import zlib
from pathlib import Path
from typing import List, Optional, Sequence, Union

from PIL import Image
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from .paper import PaperLayout, normalize_paper_preset

_ASCII_SUBS = {
    "①": "(1)",
    "②": "(2)",
    "③": "(3)",
    "④": "(4)",
    "⑤": "(5)",
    "⑥": "(6)",
    "⑦": "(7)",
    "⑧": "(8)",
    "—": "-",
    "–": "-",
    "‘": "'",
    "’": "'",
    "“": '"',
    "”": '"',
    "…": "...",
    "•": "-",
    "\u00a0": " ",
}

_STREAM_RE = re.compile(rb"<<(?P<dict>.*?)>>\s*stream\r?\n(?P<data>.*?)\r?\n?endstream", re.S)
_TJ_LITERAL_RE = re.compile(rb"\((?:\\.|[^\\()])*\)\s*Tj")


def _normalize_for_pdf_text_layer(text: str) -> str:
    """Map typographic Unicode symbols cleanly to WinAnsi-safe text without dropping JSP syntax."""
    out: List[str] = []
    for ch in text:
        if ch in _ASCII_SUBS:
            out.append(_ASCII_SUBS[ch])
        elif ord(ch) < 256:
            out.append(ch)
        else:
            out.append("?")
    return "".join(out)


def _draw_invisible_text_layer(pdf: canvas.Canvas, page_text: str, page_h_pt: float) -> None:
    """Embed a 100% invisible (render mode 3) searchable/extractable text layer on the current page."""
    if not page_text.strip():
        return
    text_obj = pdf.beginText(24, page_h_pt - 24)
    text_obj.setTextRenderMode(3)  # Invisible — neither filled nor stroked visually.
    text_obj.setFont("Helvetica", 7)
    text_obj.setLeading(9)
    for raw_line in page_text.splitlines():
        safe_line = _normalize_for_pdf_text_layer(raw_line)
        if safe_line.strip():
            # Wrap long invisible lines defensively so coordinates remain valid on A4.
            for idx in range(0, len(safe_line), 160):
                text_obj.textLine(safe_line[idx : idx + 160])
    pdf.drawText(text_obj)


def _encode_page_image(page: Image.Image) -> io.BytesIO:
    """Encode crisp flat/calibration pages as lossless PNG, grainy scans as q=92 JPEG (4:4:4)."""
    rgb_page = page.convert("RGB")
    buf = io.BytesIO()
    rgb_page.save(buf, format="PNG", optimize=True)
    if buf.tell() > 2_500_000:
        jpg_buf = io.BytesIO()
        rgb_page.save(jpg_buf, format="JPEG", quality=92, subsampling=0, optimize=True)
        if jpg_buf.tell() < buf.tell():
            jpg_buf.seek(0)
            return jpg_buf
    buf.seek(0)
    return buf


def _build_pdf_into_canvas(
    pdf: canvas.Canvas,
    pages: Sequence[Image.Image],
    page_texts: Optional[Sequence[str]] = None,
) -> None:
    page_w_pt, page_h_pt = A4
    for idx, page in enumerate(pages):
        buf = _encode_page_image(page)
        pdf.drawImage(
            ImageReader(buf),
            0,
            0,
            width=page_w_pt,
            height=page_h_pt,
            preserveAspectRatio=False,
        )
        if page_texts is not None and idx < len(page_texts):
            _draw_invisible_text_layer(pdf, page_texts[idx], page_h_pt)
        pdf.showPage()


def save_images_as_pdf(
    pages: Sequence[Image.Image],
    output_path: Path,
    title: Optional[str] = None,
    subject: str = "Handwritten notes rendered by handwrite_studio (A4 @ 300 DPI)",
    author: str = "handwrite_studio",
    page_texts: Optional[Sequence[str]] = None,
) -> Path:
    """Embed one or more RGB PIL images onto exact physical A4 PDF pages."""
    if not pages:
        raise ValueError("Cannot build PDF: no rendered pages were provided.")

    dest = Path(output_path).expanduser().resolve()
    dest.parent.mkdir(parents=True, exist_ok=True)

    pdf = canvas.Canvas(str(dest), pagesize=A4, pageCompression=1)
    pdf.setTitle(title or dest.stem)
    pdf.setAuthor(author)
    pdf.setSubject(subject)
    pdf.setCreator("handwrite_studio studio PDF builder")
    _build_pdf_into_canvas(pdf, pages, page_texts=page_texts)
    pdf.save()
    return dest


def assemble_pdf_bytes(
    pages: Sequence[Image.Image],
    title: Optional[str] = None,
    subject: str = "Handwritten notes rendered by handwrite_studio (A4 @ 300 DPI)",
    author: str = "handwrite_studio",
    page_texts: Optional[Sequence[str]] = None,
) -> bytes:
    """Assemble rendered A4 page images into an in-memory PDF (used by ``preview_app.py``)."""
    if not pages:
        raise ValueError("Cannot build PDF: no rendered pages were provided.")

    out_buf = io.BytesIO()
    pdf = canvas.Canvas(out_buf, pagesize=A4, pageCompression=1)
    pdf.setTitle(title or "handwrite_studio")
    pdf.setAuthor(author)
    pdf.setSubject(subject)
    pdf.setCreator("handwrite_studio preview UI")
    _build_pdf_into_canvas(pdf, pages, page_texts=page_texts)
    pdf.save()
    return out_buf.getvalue()


def _unescape_pdf_literal(raw_bytes: bytes) -> str:
    """Unescape a PDF literal string ``(...)``."""
    out = bytearray()
    i = 0
    n = len(raw_bytes)
    esc_map = {ord("n"): 10, ord("r"): 13, ord("t"): 9, ord("b"): 8, ord("f"): 12}
    while i < n:
        ch = raw_bytes[i]
        if ch == ord("\\") and i + 1 < n:
            nxt = raw_bytes[i + 1]
            if nxt in esc_map:
                out.append(esc_map[nxt])
                i += 2
                continue
            if 48 <= nxt <= 55:
                oct_digits = raw_bytes[i + 1 : i + 4]
                m = re.match(rb"[0-7]{1,3}", oct_digits)
                if m:
                    out.append(int(m.group(0), 8) & 0xFF)
                    i += 1 + len(m.group(0))
                    continue
            out.append(nxt)
            i += 2
            continue
        out.append(ch)
        i += 1
    return out.decode("cp1252", errors="replace")


def extract_pdf_text(source: Union[Path, bytes]) -> List[str]:
    """Extract text strings from ReportLab/FlateDecode/ASCII85 content streams without external deps."""
    data = source.read_bytes() if isinstance(source, Path) else source
    extracted: List[str] = []
    for match in _STREAM_RE.finditer(data):
        header = match.group("dict")
        if b"/Subtype /Image" in header:
            continue
        raw = match.group("data").strip()
        try:
            if b"/ASCII85Decode" in header and b"/FlateDecode" in header:
                decoded = zlib.decompress(base64.a85decode(raw, adobe=True))
            elif b"/FlateDecode" in header:
                decoded = zlib.decompress(raw)
            else:
                decoded = raw
        except Exception:
            continue
        if b"Tj" not in decoded:
            continue
        lines: List[str] = []
        for lit_match in _TJ_LITERAL_RE.finditer(decoded):
            token = lit_match.group(0)
            close_idx = token.rfind(b")")
            if close_idx > 0:
                lines.append(_unescape_pdf_literal(token[1:close_idx]))
        if lines:
            extracted.append("\n".join(lines))
    return extracted


__all__ = [
    "PaperLayout",
    "assemble_pdf_bytes",
    "extract_pdf_text",
    "normalize_paper_preset",
    "save_images_as_pdf",
]
