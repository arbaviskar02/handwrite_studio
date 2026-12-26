"""Lightweight tests verifying PDF text extraction, batch rendering, footers, and glyph integrity."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import handwrite_studio as cli
from src.fonts import FontManager, read_font_cmap, validate_font_file
from src.pdf_builder import extract_pdf_text, extract_pdf_text_blocks, normalize_text_line

REPO_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_CDAC_JSP = REPO_ROOT / "tests" / "sample_cdac_jsp.md"
DAY1_ADVJAVA = REPO_ROOT / "tests" / "Day_1_AdvJAVA.md"
ANANT_BLEND = REPO_ROOT / "fonts" / "custom" / "anant_blend.ttf"


class TestPdfExtractionAndGlyphs(unittest.TestCase):
    def test_normalize_text_line_markers_and_leading_spaces(self) -> None:
        self.assertEqual(normalize_text_line("  ①Persistency"), "(1) Persistency")
        self.assertEqual(normalize_text_line(" ③   Concurrency"), "(3) Concurrency")
        self.assertEqual(normalize_text_line("  (2)   Service"), "(2) Service")
        self.assertEqual(normalize_text_line("  (3)Destroy"), "(3) Destroy")
        self.assertEqual(normalize_text_line("  ②  service()"), "(2) service()")
        self.assertEqual(normalize_text_line("   destroy()"), "destroy()")
        self.assertEqual(normalize_text_line("  ①/②"), "(1)/(2)")
        # Preserve intentional code indentation when strip_leading=False.
        self.assertEqual(normalize_text_line("    <jsp:setProperty />", strip_leading=False), "    <jsp:setProperty />")

    def test_day1_advjava_list_markers_lifecycle_methods_and_running_headers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_pdf = Path(tmp) / "day1.pdf"
            font_args = ["--custom-font", str(ANANT_BLEND)] if ANANT_BLEND.is_file() else ["--font-slot", "blend", "--offline"]
            rc = cli.main(
                [
                    "--input",
                    str(DAY1_ADVJAVA),
                    *font_args,
                    "--ink",
                    "dark_gel",
                    "--paper",
                    "ruled",
                    "--title",
                    "Web Java Day 1",
                    "--date",
                    "2026-12-26",
                    "--page-numbers",
                    "--footer",
                    "--seed",
                    "42",
                    "--output",
                    str(out_pdf),
                ]
            )
            self.assertEqual(rc, 0)

            page_blocks = extract_pdf_text_blocks(out_pdf)
            self.assertGreaterEqual(len(page_blocks), 3)

            all_body_lines = []
            for page_idx, blocks in enumerate(page_blocks, start=1):
                # Expect 3 distinct BT...ET bands: header, body, footer.
                self.assertEqual(len(blocks), 3, f"Page {page_idx} should isolate header/body/footer BT blocks")
                header_block, body_block, footer_block = blocks
                header_lines = header_block.splitlines()
                body_lines = body_block.splitlines()
                footer_lines = footer_block.splitlines()

                # Running header stays cleanly isolated in the header band with Pg X/Y.
                self.assertIn("Web Java Day 1", header_lines)
                self.assertIn(f"Pg {page_idx}/{len(page_blocks)}", header_lines)
                self.assertFalse(any("Application Server" in ln for ln in header_lines))
                self.assertFalse(any("Web Java Day 1" in ln for ln in body_lines))
                self.assertIn(f"Page {page_idx} of {len(page_blocks)}", footer_lines)

                # No accidental leading spaces on any extracted prose/list/header/footer line.
                for ln in header_lines + body_lines + footer_lines:
                    self.assertEqual(ln, ln.lstrip(" \t"), f"Unexpected leading whitespace on page {page_idx}: {ln!r}")

                all_body_lines.extend(body_lines)

            # Numbered/circled list items and lifecycle methods retain markers on the same line.
            for expected in (
                "(3) Persistency",
                "(5) Concurrency",
                "(2) Service",
                "(3) Destroy",
                "(2) service()",
                "(3) destroy()",
            ):
                self.assertIn(expected, all_body_lines, f"Missing normalized list item: {expected!r}")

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
            self.assertIn('(1) Declare a bean: <jsp:useBean property="age" value="35" />', full_text)
            self.assertIn("(2) Evaluate expressions safely: <%= myAge %>", full_text)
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
            self.assertTrue((notes_dir / "01_cdac.md").is_file())
            self.assertTrue((notes_dir / "02_jsp.txt").is_file())

            jsp_text = "\n".join(extract_pdf_text(build_dir / "02_jsp.pdf"))
            self.assertIn('<jsp:useBean property="age" value="35" />', jsp_text)
            self.assertIn("Page 1 of 1", jsp_text)


if __name__ == "__main__":
    unittest.main()
