"""Unit and end-to-end smoke tests for handwrite_studio."""

from __future__ import annotations

import json
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from PIL import Image, ImageChops

import handwrite_studio as cli
import preview_app
from src.effects import (
    HIGHLIGHTER_PRESETS,
    INK_PRESETS,
    apply_scan_shader,
    draw_chisel_highlighter_stroke,
    resolve_highlighter_name,
)
from src.fonts import FONT_PRESETS, FONT_SLOTS, FontManager, FontUnavailableError, load_fonts_config, validate_font_file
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
    normalize_paper_preset,
    render_print_calibration_page,
)
from src.pdf_builder import save_images_as_pdf
from src.physics import HandwritingPhysics, PhysicsConfig
from src.renderer import HandwritingRenderer, RenderConfig
from src.watcher import start_folder_watcher

REPO_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_NOTES = REPO_ROOT / "tests" / "sample_notes.md"
SAMPLE_JSP = REPO_ROOT / "tests" / "sample_jsp_notes.md"


class TestMarkdownParser(unittest.TestCase):
    def test_inline_formatting_and_highlights(self) -> None:
        spans = parse_inline(
            'Plain ==key term==, [hl:green]mint[/hl], <u>under</u>, __also under__, [circle]Bean[/circle], '
            '`code_1`, **bold**, *italic*, <jsp:useBean property="age" value="35" />, and <%= myAge %>.'
        )
        self.assertTrue(any(s.highlight and s.text == "key term" for s in spans))
        self.assertTrue(any(s.highlight and s.highlight_color == "green" and s.text == "mint" for s in spans))
        self.assertTrue(any(s.underline and s.text == "under" for s in spans))
        self.assertTrue(any(s.underline and s.text == "also under" for s in spans))
        self.assertTrue(any(s.circled and s.text == "Bean" for s in spans))
        self.assertTrue(any(s.code and s.text == "code_1" for s in spans))
        self.assertTrue(any(s.bold and s.text == "bold" for s in spans))
        self.assertTrue(any(s.italic and s.text == "italic" for s in spans))
        joined = "".join(s.text for s in spans)
        self.assertIn('<jsp:useBean property="age" value="35" />', joined)
        self.assertIn("<%= myAge %>", joined)

    def test_circled_list_and_jsp_code_block(self) -> None:
        blocks = parse_markdown(SAMPLE_JSP.read_text(encoding="utf-8"))
        circled_items = [b for b in blocks if isinstance(b, NumberedItemBlock) and b.circled]
        self.assertGreaterEqual(len(circled_items), 3)
        self.assertEqual([b.number for b in circled_items[:3]], [1, 2, 3])

        code_blocks = [b for b in blocks if isinstance(b, CodeBlock)]
        self.assertTrue(code_blocks)
        self.assertIn('<jsp:setProperty name="user" property="age" value="35" />', code_blocks[0].code)
        self.assertIn("    <jsp:setProperty", code_blocks[0].code)  # Indentation preserved!
        self.assertIn("<%= myAge %>", code_blocks[0].code)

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


