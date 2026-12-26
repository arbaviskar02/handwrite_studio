"""Targeted unit tests for heading code-pill underline polish, Date dedup, and dynamic UI API contract."""

from __future__ import annotations

import base64
import json
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

import handwrite_studio as cli
import preview_app
from src.fonts import load_fonts_config
from src.parser import parse_markdown
from src.renderer import HandwritingRenderer, RenderConfig, _normalize_date_text, _underline_segments


class TestVisualPolish(unittest.TestCase):
    def test_heading_code_pill_underline_offset_and_break(self) -> None:
        md = "## `service()` and `doGet()`\n\nBody paragraph."
        blocks = parse_markdown(md)
        cfg = RenderConfig(
            font_slot="blend",
            font_mode="element",
            ink_preset="dark_gel",
            paper_preset="ruled",
            red_headings=True,
            seed=42,
            offline=True,
        )
        renderer = HandwritingRenderer(cfg)
        renderer.render_blocks_with_sections(blocks)

        self.assertEqual(len(renderer._heading_underlines), 1)
        info = renderer._heading_underlines[0]
        pill_rects = info["pill_rects"]
        segments = info["segments"]
        ul_y = info["ul_y"]

        self.assertEqual(len(pill_rects), 2, "Expected two inline code pill boxes for service() and doGet()")
        for px0, px1, py1 in pill_rects:
            # Underline must sit strictly below the bottom edge of every pill box.
            self.assertGreater(ul_y, py1 + 4.0)
            # Every underline segment must be horizontally disjoint from every pill box.
            for sx0, sx1 in segments:
                overlaps = sx0 < px1 and sx1 > px0
                self.assertFalse(overlaps, f"Underline segment ({sx0}, {sx1}) cut through pill ({px0}, {px1})")

        # Pure helper sanity check.
        segs = _underline_segments(0.0, 200.0, [(40.0, 80.0, 100.0), (120.0, 160.0, 100.0)], gap_pad=5.0)
        self.assertEqual(segs, [(0.0, 35.0), (85.0, 115.0), (165.0, 200.0)])

    def test_duplicate_date_suppression_and_normalization(self) -> None:
        self.assertEqual(_normalize_date_text("Date: 2026-12-26"), "2026-12-26")
        self.assertEqual(_normalize_date_text("  date :  2026-12-26 "), "2026-12-26")
        self.assertIsNone(_normalize_date_text("   "))

        # Case 1: Markdown already has matching Date: line -> suppress duplicate in page 1 header.
        md_with_date = "Date: 2026-12-26\n\n# Lecture Notes\n\nHello world."
        cfg = RenderConfig(
            font_slot="blend",
            ink_preset="dark_gel",
            paper_preset="ruled",
            title="Web Java Day 1",
            date_text="2026-12-26",
            page_numbers=True,
            footer=True,
            seed=7,
            offline=True,
        )
        _, sections = HandwritingRenderer(cfg).render_blocks_with_sections(parse_markdown(md_with_date))
        self.assertFalse(any("Date:" in ln for ln in sections[0].header), f"Unexpected duplicate Date in header: {sections[0].header}")
        self.assertTrue(any("Date: 2026-12-26" in ln for ln in sections[0].body))

        # Case 2: Pre-prefixed --date "Date: 2026-12-26" must never emit "Date: Date:".
        md_no_date = "# Lecture Notes\n\nClean sheet."
        cfg2 = RenderConfig(
            font_slot="blend",
            ink_preset="dark_gel",
            paper_preset="ruled",
            title="Clean Doc",
            date_text="Date: 2026-12-26",
            page_numbers=True,
            footer=True,
            seed=7,
            offline=True,
        )
        _, sections2 = HandwritingRenderer(cfg2).render_blocks_with_sections(parse_markdown(md_no_date))
        joined = sections2[0].combined_text()
        self.assertNotIn("Date: Date:", joined)
        self.assertIn("Date: 2026-12-26", sections2[0].header)

        # Case 3: Markdown already declares a DIFFERENT Date: line -> still suppress page 1 CLI header Date.
        md_other_date = "# Day 3 Notes\n\nDate: 2026-12-20\n\nEntity annotations."
        cfg3 = RenderConfig(
            font_slot="blend",
            ink_preset="dark_gel",
            paper_preset="ruled",
            title="Day 3",
            date_text="2026-12-26",
            page_numbers=True,
            footer=True,
            seed=7,
            offline=True,
        )
        _, sections3 = HandwritingRenderer(cfg3).render_blocks_with_sections(parse_markdown(md_other_date))
        self.assertFalse(
            any("Date:" in ln for ln in sections3[0].header),
            f"CLI header Date should be suppressed when document declares its own Date: {sections3[0].header}",
        )
        self.assertTrue(any("Date: 2026-12-20" in ln for ln in sections3[0].body))


