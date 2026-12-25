#!/usr/bin/env python3
"""handwrite_studio — Offline-capable Markdown-to-handwritten A4 PDF CLI agent."""

from __future__ import annotations

import argparse
import sys
import time
from datetime import date, datetime
from pathlib import Path
from typing import List, Optional, Sequence

import pyperclip

from src.fonts import FONT_PRESETS, FontManager, FontUnavailableError
from src.md_parser import parse_markdown
from src.paper import PAPER_PRESETS, PaperLayout, render_print_calibration_page
from src.pdf_builder import save_images_as_pdf
from src.physics import HIGHLIGHTER_PRESETS, INK_PRESETS
from src.renderer import HandwritingRenderer, RenderConfig
from src.watcher import start_folder_watcher


def default_output_path(prefix: str = "handwritten") -> Path:
    """Generate an auto-timestamped output PDF path in the current working directory."""
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return Path.cwd() / f"{prefix}_{stamp}.pdf"


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="handwrite_studio.py",
        description="Convert Markdown/text notes, clipboard text, or watched folders into realistic 300 DPI handwritten A4 PDFs.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )

    src_group = parser.add_mutually_exclusive_group()
    src_group.add_argument("-i", "--input", type=Path, help="Input Markdown (.md) or text (.txt) file.")
    src_group.add_argument("-c", "--clipboard", action="store_true", help="Read note text from system clipboard via pyperclip.")
    src_group.add_argument("-w", "--watch", type=Path, help="Watch a folder for incoming .md/.txt files; moves processed files to <folder>/processed/.")
    src_group.add_argument("--print-calibration", action="store_true", help="Generate a 1-page A4 alignment test grid for pre-ruled sheets.")
    src_group.add_argument("--download-fonts", action="store_true", help="Pre-download and cache all built-in handwriting fonts for offline use.")

    parser.add_argument("-o", "--output", type=Path, help="Output PDF path (or output directory when using --watch). Auto-timestamped if omitted.")
    parser.add_argument("--seed", type=int, default=None, help="Integer RNG seed for reproducible jitter, drift, and scan texture.")

    style = parser.add_argument_group("Fonts, Ink & Highlighting")
    style.add_argument("--font", choices=sorted(FONT_PRESETS), default="neat", help="Built-in handwriting font preset.")
    style.add_argument("--custom-font", type=Path, default=None, help="Path to a custom local .ttf/.otf font file.")
    style.add_argument("--font-size", type=int, default=None, help="Override base font size in pixels at 300 DPI.")
    style.add_argument("--ink", choices=sorted(INK_PRESETS), default="blue_ballpoint", help="Ink instrument preset.")
    style.add_argument("--highlighter", choices=sorted(HIGHLIGHTER_PRESETS), default="yellow", help="Translucent marker color for ==highlighted== spans.")
    style.add_argument("--red-headings", action="store_true", help="Use crimson ink contrast for # and ## headings.")
    style.add_argument("--offline", action="store_true", help="Fail immediately if fonts are not cached instead of attempting downloads.")
    style.add_argument("--cache-dir", type=Path, default=None, help="Override font cache directory (default ~/.cache/handwrite_studio/fonts).")

    paper = parser.add_argument_group("Paper, Metadata & Calibration")
    paper.add_argument("--paper", choices=PAPER_PRESETS, default="ruled", help="A4 300 DPI paper background preset.")
    paper.add_argument("--title", type=str, default=None, help="Handwritten header title on page 1 (running header on later pages).")
    paper.add_argument("--date", type=str, default=date.today().strftime("%Y-%m-%d"), help="Header date string (pass '' to hide).")
    paper.add_argument("--page-numbers", action="store_true", help="Draw handwritten page numbers inside a top-right box.")
    paper.add_argument("--scan-effect", action="store_true", help="Apply subtle texture, warm lighting gradient, and slight flatbed skew.")
    paper.add_argument("--first-line-mm", type=float, default=34.0, help="Y position (mm) of the first body baseline.")
    paper.add_argument("--line-height-mm", type=float, default=8.0, help="Line pitch spacing (mm) between baselines.")
    paper.add_argument("--margin-line-mm", type=float, default=24.0, help="X position (mm) of the vertical margin rule.")
    paper.add_argument("--margin-left-mm", type=float, default=28.0, help="Left text margin (mm).")
    paper.add_argument("--margin-right-mm", type=float, default=16.0, help="Right text margin (mm).")
    paper.add_argument("--margin-bottom-mm", type=float, default=16.0, help="Bottom text margin (mm).")

    watch_grp = parser.add_argument_group("Watch Mode Options")
    watch_grp.add_argument("--debounce", type=float, default=0.8, help="Seconds to debounce rapid file writes in --watch mode.")
    watch_grp.add_argument("--no-initial-scan", action="store_true", help="Skip rendering pre-existing files when starting --watch.")

    return parser


def _build_layout(args: argparse.Namespace) -> PaperLayout:
    return PaperLayout(
        preset=args.paper,
        first_line_mm=args.first_line_mm,
        line_height_mm=args.line_height_mm,
        margin_line_mm=args.margin_line_mm,
        left_margin_mm=args.margin_left_mm,
        right_margin_mm=args.margin_right_mm,
        bottom_margin_mm=args.margin_bottom_mm,
    )


