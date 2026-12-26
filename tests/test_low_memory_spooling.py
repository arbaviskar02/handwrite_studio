"""Tests verifying single-active-page disk spooling, streaming PDF assembly, font memoization, and bounded RSS."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import handwrite_studio as cli
import preview_app
from src.fonts import FontManager
from src.parser import parse_markdown
from src.pdf_builder import extract_pdf_text_blocks, save_spooled_pages_as_pdf
from src.renderer import HandwritingRenderer, RenderConfig

REPO_ROOT = Path(__file__).resolve().parent.parent


def _multipage_markdown(section_count: int) -> str:
    sections = []
    for i in range(1, section_count + 1):
        sections.append(
            f"# Section {i}\n\n"
            f"Paragraph with inline code `service_{i}()`, `doGet_{i}()`, `init_{i}()`, `destroy_{i}()` "
            f"and circled refs ① ② ③ ④ ⑤ ⑥ ⑦ ⑧.\n\n"
            + "\n\n".join(
                f"Note {i}.{j}: Detailed explanation line with `param_{j}` and ==highlight {j}==."
                for j in range(1, 14)
            )
        )
    return "\n\n".join(sections)


class TestLowMemorySpooling(unittest.TestCase):
    def test_single_active_page_spool_and_cleanup(self) -> None:
        md = _multipage_markdown(5)
        cfg = RenderConfig(
            font_slot="blend",
            font_mode="element",
            ink_preset="dark_gel",
            paper_preset="ruled",
            title="Spool Test",
            date_text="2026-12-26",
            page_numbers=True,
            footer=True,
            scan_effect=False,
            low_memory=True,
            seed=42,
            offline=True,
        )
        renderer = HandwritingRenderer(cfg)
        with tempfile.TemporaryDirectory() as tmp:
            spool_dir = Path(tmp) / "spool"
            out_pdf = Path(tmp) / "spooled.pdf"
            page_paths, sections = renderer.render_blocks_to_spool(parse_markdown(md), spool_dir)

            self.assertGreaterEqual(renderer.page_count, 4)
            self.assertEqual(renderer._max_concurrent_active_pages, 1)
            self.assertEqual(renderer.pages, [])
            self.assertIsNone(renderer._active_page)
            self.assertEqual(len(page_paths), renderer.page_count)
            self.assertEqual(len(sections), renderer.page_count)
            # Intermediate raw_*.png files must already be deleted once finalized.
            self.assertEqual(list(spool_dir.glob("raw_*.png")), [])

            save_spooled_pages_as_pdf(
                page_paths,
                out_pdf,
                title="Spool Test",
                page_sections=sections,
                delete_source_paths=True,
                low_memory=True,
            )
            self.assertEqual(list(spool_dir.glob("*.png")), [])

            blocks = extract_pdf_text_blocks(out_pdf)
            self.assertEqual(len(blocks), renderer.page_count)
            self.assertIn(f"Pg 1/{renderer.page_count}", blocks[0][0])
            self.assertIn(f"Pg {renderer.page_count}/{renderer.page_count}", blocks[-1][0])
            self.assertIn(f"Page 1 of {renderer.page_count}", blocks[0][2])
            self.assertIn(f"Page {renderer.page_count} of {renderer.page_count}", blocks[-1][2])

    def test_font_memoization_avoids_per_glyph_loads(self) -> None:
        md = (
            "# Font Cache Check\n\n"
            + " ".join(f"`code_{i}()`" for i in range(25))
            + "\n\n"
            + " ".join(["①", "②", "③", "④", "⑤", "⑥", "⑦", "⑧"] * 4)
            + "\n"
        )
        fm = FontManager(offline=True)
        cfg = RenderConfig(font_slot="blend", font_mode="element", ink_preset="dark_gel", paper_preset="ruled", seed=3, offline=True)
        renderer = HandwritingRenderer(cfg, font_manager=fm)

        load_calls = 0
        orig_load = fm.load

        def counted_load(*args, **kwargs):
            nonlocal load_calls
            load_calls += 1
            return orig_load(*args, **kwargs)

        fm.load = counted_load  # type: ignore[method-assign]
        with tempfile.TemporaryDirectory() as tmp:
            renderer.render_blocks_to_spool(parse_markdown(md), Path(tmp))

        self.assertLessEqual(renderer._fragment_font_load_count, 2)
        self.assertLessEqual(renderer._circled_font_load_count, 2)
        self.assertLessEqual(load_calls, 4, f"Expected memoized font loads, got {load_calls}")
        self.assertLessEqual(len(renderer._inline_code_font_cache), renderer._max_dynamic_font_cache)
        self.assertLessEqual(len(renderer._circled_digit_font_cache), renderer._max_dynamic_font_cache)

    def test_cli_low_memory_and_disk_spool_flags(self) -> None:
        parser = cli.build_parser()
        self.assertTrue(parser.parse_args(["--low-memory"]).low_memory)
        self.assertTrue(parser.parse_args(["--disk-spool"]).low_memory)

        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "notes.md"
            out_pdf = Path(tmp) / "out.pdf"
            preview_png = Path(tmp) / "p1.png"
            src.write_text(_multipage_markdown(2), encoding="utf-8")
            rc = cli.main(
                [
                    "--input", str(src),
                    "--output", str(out_pdf),
                    "--preview-png", str(preview_png),
                    "--font-slot", "blend",
                    "--ink", "dark_gel",
                    "--paper", "ruled",
                    "--page-numbers",
                    "--footer",
                    "--low-memory",
                    "--offline",
                    "--seed", "42",
                ]
            )
            self.assertEqual(rc, 0)
            self.assertTrue(out_pdf.is_file())
            self.assertTrue(preview_png.is_file())
            self.assertGreaterEqual(len(extract_pdf_text_blocks(out_pdf)), 2)

    def test_preview_sessions_store_paths_and_cleanup(self) -> None:
        state = preview_app.StudioState(offline=True)
        res = state.render({"markdown": "# UI Spool\n\nBody text.", "font_slot": "blend", "ink": "dark_gel", "paper": "ruled", "offline": True})
        sid = res["session_id"]
        td, paths, _, _ = state.sessions[sid]
        spool_dir = Path(td.name)
        self.assertTrue(spool_dir.is_dir())
        self.assertTrue(all(isinstance(p, Path) and p.is_file() for p in paths))
        pdf_bytes, _, _ = state.export_pdf({"session_id": sid, "low_memory": True})
        self.assertTrue(pdf_bytes.startswith(b"%PDF-"))
        state.cleanup_sessions()
        self.assertFalse(spool_dir.exists())

    def test_multipage_peak_rss_stays_bounded(self) -> None:
        probe = (
            "import json, sys, tempfile, tracemalloc\n"
            "from pathlib import Path\n"
            "from src.parser import parse_markdown\n"
            "from src.renderer import HandwritingRenderer, RenderConfig\n"
            "from src.pdf_builder import save_spooled_pages_as_pdf\n"
            "def peak_rss_mb():\n"
            "    if sys.platform == 'win32':\n"
            "        import ctypes\n"
            "        from ctypes import wintypes\n"
            "        class PROCESS_MEMORY_COUNTERS(ctypes.Structure):\n"
            "            _fields_ = [\n"
            "                ('cb', wintypes.DWORD),\n"
            "                ('PageFaultCount', wintypes.DWORD),\n"
            "                ('PeakWorkingSetSize', ctypes.c_size_t),\n"
            "                ('WorkingSetSize', ctypes.c_size_t),\n"
            "                ('QuotaPeakPagedPoolUsage', ctypes.c_size_t),\n"
            "                ('QuotaPagedPoolUsage', ctypes.c_size_t),\n"
            "                ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t),\n"
            "                ('QuotaNonPagedPoolUsage', ctypes.c_size_t),\n"
            "                ('PagefileUsage', ctypes.c_size_t),\n"
            "                ('PeakPagefileUsage', ctypes.c_size_t),\n"
            "            ]\n"
            "        pmc = PROCESS_MEMORY_COUNTERS()\n"
            "        pmc.cb = ctypes.sizeof(pmc)\n"
            "        k32 = ctypes.WinDLL('kernel32', use_last_error=True)\n"
            "        k32.GetCurrentProcess.restype = wintypes.HANDLE\n"
            "        k32.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESS_MEMORY_COUNTERS), wintypes.DWORD]\n"
            "        k32.K32GetProcessMemoryInfo.restype = wintypes.BOOL\n"
            "        if k32.K32GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb):\n"
            "            return pmc.PeakWorkingSetSize / (1024.0 * 1024.0)\n"
            "        _, peak = tracemalloc.get_traced_memory()\n"
            "        return peak / (1024.0 * 1024.0)\n"
            "    import resource\n"
            "    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0\n"
            "if sys.platform == 'win32':\n"
            "    tracemalloc.start()\n"
            "n = int(sys.argv[1])\n"
            "md = '\\n\\n'.join(f'# Page {i}\\n\\n' + '\\n\\n'.join(f'Line {i}.{j}: `code_{j}()` ==hl==' for j in range(28)) for i in range(n))\n"
            "cfg = RenderConfig(font_slot='blend', font_mode='element', ink_preset='dark_gel', paper_preset='ruled', page_numbers=True, footer=True, low_memory=True, seed=11, offline=True)\n"
            "r = HandwritingRenderer(cfg)\n"
            "with tempfile.TemporaryDirectory() as tmp:\n"
            "    paths, secs = r.render_blocks_to_spool(parse_markdown(md), Path(tmp))\n"
            "    save_spooled_pages_as_pdf(paths, Path(tmp) / 'out.pdf', page_sections=secs, delete_source_paths=True, low_memory=True)\n"
            "rss_mb = peak_rss_mb()\n"
            "print(json.dumps({'pages': r.page_count, 'max_active': r._max_concurrent_active_pages, 'rss_mb': round(rss_mb, 2)}))\n"
        )
        small = json.loads(subprocess.check_output([sys.executable, "-c", probe, "2"], cwd=REPO_ROOT, text=True))
        large = json.loads(subprocess.check_output([sys.executable, "-c", probe, "8"], cwd=REPO_ROOT, text=True))

        self.assertEqual(small["max_active"], 1)
        self.assertEqual(large["max_active"], 1)
        self.assertGreaterEqual(large["pages"], small["pages"] + 4)
        # In-memory List[PageCanvas] would add ~120-150 MB per extra A4 page (~700+ MB delta).
        # With single-active-page spooling + streaming PDF assembly, RSS delta stays bounded.
        delta_mb = large["rss_mb"] - small["rss_mb"]
        self.assertLess(
            delta_mb,
            160.0,
            f"Peak RSS scaled with page count: small={small}, large={large}, delta_mb={delta_mb:.2f}",
        )

    def test_wrap_code_lines_no_infinite_loop_on_long_tokens(self) -> None:
        cfg = RenderConfig(font_slot="blend", font_mode="element", font_size_px=54, ink_preset="dark_gel", offline=True)
        r = HandwritingRenderer(cfg)

        cases = [
            "a" * 5000,
            "    " + ("b" * 5000),
            "    @Column(name=\"very_long_column_name_without_spaces_1234567890_abcdefghijklmnopqrstuvwxyz\")",
            "        " + "prefix " + ("x" * 200),
            " " * 120,
        ]
        for raw in cases:
            wrapped = r._wrap_code_lines(raw, max_chars=36)
            self.assertGreaterEqual(len(wrapped), 1)
            self.assertLess(len(wrapped), 200, f"Unexpected runaway wrap count for len={len(raw)}: {len(wrapped)}")
            for line in wrapped:
                self.assertLessEqual(len(line), 36)
        # Non-whitespace characters must all survive wrapping without dropping tokens.
        long_token = "    " + ("Z" * 120)
        joined = "".join(ln.strip() for ln in r._wrap_code_lines(long_token, max_chars=24))
        self.assertEqual(joined, "Z" * 120)

    def test_runaway_page_safeguard_and_font_manager_lru_bound(self) -> None:
        from unittest.mock import patch
        import src.renderer as renderer_mod

        md = _multipage_markdown(4)
        cfg = RenderConfig(font_slot="blend", font_mode="element", ink_preset="dark_gel", paper_preset="ruled", offline=True)
        r = HandwritingRenderer(cfg)
        with tempfile.TemporaryDirectory() as tmp, patch.object(renderer_mod, "MAX_PAGES_PER_DOC", 2):
            with self.assertRaises(RuntimeError) as ctx:
                r.render_blocks_to_spool(parse_markdown(md), Path(tmp))
        msg = str(ctx.exception)
        self.assertIn("limit=2", msg)
        self.assertIn("block=", msg)
        self.assertIn("cursor_y=", msg)
        self.assertIn("max_width=", msg)

        fm = FontManager(offline=True, max_cache_size=4)
        body_rf = fm.resolve_slot("blend")
        for sz in range(20, 32):
            fm.load(body_rf.path, sz, variable_weight=body_rf.spec.variable_weight)
        self.assertEqual(len(fm._font_cache), 4)

    def test_pixel_dimension_guards_and_traceback_logging(self) -> None:
        import io
        from contextlib import redirect_stderr
        from unittest.mock import patch
        from PIL import Image
        from src.diagram_renderer import MAX_DIAGRAM_ITEMS, _check_diagram_buffer, render_diagram_block
        from src.effects import MAX_SCAN_DIM_PX, apply_scan_shader

        # Scan shader refuses oversized buffer before allocating intermediates.
        huge = Image.new("RGB", (MAX_SCAN_DIM_PX + 10, 200), (255, 255, 255))
        try:
            with self.assertRaises(ValueError):
                apply_scan_shader(huge, seed=1)
        finally:
            huge.close()

        # Diagram buffer check raises on oversized dimensions; render_diagram_block falls back to None.
        with self.assertRaises(ValueError):
            _check_diagram_buffer(5000, 4000)

        cfg = RenderConfig(font_slot="blend", ink_preset="dark_gel", paper_preset="ruled", offline=True)
        r = HandwritingRenderer(cfg)
        oversized_diag = "\n".join(f"[Node {i}] --> [Node {i+1}]" for i in range(MAX_DIAGRAM_ITEMS + 5))
        res = render_diagram_block(
            oversized_diag,
            "diagram",
            max_width=1600,
            label_font=r.body_font,
            root_font=r.h2_font,
            small_font=r.small_font,
            ink=r.ink,
            highlighter_name=r.default_hl_name,
            physics=r.physics,
        )
        self.assertIsNone(res)

        # CLI prints full traceback on unexpected RuntimeError.
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "boom.md"
            src.write_text("# Boom", encoding="utf-8")
            stderr_buf = io.StringIO()
            with patch.object(cli, "render_text_to_pdf", side_effect=RuntimeError("boom-detail")), redirect_stderr(stderr_buf):
                rc = cli.main(["--input", str(src), "--offline"])
            self.assertEqual(rc, 1)
            err_text = stderr_buf.getvalue()
            self.assertIn("Traceback (most recent call last):", err_text)
            self.assertIn("RuntimeError: boom-detail", err_text)


if __name__ == "__main__":
    unittest.main()