class TestStudioUIConfigContract(unittest.TestCase):
    def test_api_config_matches_argparse_and_fonts_json(self) -> None:
        parser = cli.build_parser()
        actions = {act.dest: act for act in parser._actions}
        fcfg = load_fonts_config()

        server = preview_app.create_server("127.0.0.1", 0, offline=True)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/config", timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))

            for key in ("font_slot", "font_mode", "font", "ink", "highlighter", "paper", "promote_slot"):
                expected = [str(c) for c in actions[key].choices]
                self.assertEqual(data["cli_choices"][key], expected, f"UI choices drifted for --{key}")

            for geo_key in (
                "first_line_mm",
                "line_height_mm",
                "margin_line_mm",
                "margin_left_mm",
                "margin_right_mm",
                "margin_bottom_mm",
            ):
                self.assertAlmostEqual(data["cli_defaults"][geo_key], float(actions[geo_key].default))

            self.assertEqual(data["element_map"], dict(fcfg.element_map))
            self.assertEqual(set(data["slot_status"].keys()), set(fcfg.slots.keys()))
            self.assertEqual(data["slot_status"]["cursive"]["file"], "Caveat-Regular.ttf")
            self.assertEqual(data["cli_executable"], preview_app._active_python_executable())
            self.assertEqual(data["cli_prog"], parser.prog or "handwrite_studio.py")

            # Verify CLI readout box avoids mid-word wrapping and emits active executable, --date, and line breaks.
            html = preview_app.INDEX_HTML
            self.assertNotIn("word-break: break-all", html)
            self.assertIn("word-break: normal", html)
            self.assertIn("white-space: pre-wrap", html)
            self.assertIn("state.cliExecutable", html)
            self.assertIn("state.cliProg", html)
            self.assertIn("--date ${quoteArg(cleanDate)}", html)
            self.assertIn('parts.join(" \\\\\\n  ")', html)

            # Verify calibration endpoint returns valid A4 PDF + preview image.
            cal_req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/calibration",
                data=json.dumps({"paper": "ruled"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(cal_req, timeout=20) as resp:
                cal = json.loads(resp.read().decode("utf-8"))
                pdf_bytes = base64.b64decode(cal["pdf_b64"])
                self.assertTrue(pdf_bytes.startswith(b"%PDF-"))
                self.assertTrue(cal["preview_url"].startswith("data:image/png;base64,"))

            # Verify batch endpoint renders folder without deleting sources.
            with tempfile.TemporaryDirectory() as tmp:
                in_dir = Path(tmp) / "notes"
                out_dir = Path(tmp) / "build"
                in_dir.mkdir()
                (in_dir / "a.md").write_text("# Batch Test\n\n==Item==", encoding="utf-8")
                b_req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/batch",
                    data=json.dumps({
                        "batch_dir": str(in_dir),
                        "out_dir": str(out_dir),
                        "font_slot": "blend",
                        "ink": "dark_gel",
                        "paper": "ruled",
                        "offline": True,
                    }).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(b_req, timeout=20) as resp:
                    batch_res = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual(batch_res["count"], 1)
                    self.assertTrue((out_dir / "a.pdf").is_file())
                    self.assertTrue((in_dir / "a.md").is_file())
        finally:
            server._studio_state.stop_watch()  # type: ignore[attr-defined]
            server._studio_state.cleanup_sessions()  # type: ignore[attr-defined]
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)


if __name__ == "__main__":
    unittest.main()