def _build_render_config(args: argparse.Namespace, title_override: Optional[str] = None) -> RenderConfig:
    date_text = args.date if args.date != "" else None
    return RenderConfig(
        font_preset=args.font,
        custom_font=args.custom_font,
        ink_preset=args.ink,
        highlighter=args.highlighter,
        paper_preset=args.paper,
        title=title_override if title_override is not None else args.title,
        date_text=date_text,
        page_numbers=args.page_numbers,
        red_headings=args.red_headings,
        scan_effect=args.scan_effect,
        seed=args.seed,
        font_size_px=args.font_size,
        offline=args.offline,
        cache_dir=args.cache_dir,
        layout=_build_layout(args),
    )


def render_text_to_pdf(
    text: str,
    output_path: Path,
    config: RenderConfig,
    font_manager: Optional[FontManager] = None,
) -> Path:
    """Parse Markdown text, render handwritten A4 pages, and write the PDF."""
    blocks = parse_markdown(text)
    renderer = HandwritingRenderer(config=config, font_manager=font_manager)
    if renderer.used_cursive_fallback:
        print("[fonts] Dancing Script unavailable; using Kalam fallback.", file=sys.stderr)
    pages = renderer.render_blocks(blocks)
    return save_images_as_pdf(pages, output_path=output_path, title=config.title or output_path.stem)


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI entrypoint."""
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.download_fonts:
            fm = FontManager(cache_dir=args.cache_dir, offline=args.offline)
            results = fm.download_all()
            print(f"Font cache directory: {fm.cache_dir}")
            for name, status in results.items():
                print(f"  - {name}: {status}")
            return 0

        if args.print_calibration:
            layout = _build_layout(args)
            out_path = args.output or default_output_path("print_calibration")
            page = render_print_calibration_page(layout)
            saved = save_images_as_pdf(
                [page],
                output_path=out_path,
                title="handwrite_studio A4 Print Calibration",
                subject="Pre-ruled notebook alignment grid (print at 100% Actual Size)",
            )
            print(f"Saved print calibration sheet -> {saved}")
            return 0

        if args.watch is not None:
            fm = FontManager(cache_dir=args.cache_dir, offline=args.offline)
            # Pre-validate font availability before starting watcher loop.
            fm.get_font_pair(preset=args.font, custom_font=args.custom_font)

            watch_dir = args.watch.expanduser().resolve()
            output_dir = args.output.expanduser().resolve() if args.output else watch_dir

            def handle_file(src_path: Path, pdf_target: Path) -> Path:
                content = src_path.read_text(encoding="utf-8")
                title = args.title if args.title is not None else src_path.stem.replace("_", " ").replace("-", " ").title()
                cfg = _build_render_config(args, title_override=title)
                return render_text_to_pdf(content, pdf_target, cfg, font_manager=fm)

            observer, handler = start_folder_watcher(
                watch_dir=watch_dir,
                render_callback=handle_file,
                output_dir=output_dir,
                debounce_seconds=args.debounce,
                process_existing_files=not args.no_initial_scan,
            )
            print(f"Watching '{watch_dir}' for .md/.txt files (PDFs -> '{output_dir}', archived -> '{watch_dir / 'processed'}'). Press Ctrl+C to stop.")
            try:
                while observer.is_alive():
                    time.sleep(0.5)
            except KeyboardInterrupt:
                print("\nStopping folder watcher...")
            finally:
                handler.cancel_pending()
                observer.stop()
                observer.join()
            return 0

        if args.clipboard:
            try:
                content = pyperclip.paste()
            except pyperclip.PyperclipException as exc:
                print(
                    f"Error: Unable to read system clipboard ({exc}).\n"
                    "On Linux install 'xclip' or 'xsel', or pass --input <file.md> instead.",
                    file=sys.stderr,
                )
                return 2
            if not content or not content.strip():
                print("Error: Clipboard is empty. Copy Markdown or text notes first.", file=sys.stderr)
                return 2
            out_path = args.output or default_output_path("handwritten_clipboard")
            cfg = _build_render_config(args)
            saved = render_text_to_pdf(content, out_path, cfg)
            print(f"Rendered clipboard notes -> {saved}")
            return 0

        if args.input is not None:
            input_path = args.input.expanduser().resolve()
            if not input_path.is_file():
                print(f"Error: Input file not found: {input_path}", file=sys.stderr)
                return 2
            content = input_path.read_text(encoding="utf-8")
            out_path = args.output or default_output_path(input_path.stem)
            cfg = _build_render_config(args)
            saved = render_text_to_pdf(content, out_path, cfg)
            print(f"Rendered '{input_path}' -> {saved}")
            return 0

        parser.print_help()
        print("\nError: Provide one of --input, --clipboard, --watch, --print-calibration, or --download-fonts.", file=sys.stderr)
        return 2

    except FontUnavailableError as exc:
        print(f"Font error:\n{exc}", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"Unexpected error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
