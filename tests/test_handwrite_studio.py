"""Unit and end-to-end smoke tests for handwrite_studio."""

from __future__ import annotations

import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image, ImageChops

import handwrite_studio as cli
from src.fonts import FONT_PRESETS, FontManager, FontUnavailableError
from src.md_parser import (
    BulletItemBlock,
    CalloutBlock,
    CodeBlock,
    HeadingBlock,
    HorizontalRuleBlock,
    NumberedItemBlock,
    ParagraphBlock,
    TableBlock,
    parse_inline,
    parse_markdown,
)
from src.paper import (
    A4_HEIGHT_PX,
    A4_WIDTH_PX,
    PAPER_PRESETS,
    PaperLayout,
    apply_scan_effect,
    create_paper_page,
    render_print_calibration_page,
)
from src.pdf_builder import save_images_as_pdf
from src.physics import INK_PRESETS, HandwritingPhysics, PhysicsConfig
from src.renderer import HandwritingRenderer, RenderConfig
from src.watcher import start_folder_watcher

REPO_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_NOTES = REPO_ROOT / "tests" / "sample_notes.md"


class TestMarkdownParser(unittest.TestCase):
    def test_inline_formatting_and_highlights(self) -> None:
        spans = parse_inline("Plain ==key term== and `code_1` with **bold** and *italic*.")
        self.assertTrue(any(s.highlight and s.text == "key term" for s in spans))
        self.assertTrue(any(s.code and s.text == "code_1" for s in spans))
        self.assertTrue(any(s.bold and s.text == "bold" for s in spans))
        self.assertTrue(any(s.italic and s.text == "italic" for s in spans))

    def test_blocks_from_sample_notes(self) -> None:
        text = SAMPLE_NOTES.read_text(encoding="utf-8")
        blocks = parse_markdown(text)

        self.assertTrue(any(isinstance(b, HeadingBlock) and b.level == 1 for b in blocks))
        self.assertTrue(any(isinstance(b, HeadingBlock) and b.level == 2 for b in blocks))
        self.assertTrue(any(isinstance(b, HeadingBlock) and b.level == 3 for b in blocks))
        self.assertTrue(any(isinstance(b, ParagraphBlock) for b in blocks))
        self.assertTrue(any(isinstance(b, BulletItemBlock) and b.marker == "dot" for b in blocks))
        self.assertTrue(any(isinstance(b, BulletItemBlock) and b.marker == "dash" for b in blocks))
        self.assertTrue(any(isinstance(b, NumberedItemBlock) and b.number == 1 for b in blocks))
        self.assertTrue(any(isinstance(b, CodeBlock) and b.language == "python" for b in blocks))
        self.assertTrue(any(isinstance(b, CalloutBlock) and b.kind == "note" for b in blocks))
        self.assertTrue(any(isinstance(b, CalloutBlock) and b.kind == "important" for b in blocks))
        self.assertTrue(any(isinstance(b, TableBlock) and len(b.headers) == 4 and len(b.rows) == 4 for b in blocks))
        self.assertTrue(any(isinstance(b, HorizontalRuleBlock) for b in blocks))


class TestPhysicsAndFonts(unittest.TestCase):
    def test_seeded_physics_reproducible_and_bounded(self) -> None:
        cfg = PhysicsConfig(baseline_jitter_px=1.5, rotation_deg=1.2)
        p1 = HandwritingPhysics(seed=42, config=cfg)
        p2 = HandwritingPhysics(seed=42, config=cfg)
        ink = INK_PRESETS["blue_ballpoint"]

        for i in range(40):
            phase1 = p1.new_line_phase()
            phase2 = p2.new_line_phase()
            t1 = p1.glyph_transform(ink, i, i / 40.0, phase1)
            t2 = p2.glyph_transform(ink, i, i / 40.0, phase2)
            self.assertEqual(t1, t2)
            self.assertLessEqual(abs(t1.angle_deg), 1.2 + 1e-6)
            self.assertGreaterEqual(t1.alpha, 95)
            self.assertLessEqual(t1.alpha, 255)
            margin1 = p1.line_left_offset(i)
            margin2 = p2.line_left_offset(i)
            self.assertEqual(margin1, margin2)
            self.assertLessEqual(abs(margin1), cfg.margin_wave_amplitude_px + 1e-6)

    def test_offline_missing_font_raises_clear_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fm = FontManager(cache_dir=Path(tmp), offline=True)
            with self.assertRaises(FontUnavailableError) as ctx:
                fm.resolve_preset_path("neat")
            msg = str(ctx.exception)
            self.assertIn("Patrick Hand", msg)
            self.assertIn("--custom-font", msg)
            self.assertIn(tmp, msg)

    def test_custom_font_validation_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fm = FontManager(cache_dir=Path(tmp), offline=True)
            with self.assertRaises(FontUnavailableError):
                fm.resolve_custom_font(Path(tmp) / "missing.ttf")

            bad_file = Path(tmp) / "corrupt.ttf"
            bad_file.write_text("not a real font", encoding="utf-8")
            with self.assertRaises(FontUnavailableError):
                fm.resolve_custom_font(bad_file)