class TestPhysicsEffectsAndFonts(unittest.TestCase):
    def test_seeded_physics_reproducible_and_code_dampened(self) -> None:
        cfg = PhysicsConfig(baseline_jitter_px=1.5, rotation_deg=1.2, line_slant_drift_deg=0.2)
        p1 = HandwritingPhysics(seed=42, config=cfg)
        p2 = HandwritingPhysics(seed=42, config=cfg)
        ink = INK_PRESETS["dark_gel"]

        for i in range(40):
            phase1 = p1.new_line_phase()
            phase2 = p2.new_line_phase()
            t1 = p1.glyph_transform(ink, i, i / 40.0, phase1)
            t2 = p2.glyph_transform(ink, i, i / 40.0, phase2)
            self.assertEqual(t1, t2)
            self.assertLessEqual(abs(t1.angle_deg), 1.2 + 1e-6)
            self.assertGreaterEqual(t1.alpha, 95)
            self.assertLessEqual(t1.alpha, 255)
            m1 = p1.line_left_offset(i)
            m2 = p2.line_left_offset(i)
            self.assertEqual(m1, m2)
            self.assertLessEqual(abs(m1), cfg.margin_wave_amplitude_px + 1e-6)

        pc = HandwritingPhysics(seed=9, config=cfg)
        code_tfs = [pc.glyph_transform(ink, i, i / 20.0, 0.5, line_slant_deg=0.8, code_mode=True) for i in range(20)]
        self.assertTrue(all(abs(t.angle_deg) <= 1.2 * 0.18 + 1e-6 for t in code_tfs))
        self.assertTrue(all(abs(t.dy) <= 1.5 * 0.14 + 1e-6 for t in code_tfs))

    def test_effects_presets_and_multiply_highlighter(self) -> None:
        for req_ink in ("dark_gel", "blue_ballpoint", "black_fine", "red_margin"):
            self.assertIn(req_ink, INK_PRESETS)
        for req_hl in ("yellow_pastel", "green_mint", "pink_soft", "blue_sky", "orange_warn"):
            self.assertIn(req_hl, HIGHLIGHTER_PRESETS)
        self.assertEqual(resolve_highlighter_name("green"), "green_mint")
        self.assertEqual(resolve_highlighter_name("yellow"), "yellow_pastel")

        white = Image.new("RGB", (260, 80), (255, 255, 255))
        orig = white.copy()
        draw_chisel_highlighter_stroke(HandwritingPhysics(seed=5).rng, white, 20, 22, 220, 56, HIGHLIGHTER_PRESETS["green_mint"])
        self.assertIsNotNone(ImageChops.difference(orig, white).getbbox())

    def test_fonts_config_4_slots_and_element_mode(self) -> None:
        fcfg = load_fonts_config()
        self.assertEqual(set(fcfg.slots.keys()), set(FONT_SLOTS))
        self.assertEqual(fcfg.element_map["body"], "blend")
        self.assertEqual(fcfg.element_map["heading"], "cursive")
        self.assertEqual(fcfg.element_map["code"], "playpen")

        fm = FontManager()
        if all(fm.list_cached_fonts().get(k, False) for k in ("neat", "cursive", "playpen")):
            roles = fm.resolve_element_slots(mode="element", active_slot="blend")
            self.assertEqual(roles["body"].slot, "blend")
            self.assertEqual(roles["heading"].slot, "cursive")
            self.assertEqual(roles["code"].slot, "playpen")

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

    def test_font_validation_gate_generates_report_and_png(self) -> None:
        # Patrick Hand lacks native ①/② so the gate must flag them; DejaVuSans has full coverage.
        dejavu = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
        if dejavu.is_file():
            with tempfile.TemporaryDirectory() as tmp:
                out_png = Path(tmp) / "val.png"
                report = validate_font_file(dejavu, output_image=out_png)
                self.assertTrue(out_png.is_file())
                self.assertTrue(report.passed, report.format_text())


class TestPaperAndCalibration(unittest.TestCase):
    def test_all_paper_presets_are_a4_300dpi(self) -> None:
        self.assertEqual(normalize_paper_preset("unruled"), "plain")
        for preset in (*PAPER_PRESETS, "unruled"):
            img = create_paper_page(PaperLayout(preset=preset))
            self.assertEqual(img.size, (A4_WIDTH_PX, A4_HEIGHT_PX))
            self.assertEqual(img.mode, "RGB")

    def test_print_calibration_page_dimensions(self) -> None:
        img = render_print_calibration_page(PaperLayout())
        self.assertEqual(img.size, (A4_WIDTH_PX, A4_HEIGHT_PX))
        self.assertLess(img.convert("L").getextrema()[0], 60)

    def test_scan_shader_changes_pixels_deterministically(self) -> None:
        base = create_paper_page(PaperLayout(preset="ruled"))
        s1 = apply_scan_shader(base, seed=7)
        s2 = apply_scan_effect(base, seed=7)
        self.assertEqual(s1.size, (A4_WIDTH_PX, A4_HEIGHT_PX))
        self.assertIsNone(ImageChops.difference(s1, s2).getbbox())
        self.assertIsNotNone(ImageChops.difference(base, s1).getbbox())


