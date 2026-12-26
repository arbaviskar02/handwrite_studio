"""A4 ruled/unruled/grid PDF assembler with invisible searchable text layer and PDF text extractor."""

from __future__ import annotations

import base64
import io
import re
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Sequence, Tuple, Union

from PIL import Image
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from .paper import PaperLayout, normalize_paper_preset

_CIRCLED_MAP = {
    "①": "1",
    "②": "2",
    "③": "3",
    "④": "4",
    "⑤": "5",
    "⑥": "6",
    "⑦": "7",
    "⑧": "8",
}

_ASCII_SUBS = {
    **{k: f"({v})" for k, v in _CIRCLED_MAP.items()},
    "⑨": "(9)",
    "⑩": "(10)",
    "☑": "[x]",
    "☒": "[x]",
    "☐": "[ ]",
    "✓": "[x]",
    "✔": "[x]",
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

_CIRCLED_SPACE_RE = re.compile(r"(?<![A-Za-z0-9_])\(([1-9][0-9]*)\)(?:[ \t]+(?=\S)|(?=[A-Za-z0-9_]))")
_LEADING_LIST_MARKER_RE = re.compile(r"^[ \t]*(\([1-9][0-9]*\)|[1-9][0-9]*\.)[ \t]*")
_STREAM_RE = re.compile(rb"<<(?P<dict>.*?)>>\s*stream\r?\n(?P<data>.*?)\r?\n?endstream", re.S)
_TJ_LITERAL_RE = re.compile(rb"\((?:\\.|[^\\()])*\)\s*Tj")
_BT_BLOCK_RE = re.compile(rb"\bBT\b(.*?)\bET\b", re.S)


@dataclass(frozen=True)
class PageTextSections:
    """Spatially separated invisible text regions matching visual header, body, and footer bands."""

    header: List[str] = field(default_factory=list)
    body: List[str] = field(default_factory=list)
    footer: List[str] = field(default_factory=list)

    def combined_text(self) -> str:
        """Return a clean top-to-bottom plain-text representation of the page."""
        sections = [
            "\n".join(line for line in group if line.strip())
            for group in (self.header, self.body, self.footer)
        ]
        return "\n".join(sec for sec in sections if sec)


_ZERO_WIDTH_CHARS = ("\u00ad", "\u200b", "\u200c", "\u200d", "\ufeff")


def normalize_text_line(text: str, strip_leading: bool = True) -> str:
    """Normalize circled/numbered list markers and whitespace for clean invisible text extraction."""
    out: List[str] = []
    for ch in text:
        if ch in _ZERO_WIDTH_CHARS:
            continue
        if ch in _ASCII_SUBS:
            out.append(_ASCII_SUBS[ch])
        elif ord(ch) < 256:
            out.append(ch)
        else:
            out.append("?")
    normalized = "".join(out)
    if strip_leading:
        normalized = normalized.lstrip(" \t")
    # Ensure circled markers ①–⑧ -> (1)–(8) (and (1)–(N) prefixes) have exactly one space
    # before following item text while keeping slash pairs like ①/② -> (1)/(2) intact.
    normalized = _CIRCLED_SPACE_RE.sub(r"(\1) ", normalized)
    if strip_leading:
        m = _LEADING_LIST_MARKER_RE.match(normalized)
        if m and m.end() < len(normalized) and normalized[m.end()] != "/":
            normalized = f"{m.group(1)} {normalized[m.end():].lstrip(' \t')}"
    return normalized.rstrip(" \t\r\n")


def _normalize_for_pdf_text_layer(text: str, strip_leading: bool = True) -> str:
    """Backward-compatible wrapper around :func:`normalize_text_line`."""
    return normalize_text_line(text, strip_leading=strip_leading)


_LEADING_CIRCLED_ONLY_RE = re.compile(r"^[ \t]+(?=(?:[①-⑧⑨⑩]|\([1-9][0-9]*\)|[1-9][0-9]*\.[ \t]))")


def _write_text_block(
    pdf: canvas.Canvas,
    lines: Sequence[str],
    x_pt: float,
    y_top_pt: float,
    font_size: float = 7.0,
    leading: float = 9.0,
    strip_leading: bool = True,
) -> None:
    cleaned: List[str] = []
    for raw_line in lines:
        should_strip = strip_leading or bool(_LEADING_CIRCLED_ONLY_RE.match(raw_line))
        safe_line = normalize_text_line(raw_line, strip_leading=should_strip)
        if safe_line.strip():
            for idx in range(0, len(safe_line), 160):
                cleaned.append(safe_line[idx : idx + 160])
    if not cleaned:
        return
    text_obj = pdf.beginText(x_pt, y_top_pt)
    text_obj.setTextRenderMode(3)  # Invisible — neither filled nor stroked visually.
    text_obj.setFont("Helvetica", font_size)
    text_obj.setLeading(leading)
    for line in cleaned:
        text_obj.textLine(line)
    pdf.drawText(text_obj)


def _draw_invisible_text_sections(
    pdf: canvas.Canvas,
    sections: PageTextSections,
    page_h_pt: float,
) -> None:
    """Embed header, body, and footer as distinct BT...ET blocks aligned to their visual bands."""
    # Running header zone (top band).
    _write_text_block(pdf, sections.header, x_pt=28.0, y_top_pt=page_h_pt - 24.0, font_size=7.0, leading=8.5, strip_leading=True)
    # Body content zone — cleanly separated below header rule so readers never merge them.
    _write_text_block(pdf, sections.body, x_pt=28.0, y_top_pt=page_h_pt - 92.0, font_size=7.0, leading=8.8, strip_leading=False)
    # Footer zone (bottom band).
    if sections.footer:
        footer_count = len([ln for ln in sections.footer if ln.strip()])
        footer_y = max(18.0, 18.0 + max(0, footer_count - 1) * 8.5)
        _write_text_block(pdf, sections.footer, x_pt=28.0, y_top_pt=footer_y, font_size=6.8, leading=8.5, strip_leading=True)


def _draw_invisible_text_layer(pdf: canvas.Canvas, page_text: str, page_h_pt: float) -> None:
    """Embed a 100% invisible (render mode 3) searchable/extractable text layer on the current page."""
    if not page_text.strip():
        return
    raw_lines = [ln for ln in page_text.splitlines() if ln.strip()]
    _write_text_block(pdf, raw_lines, x_pt=28.0, y_top_pt=page_h_pt - 24.0, font_size=7.0, leading=9.0, strip_leading=True)


PageSource = Union[Image.Image, Path, str]


def _encode_page_image(page: Image.Image) -> io.BytesIO:
    """Encode crisp flat/calibration pages as lossless PNG (cl=3), grainy scans as q=92 JPEG (4:4:4)."""
    owns_rgb = page.mode != "RGB"
    rgb_page = page.convert("RGB") if owns_rgb else page
    try:
        buf = io.BytesIO()
        rgb_page.save(buf, format="PNG", compress_level=3)
        if buf.tell() > 2_500_000:
            jpg_buf = io.BytesIO()
            rgb_page.save(jpg_buf, format="JPEG", quality=92, subsampling=0, optimize=True)
            if jpg_buf.tell() < buf.tell():
                buf.close()
                jpg_buf.seek(0)
                return jpg_buf
            jpg_buf.close()
        buf.seek(0)
        return buf
    finally:
        if owns_rgb:
            rgb_page.close()


def _write_temp_jpeg(page: Image.Image, target_path: Path) -> None:
    owns_rgb = page.mode != "RGB"
    rgb_page = page.convert("RGB") if owns_rgb else page
    try:
        rgb_page.save(target_path, format="JPEG", quality=92, subsampling=0, optimize=True)
    finally:
        if owns_rgb:
            rgb_page.close()


def _build_pdf_into_canvas(
    pdf: canvas.Canvas,
    pages: Sequence[PageSource],
    page_texts: Optional[Sequence[str]] = None,
    page_sections: Optional[Sequence[PageTextSections]] = None,
    delete_source_paths: bool = False,
    collect_between_pages: bool = False,
) -> None:
    import gc
    import tempfile

    page_w_pt, page_h_pt = A4
    with tempfile.TemporaryDirectory(prefix="handwrite_pdf_tmp_") as enc_tmp:
        enc_dir = Path(enc_tmp)
        for idx, item in enumerate(pages):
            is_path = isinstance(item, (Path, str))
            tmp_jpg: Optional[Path] = None
            buf: Optional[io.BytesIO] = None
            reader: Optional[ImageReader] = None
            src_path: Optional[Path] = Path(item) if is_path else None

            try:
                if src_path is not None and src_path.is_file() and src_path.stat().st_size > 2_500_000:
                    # Large/scanned page PNG -> encode directly to a temp JPEG file and pass the path
                    # to ReportLab so PDFImageXObject.loadImageFromJPEG skips the 26 MB RGB decode.
                    tmp_jpg = enc_dir / f"p_{idx:04d}.jpg"
                    with Image.open(src_path) as loaded:
                        _write_temp_jpeg(loaded, tmp_jpg)
                    pdf.drawImage(
                        str(tmp_jpg),
                        0,
                        0,
                        width=page_w_pt,
                        height=page_h_pt,
                        preserveAspectRatio=False,
                    )
                else:
                    if src_path is not None:
                        with Image.open(src_path) as loaded:
                            buf = _encode_page_image(loaded)
                    else:
                        buf = _encode_page_image(item)

                    # Detect JPEG header (FF D8) and pass a filename path to skip getRGBData() decoding.
                    head = buf.getvalue()[:2]
                    if head == b"\xff\xd8":
                        tmp_jpg = enc_dir / f"p_{idx:04d}.jpg"
                        tmp_jpg.write_bytes(buf.getvalue())
                        buf.close()
                        buf = None
                        pdf.drawImage(
                            str(tmp_jpg),
                            0,
                            0,
                            width=page_w_pt,
                            height=page_h_pt,
                            preserveAspectRatio=False,
                        )
                    else:
                        buf.seek(0)
                        reader = ImageReader(buf)
                        pdf.drawImage(
                            reader,
                            0,
                            0,
                            width=page_w_pt,
                            height=page_h_pt,
                            preserveAspectRatio=False,
                        )
            finally:
                if reader is not None:
                    rfp = getattr(reader, "fp", None)
                    if rfp is not None:
                        try:
                            rfp.close()
                        except Exception:
                            pass
                    rimg = getattr(reader, "_image", None)
                    if rimg is not None:
                        try:
                            rimg.close()
                        except Exception:
                            pass
                    del reader
                if buf is not None:
                    buf.close()
                    del buf
                if tmp_jpg is not None:
                    tmp_jpg.unlink(missing_ok=True)

            if src_path is not None and delete_source_paths:
                src_path.unlink(missing_ok=True)

            if page_sections is not None and idx < len(page_sections):
                _draw_invisible_text_sections(pdf, page_sections[idx], page_h_pt)
            elif page_texts is not None and idx < len(page_texts):
                _draw_invisible_text_layer(pdf, page_texts[idx], page_h_pt)
            pdf.showPage()
            if collect_between_pages:
                gc.collect()


def save_images_as_pdf(
    pages: Sequence[PageSource],
    output_path: Path,
    title: Optional[str] = None,
    subject: str = "Handwritten notes rendered by handwrite_studio (A4 @ 300 DPI)",
    author: str = "handwrite_studio",
    page_texts: Optional[Sequence[str]] = None,
    page_sections: Optional[Sequence[PageTextSections]] = None,
    delete_source_paths: bool = False,
    low_memory: bool = False,
) -> Path:
    """Embed RGB PIL images or disk-backed page PNG paths onto exact physical A4 PDF pages."""
    if not pages:
        raise ValueError("Cannot build PDF: no rendered pages were provided.")

    dest = Path(output_path).expanduser().resolve()
    dest.parent.mkdir(parents=True, exist_ok=True)

    pdf = canvas.Canvas(str(dest), pagesize=A4, pageCompression=1)
    pdf.setTitle(title or dest.stem)
    pdf.setAuthor(author)
    pdf.setSubject(subject)
    pdf.setCreator("handwrite_studio studio PDF builder")
    _build_pdf_into_canvas(
        pdf,
        pages,
        page_texts=page_texts,
        page_sections=page_sections,
        delete_source_paths=delete_source_paths,
        collect_between_pages=low_memory,
    )
    pdf.save()
    return dest


def save_spooled_pages_as_pdf(
    page_paths: Sequence[Path],
    output_path: Path,
    title: Optional[str] = None,
    subject: str = "Handwritten notes rendered by handwrite_studio (A4 @ 300 DPI)",
    author: str = "handwrite_studio",
    page_texts: Optional[Sequence[str]] = None,
    page_sections: Optional[Sequence[PageTextSections]] = None,
    delete_source_paths: bool = True,
    low_memory: bool = False,
) -> Path:
    """Stream disk-spooled page artifacts into an A4 PDF one image at a time."""
    return save_images_as_pdf(
        pages=page_paths,
        output_path=output_path,
        title=title,
        subject=subject,
        author=author,
        page_texts=page_texts,
        page_sections=page_sections,
        delete_source_paths=delete_source_paths,
        low_memory=low_memory,
    )


def assemble_pdf_bytes(
    pages: Sequence[PageSource],
    title: Optional[str] = None,
    subject: str = "Handwritten notes rendered by handwrite_studio (A4 @ 300 DPI)",
    author: str = "handwrite_studio",
    page_texts: Optional[Sequence[str]] = None,
    page_sections: Optional[Sequence[PageTextSections]] = None,
    delete_source_paths: bool = False,
    low_memory: bool = False,
) -> bytes:
    """Assemble A4 page images or disk-backed page paths into an in-memory PDF."""
    if not pages:
        raise ValueError("Cannot build PDF: no rendered pages were provided.")

    out_buf = io.BytesIO()
    pdf = canvas.Canvas(out_buf, pagesize=A4, pageCompression=1)
    pdf.setTitle(title or "handwrite_studio")
    pdf.setAuthor(author)
    pdf.setSubject(subject)
    pdf.setCreator("handwrite_studio preview UI")
    _build_pdf_into_canvas(
        pdf,
        pages,
        page_texts=page_texts,
        page_sections=page_sections,
        delete_source_paths=delete_source_paths,
        collect_between_pages=low_memory,
    )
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


def extract_pdf_text_blocks(source: Union[Path, bytes]) -> List[List[str]]:
    """Extract per-page lists of distinct ``BT...ET`` text blocks from PDF content streams."""
    data = source.read_bytes() if isinstance(source, Path) else source
    pages_blocks: List[List[str]] = []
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
        blocks: List[str] = []
        for bt_match in _BT_BLOCK_RE.finditer(decoded):
            seg = bt_match.group(1)
            lines: List[str] = []
            for lit_match in _TJ_LITERAL_RE.finditer(seg):
                token = lit_match.group(0)
                close_idx = token.rfind(b")")
                if close_idx > 0:
                    lines.append(_unescape_pdf_literal(token[1:close_idx]))
            if lines:
                blocks.append("\n".join(lines))
        if blocks:
            pages_blocks.append(blocks)
    return pages_blocks


def extract_pdf_text(source: Union[Path, bytes]) -> List[str]:
    """Extract text strings per page from ReportLab/FlateDecode/ASCII85 content streams."""
    return ["\n".join(blocks) for blocks in extract_pdf_text_blocks(source)]


__all__ = [
    "PageSource",
    "PageTextSections",
    "PaperLayout",
    "assemble_pdf_bytes",
    "extract_pdf_text",
    "extract_pdf_text_blocks",
    "normalize_paper_preset",
    "normalize_text_line",
    "save_images_as_pdf",
    "save_spooled_pages_as_pdf",
]