class TestPaperAndCalibration(unittest.TestCase):
    def test_all_paper_presets_are_a4_300dpi(self) -> None:
        for preset in PAPER_PRESETS:
            img = create_paper_page(PaperLayout(preset=preset))
            self.assertEqual(img.size, (A4_WIDTH_PX, A4_HEIGHT_PX))
            self.assertEqual(img.mode, "RGB")

    def test_print_calibration_page_dimensions(self) -> None:
        img = render_print_calibration_page(PaperLayout())
        self.assertEqual(img.size, (A4_WIDTH_PX, A4_HEIGHT_PX))
        # Ensure non-blank content was drawn.
        extrema = img.convert("L").getextrema()
        self.assertLess(extrema[0], 60)

    def test_scan_effect_changes_pixels_deterministically(self) -> None:
        base = create_paper_page(PaperLayout(preset="ruled"))
        s1 = apply_scan_effect(base, seed=7)
        s2 = apply_scan_effect(base, seed=7)
        self.assertEqual(s1.size, (A4_WIDTH_PX, A4_HEIGHT_PX))
        self.assertIsNone(ImageChops.difference(s1, s2).getbbox())
        self.assertIsNotNone(ImageChops.difference(base, s1).getbbox())


class TestEndToEndCLI(unittest.TestCase):
    def test_cli_print_calibration_creates_pdf(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_pdf = Path(tmp) / "cal.pdf"
            rc = cli.main(["--print-calibration", "--output", str(out_pdf)])
            self.assertEqual(rc, 0)
            self.assertTrue(out_pdf.is_file())
            self.assertGreater(out_pdf.stat().st_size, 15000)
            self.assertTrue(out_pdf.read_bytes().startswith(b"%PDF-"))

    def test_sample_notes_render_seeded_reproducible(self) -> None:
        system_font = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
        custom_font = system_font if system_font.is_file() else None
        text = SAMPLE_NOTES.read_text(encoding="utf-8")
        blocks = parse_markdown(text)

        # Prefer cached 'neat' font if already present, else fall back to system TTF in CI.
        fm = FontManager()
        use_preset = fm.list_cached_fonts().get("neat", False)
        cfg = RenderConfig(
            font_preset="neat",
            custom_font=None if use_preset else custom_font,
            ink_preset="blue_ballpoint",
            highlighter="yellow",
            paper_preset="ruled",
            title="OS Notes",
            date_text="2026-12-25",
            page_numbers=True,
            red_headings=True,
            seed=1234,
            offline=use_preset,
        )
        pages_a = HandwritingRenderer(cfg).render_blocks(blocks)
        pages_b = HandwritingRenderer(cfg).render_blocks(blocks)

        self.assertGreaterEqual(len(pages_a), 1)
        self.assertEqual(len(pages_a), len(pages_b))
        for pa, pb in zip(pages_a, pages_b):
            self.assertEqual(pa.size, (A4_WIDTH_PX, A4_HEIGHT_PX))
            self.assertIsNone(ImageChops.difference(pa, pb).getbbox())

        with tempfile.TemporaryDirectory() as tmp:
            pdf_path = save_images_as_pdf(pages_a, Path(tmp) / "sample.pdf", title="OS Notes")
            self.assertTrue(pdf_path.is_file())
            self.assertTrue(pdf_path.read_bytes().startswith(b"%PDF-"))

    def test_cli_clipboard_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_pdf = Path(tmp) / "clip.pdf"
            fm = FontManager()
            extra = [] if fm.list_cached_fonts().get("neat", False) else ["--custom-font", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]
            with mock.patch("handwrite_studio.pyperclip.paste", return_value="# Quick Note\n\n- ==Test== item"):
                rc = cli.main(["--clipboard", "--output", str(out_pdf), "--seed", "5", *extra])
            self.assertEqual(rc, 0)
            self.assertTrue(out_pdf.is_file())
            self.assertTrue(out_pdf.read_bytes().startswith(b"%PDF-"))

    def test_watch_mode_debounces_and_archives(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            watch_dir = Path(tmp) / "inbox"
            out_dir = Path(tmp) / "pdfs"
            watch_dir.mkdir()
            rendered_files = []

            def fake_render(src: Path, dest: Path) -> Path:
                rendered_files.append((src.name, dest))
                dest.parent.mkdir(parents=True, exist_ok=True)
                img = Image.new("RGB", (200, 280), (255, 255, 255))
                return save_images_as_pdf([img], dest)

            observer, handler = start_folder_watcher(
                watch_dir=watch_dir,
                render_callback=fake_render,
                output_dir=out_dir,
                debounce_seconds=0.2,
                process_existing_files=False,
            )
            try:
                note = watch_dir / "lecture_01.md"
                note.write_text("# Draft 1", encoding="utf-8")
                time.sleep(0.05)
                note.write_text("# Final Draft\n\n- ==Done==", encoding="utf-8")

                deadline = time.monotonic() + 5.0
                while time.monotonic() < deadline and not rendered_files:
                    time.sleep(0.1)

                self.assertEqual(len(rendered_files), 1)
                self.assertTrue((out_dir / "lecture_01.pdf").is_file())
                self.assertFalse(note.exists())
                self.assertTrue((watch_dir / "processed" / "lecture_01.md").is_file())
            finally:
                handler.cancel_pending()
                observer.stop()
                observer.join()

    def test_font_presets_complete(self) -> None:
        self.assertEqual(set(FONT_PRESETS.keys()), {"neat", "casual", "cursive", "fast_notes"})


if __name__ == "__main__":
    unittest.main()