class TestEndToEndCLIAndPreview(unittest.TestCase):
    def test_cli_print_calibration_creates_pdf(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_pdf = Path(tmp) / "cal.pdf"
            rc = cli.main(["--print-calibration", "--output", str(out_pdf)])
            self.assertEqual(rc, 0)
            self.assertTrue(out_pdf.is_file())
            self.assertTrue(out_pdf.read_bytes().startswith(b"%PDF-"))

    def test_dark_gel_ruled_backward_compat_and_reproducible(self) -> None:
        text = SAMPLE_NOTES.read_text(encoding="utf-8")
        blocks = parse_markdown(text)
        fm = FontManager()
        use_preset = fm.list_cached_fonts().get("neat", False)
        custom_font = None if use_preset else Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
        cfg = RenderConfig(
            font_preset="neat",
            custom_font=custom_font,
            ink_preset="dark_gel",
            highlighter="yellow_pastel",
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
        self.assertEqual(len(pages_a), len(pages_b))
        for pa, pb in zip(pages_a, pages_b):
            self.assertEqual(pa.size, (A4_WIDTH_PX, A4_HEIGHT_PX))
            self.assertIsNone(ImageChops.difference(pa, pb).getbbox())

    def test_cli_clipboard_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_pdf = Path(tmp) / "clip.pdf"
            fm = FontManager()
            extra = [] if fm.list_cached_fonts().get("neat", False) else ["--custom-font", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]
            with mock.patch("handwrite_studio.pyperclip.paste", return_value="# Quick Note\n\n- ==Test== item"):
                rc = cli.main(["--clipboard", "--output", str(out_pdf), "--seed", "5", *extra])
            self.assertEqual(rc, 0)
            self.assertTrue(out_pdf.read_bytes().startswith(b"%PDF-"))

    def test_watch_mode_debounces_and_archives(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            watch_dir = Path(tmp) / "inbox"
            out_dir = Path(tmp) / "out"
            watch_dir.mkdir()
            rendered_files = []

            def fake_render(src: Path, dest: Path) -> Path:
                rendered_files.append((src.name, dest))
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
                self.assertTrue((watch_dir / "processed" / "lecture_01.md").is_file())
            finally:
                handler.cancel_pending()
                observer.stop()
                observer.join()

    def test_preview_app_api_roundtrip(self) -> None:
        server = preview_app.create_server("127.0.0.1", 0, offline=True)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/config", timeout=10) as resp:
                cfg = json.loads(resp.read().decode("utf-8"))
                self.assertIn("blend", cfg["font_slots"])
                self.assertIn("dark_gel", cfg["inks"])
                self.assertIn("green_mint", cfg["highlighters"])

            req_body = json.dumps({
                "markdown": "# Smoke\n\n① [hl:green]Hello[/hl] `<jsp:useBean property=\"age\" value=\"35\" />`",
                "font_slot": "blend",
                "font_mode": "document",
                "ink": "dark_gel",
                "highlighter": "yellow_pastel",
                "paper": "ruled",
                "scan": False,
                "seed": 11,
            }).encode("utf-8")
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/render",
                data=req_body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=20) as resp:
                rendered = json.loads(resp.read().decode("utf-8"))
                self.assertGreaterEqual(rendered["page_count"], 1)
                self.assertTrue(rendered["pages"][0].startswith("data:image/png;base64,"))

            exp_req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/export",
                data=json.dumps({"session_id": rendered["session_id"]}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(exp_req, timeout=20) as resp:
                pdf_bytes = resp.read()
                self.assertTrue(pdf_bytes.startswith(b"%PDF-"))
        finally:
            server._studio_state.stop_watch()  # type: ignore[attr-defined]
            server._studio_state.cleanup_sessions()  # type: ignore[attr-defined]
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)

    def test_font_presets_include_playpen(self) -> None:
        self.assertEqual(set(FONT_PRESETS.keys()), {"neat", "playpen", "casual", "cursive", "fast_notes"})


if __name__ == "__main__":
    unittest.main()
