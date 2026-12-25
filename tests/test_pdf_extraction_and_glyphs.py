"""Lightweight tests verifying PDF text extraction, batch rendering, footers, and glyph integrity."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import handwrite_studio as cli
from src.fonts import FontManager, read_font_cmap, validate_font_file
from src.pdf_builder import extract_pdf_text

REPO_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_CDAC_JSP = REPO_ROOT / "tests" / "sample_cdac_jsp.md"


class TestPdfExtractionAndGlyphs(unittest.TestCase):
    def test_cdac_jsp_pdf_text_extraction_and_footer_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_pdf = Path(tmp) / "cdac_jsp.pdf"
            rc = cli.main(
                [
                    "--input",
                    str(SAMPLE_CDAC_JSP),
                    "--font-slot",
                    "blend",
                    "--font-mode",
                    "element",
                    "--ink",
                    "dark_gel",
                    "--paper",
                    "ruled",
                    "--title",
                    "C-DAC JSP Module",
                    "--date",
                    "2026-12-25",
                    "--page-numbers",
                    "--footer",
                    "--seed",
                    "42",
                    "--offline",
                    "--output",
                    str(out_pdf),
                ]
            )
            self.assertEqual(rc, 0)
            self.assertTrue(out_pdf.is_file())

            extracted_pages = extract_pdf_text(out_pdf)
            self.assertGreaterEqual(len(extracted_pages), 1)
            full_text = "\n".join(extracted_pages)

            # Verify header/footer metadata extraction.
            self.assertIn("C-DAC JSP Module", full_text)
            self.assertIn("2026-12-25", full_text)
            self.assertIn(f"Page 1 of {len(extracted_pages)}", full_text)

            # Verify JSP/C-DAC technical tokens survive parsing + PDF roundtrip intact.
            self.assertIn("C-DAC", full_text)
            self.assertIn('<jsp:useBean property="age" value="35" />', full_text)
            self.assertIn("<%= myAge %>", full_text)
            self.assertIn('property="age" value="35"', full_text)

            # Flag replacement or null bytes (corrupted text encoding).
            self.assertNotIn("\ufffd", full_text)
            self.assertNotIn("\x00", full_text)

    def test_glyph_integrity_on_cdac_jsp_sample(self) -> None:
        fm = FontManager(offline=True)
        roles = fm.resolve_element_slots(mode="element", active_slot="blend")
        body_font_path = roles["body"].path
        code_font_path = roles["code"].path

        sample_text = SAMPLE_CDAC_JSP.read_text(encoding="utf-8")
        ascii_chars = sorted({ch for ch in sample_text if 33 <= ord(ch) <= 126})

        for label, fpath in (("body", body_font_path), ("code", code_font_path)):
            cmap = read_font_cmap(fpath)
            self.assertTrue(cmap, f"Empty or unreadable cmap for {label} font: {fpath}")
            missing_ascii = [ch for ch in ascii_chars if ord(ch) not in cmap]
            self.assertEqual(
                missing_ascii,
                [],
                f"{label} font '{fpath.name}' is missing required C-DAC/JSP ASCII glyphs: {missing_ascii}",
            )

        # Ensure validation gate explicitly flags fonts lacking native ①/② (never silent tofu).
        patrick_path = fm.cache_dir / "PatrickHand-Regular.ttf"
        if patrick_path.is_file():
            report = validate_font_file(patrick_path)
            self.assertFalse(report.passed)
            self.assertIn("①", report.missing_glyphs)
            self.assertIn("②", report.missing_glyphs)

    def test_batch_folder_rendering_preserves_sources(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            notes_dir = Path(tmp) / "notes"
            build_dir = Path(tmp) / "build"
            notes_dir.mkdir()
            (notes_dir / "01_cdac.md").write_text("# C-DAC Unit 1\n\n==Servlet lifecycle==", encoding="utf-8")
            (notes_dir / "02_jsp.txt").write_text('# JSP Tags\n\n`<jsp:useBean property="age" value="35" />`', encoding="utf-8")

            rc = cli.main(
                [
                    "--batch",
                    str(notes_dir),
                    "--out-dir",
                    str(build_dir),
                    "--font-slot",
                    "blend",
                    "--ink",
                    "dark_gel",
                    "--paper",
                    "ruled",
                    "--footer",
                    "--offline",
                    "--seed",
                    "7",
                ]
            )
            self.assertEqual(rc, 0)
            self.assertTrue((build_dir / "01_cdac.pdf").is_file())
            self.assertTrue((build_dir / "02_jsp.pdf").is_file())
            # Batch mode leaves source files untouched (unlike --watch).
            self.assertTrue((notes_dir / "01_cdac.md").is_file())
            self.assertTrue((notes_dir / "02_jsp.txt").is_file())

            jsp_text = "\n".join(extract_pdf_text(build_dir / "02_jsp.pdf"))
            self.assertIn('<jsp:useBean property="age" value="35" />', jsp_text)
            self.assertIn("Page 1 of 1", jsp_text)


if __name__ == "__main__":
    unittest.main()
