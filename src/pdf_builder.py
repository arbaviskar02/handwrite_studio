"""Assemble 300 DPI A4 rendered page images into print-calibrated PDF documents."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Optional, Sequence

from PIL import Image
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas


def save_images_as_pdf(
    pages: Sequence[Image.Image],
    output_path: Path,
    title: Optional[str] = None,
    subject: str = "Handwritten notes rendered by handwrite_studio (A4 @ 300 DPI)",
    author: str = "handwrite_studio",
) -> Path:
    """Embed one or more RGB PIL images onto exact A4 PDF pages and save to ``output_path``."""
    if not pages:
        raise ValueError("Cannot build PDF: no rendered pages were provided.")

    dest = Path(output_path).expanduser().resolve()
    dest.parent.mkdir(parents=True, exist_ok=True)

    page_w_pt, page_h_pt = A4
    pdf = canvas.Canvas(str(dest), pagesize=A4)
    pdf.setTitle(title or dest.stem)
    pdf.setAuthor(author)
    pdf.setSubject(subject)
    pdf.setCreator("handwrite_studio CLI")

    for page in pages:
        rgb_page = page.convert("RGB")
        buf = io.BytesIO()
        # Lossless PNG preserves razor-sharp calibration grids and pen texture.
        rgb_page.save(buf, format="PNG", optimize=True)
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
        pdf.showPage()

    pdf.save()
    return dest
