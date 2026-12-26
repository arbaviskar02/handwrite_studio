#!/usr/bin/env python3
"""handwrite_studio — Modular A4 handwritten PDF studio CLI agent."""

from __future__ import annotations

import argparse
import sys
import tempfile
import time
import traceback
from datetime import date, datetime
from pathlib import Path
from typing import List, Optional, Sequence

import pyperclip

from src.effects import ALL_HIGHLIGHTER_NAMES, INK_PRESETS, resolve_highlighter_name
from src.fonts import (
    FONT_MODES,
    FONT_PRESETS,
    FONT_SLOTS,
    FontManager,
    FontUnavailableError,
    promote_font_to_slot,
    validate_font_file,
)
from src.paper import (
    PAPER_CHOICES,
    PROFILE_CHOICES,
    PaperLayout,
    normalize_paper_preset,
    render_print_calibration_page,
    resolve_render_profile,
)
from src.parser import parse_markdown
from src.pdf_builder import save_images_as_pdf, save_spooled_pages_as_pdf
from src.qa_audit import QAReport, audit_rendered_pdf
from src.renderer import HandwritingRenderer, RenderConfig
from src.watcher import SUPPORTED_EXTENSIONS, start_folder_watcher


def _explicit_cli_flags(argv: Optional[Sequence[str]]) -> set[str]:
    """Collect explicit ``--flag`` names provided on the CLI so they override ``--profile`` defaults."""
    raw = list(argv) if argv is not None else sys.argv[1:]
    flags: set[str] = set()
    for token in raw:
        if token == "--":
            break
        if token.startswith("--"):
            flags.add(token.split("=", 1)[0])
        elif token.startswith("-") and len(token) == 2:
            flags.add(token)
    return flags


def default_output_path(prefix: str = "handwritten") -> Path:
    """Generate an auto-timestamped output PDF path in the current working directory."""
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return Path.cwd() / f"{prefix}_{stamp}.pdf"


def build_parser() -> argparse.ArgumentParser:
    """Build the backward-compatible studio CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="handwrite_studio.py",
        description="Convert Markdown/text notes, clipboard text, watched folders, or batch folders into realistic 300 DPI handwritten A4 PDFs.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )

    src_group = parser.add_mutually_exclusive_group()
    src_group.add_argument("-i", "--input", type=Path, help="Input Markdown (.md) or text (.txt) file.")
    src_group.add_argument("-b", "--batch", type=Path, help="Batch-render all .md/.txt files in a folder to --out-dir (leaves sources untouched).")
    src_group.add_argument("-c", "--clipboard", action="store_true", help="Read note text from system clipboard via pyperclip.")
    src_group.add_argument("-w", "--watch", type=Path, help="Watch a folder for new/modified .md/.txt files; moves processed files to <folder>/processed/.")
    src_group.add_argument("--print-calibration", action="store_true", help="Generate a 1-page A4 alignment test grid for pre-ruled sheets.")
    src_group.add_argument("--download-fonts", action="store_true", help="Pre-download and cache all built-in handwriting fonts for offline use.")
    src_group.add_argument("--validate-font", type=Path, default=None, help="Run the font validation gate on a .ttf/.otf file before promoting it into a slot.")

    parser.add_argument("-o", "--output", type=Path, help="Output PDF path (or output directory for --batch/--watch). Auto-timestamped if omitted.")
    parser.add_argument("--out-dir", "--output-dir", dest="output_dir", type=Path, default=None, help="Output directory for --batch or --watch mode.")
    parser.add_argument("--preview-png", type=Path, default=None, help="Optional path to also save a PNG preview of page 1.")
    parser.add_argument("--seed", type=int, default=None, help="Integer RNG seed for reproducible jitter, slant drift, and scan shader.")
    parser.add_argument(
        "--low-memory",
        "--disk-spool",
        dest="low_memory",
        action="store_true",
        help="Force aggressive GC between disk-spooled pages (single-active-page disk spooling is enabled by default for CLI/batch/watch).",
    )

    style = parser.add_argument_group("Fonts, Ink & Highlighting")
    style.add_argument("--profile", choices=PROFILE_CHOICES, default=None, help="Opinionated preset bundle: 'screen', 'xerox', or 'reader' (explicit flags override profile defaults).")
    style.add_argument("--font-slot", choices=FONT_SLOTS, default=None, help="4-slot font selector backed by config/fonts.json (blend, playpen, cursive, wildcard).")
    style.add_argument("--font-mode", choices=FONT_MODES, default="document", help="'document' uses one slot/preset globally; 'element' routes body/heading/quote/code via config/fonts.json.")
    style.add_argument("--font-config", type=Path, default=None, help="Path to custom fonts.json config file (default config/fonts.json).")
    style.add_argument("--font", choices=sorted(FONT_PRESETS), default="neat", help="Legacy preset selector (used when --font-slot and --custom-font are omitted).")
    style.add_argument("--custom-font", type=Path, default=None, help="Path to a custom local .ttf/.otf font file.")
    style.add_argument("--font-size", type=int, default=None, help="Override base font size in pixels at 300 DPI.")
    style.add_argument("--ink", choices=sorted(INK_PRESETS), default="dark_gel", help="Ink instrument preset.")
    style.add_argument("--highlighter", choices=ALL_HIGHLIGHTER_NAMES, default="yellow_pastel", help="Default highlighter preset for ==highlighted== spans.")
    style.add_argument("--red-headings", action="store_true", help="Use crimson ink contrast for # and ## headings.")
    style.add_argument("--circle-headers", action="store_true", help="Draw a hand-looped circle annotation around H1 headings.")
    style.add_argument("--section-dividers", action=argparse.BooleanOptionalAction, default=False, help="Draw subtle divider rules above H2 sections (enabled automatically by --profile reader).")
    style.add_argument("--exam-trap-rails", action=argparse.BooleanOptionalAction, default=False, help="Draw crimson left-rail accent bars and margin markers on Exam Trap blocks (enabled automatically by --profile reader/screen/xerox).")
    style.add_argument("--offline", action="store_true", help="Fail immediately if fonts are not cached instead of attempting downloads.")
    style.add_argument("--cache-dir", type=Path, default=None, help="Override font cache directory (default ~/.cache/handwrite_studio/fonts).")

    validate_grp = parser.add_argument_group("Font Validation Gate")
    validate_grp.add_argument("--validate-out", type=Path, default=None, help="Output PNG path for the --validate-font visual inspection card.")
    validate_grp.add_argument("--promote-slot", choices=FONT_SLOTS, default=None, help="If --validate-font passes, copy the font into fonts/custom/ and assign it to this slot in config/fonts.json.")

    qa_grp = parser.add_argument_group("Post-Render QA Audit")
    qa_grp.add_argument("--qa-report", nargs="?", const="console", default=None, metavar="JSON_PATH", help="Audit rendered PDF 3 Tr text layer and block placements against source Markdown (optionally write JSON to JSON_PATH).")
    qa_grp.add_argument("--qa-strict", action="store_true", help="Exit non-zero (code 3) if --qa-report finds errors (PDF is still saved).")

    paper = parser.add_argument_group("Paper, Metadata & Calibration")
    paper.add_argument("--paper", choices=PAPER_CHOICES, default="ruled", help="A4 300 DPI paper background preset ('unruled' is an alias for 'plain').")
    paper.add_argument("--title", type=str, default=None, help="Handwritten header/footer document title.")
    paper.add_argument("--date", type=str, default=date.today().strftime("%Y-%m-%d"), help="Header/footer date string (pass '' to hide).")
    paper.add_argument("--page-numbers", action="store_true", help="Draw handwritten page numbers inside a top-right box (Pg X/Y).")
    paper.add_argument("--footer", action="store_true", help="Draw bottom metadata footer (title/custom text, date, and 'Page X of Y').")
    paper.add_argument("--footer-text", type=str, default=None, help="Override left-side footer label (defaults to --title).")
    paper.add_argument("--scan", "--scan-effect", dest="scan_effect", action="store_true", help="Apply scan-effect shader (grain, vignette, 0.2-0.5 deg skew, light contrast compression).")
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


def _build_layout(args: argparse.Namespace, explicit_flags: Optional[set[str]] = None) -> PaperLayout:
    flags = explicit_flags or set()
    prof = resolve_render_profile(getattr(args, "profile", None))
    paper_val = args.paper if (prof is None or "--paper" in flags) else prof.paper
    first_line = args.first_line_mm if (prof is None or "--first-line-mm" in flags) else prof.first_line_mm
    line_h = args.line_height_mm if (prof is None or "--line-height-mm" in flags) else prof.line_height_mm
    margin_line = args.margin_line_mm if (prof is None or "--margin-line-mm" in flags) else prof.margin_line_mm
    left_m = args.margin_left_mm if (prof is None or "--margin-left-mm" in flags) else prof.left_margin_mm
    right_m = args.margin_right_mm if (prof is None or "--margin-right-mm" in flags) else prof.right_margin_mm
    bottom_m = args.margin_bottom_mm if (prof is None or "--margin-bottom-mm" in flags) else prof.bottom_margin_mm
    return PaperLayout(
        preset=normalize_paper_preset(paper_val),
        first_line_mm=first_line,
        line_height_mm=line_h,
        margin_line_mm=margin_line,
        left_margin_mm=left_m,
        right_margin_mm=right_m,
        bottom_margin_mm=bottom_m,
    )


def _build_render_config(
    args: argparse.Namespace,
    title_override: Optional[str] = None,
    base_dir: Optional[Path] = None,
    explicit_flags: Optional[set[str]] = None,
) -> RenderConfig:
    flags = explicit_flags or set()
    prof = resolve_render_profile(getattr(args, "profile", None))
    date_text = args.date if args.date != "" else None

    paper_val = args.paper if (prof is None or "--paper" in flags) else prof.paper
    ink_val = args.ink if (prof is None or "--ink" in flags) else prof.ink
    hl_val = args.highlighter if (prof is None or "--highlighter" in flags) else prof.highlighter
    red_headings = args.red_headings if (prof is None or "--red-headings" in flags) else prof.red_headings
    scan_effect = args.scan_effect if (prof is None or "--scan" in flags or "--scan-effect" in flags) else prof.scan_effect
    page_numbers = args.page_numbers if (prof is None or "--page-numbers" in flags) else prof.page_numbers
    footer = args.footer if (prof is None or "--footer" in flags) else prof.footer
    font_size = args.font_size if (prof is None or "--font-size" in flags) else prof.font_size_px
    sec_div_set = ("--section-dividers" in flags) or ("--no-section-dividers" in flags)
    trap_rail_set = ("--exam-trap-rails" in flags) or ("--no-exam-trap-rails" in flags)
    section_dividers = bool(getattr(args, "section_dividers", False)) if (prof is None or sec_div_set) else prof.section_dividers
    exam_trap_rails = bool(getattr(args, "exam_trap_rails", False)) if (prof is None or trap_rail_set) else prof.exam_trap_rails

    return RenderConfig(
        font_preset=args.font,
        font_slot=args.font_slot,
        font_mode=args.font_mode,
        font_config=args.font_config,
        custom_font=args.custom_font,
        ink_preset=ink_val,
        highlighter=resolve_highlighter_name(hl_val),
        paper_preset=normalize_paper_preset(paper_val),
        title=title_override if title_override is not None else args.title,
        date_text=date_text,
        page_numbers=page_numbers,
        footer=footer,
        footer_text=args.footer_text,
        red_headings=red_headings,
        circle_headers=args.circle_headers,
        scan_effect=scan_effect,
        seed=args.seed,
        font_size_px=font_size,
        offline=args.offline,
        cache_dir=args.cache_dir,
        base_dir=base_dir,
        low_memory=bool(getattr(args, "low_memory", False)),
        profile=prof.name if prof is not None else None,
        section_dividers=section_dividers,
        exam_trap_rails=exam_trap_rails,
        layout=_build_layout(args, explicit_flags=flags),
    )


def render_text_to_pdf_with_qa(
    text: str,
    output_path: Path,
    config: RenderConfig,
    font_manager: Optional[FontManager] = None,
    preview_png: Optional[Path] = None,
    source_path: Optional[Path] = None,
    run_qa: bool = False,
) -> tuple[Path, Optional[QAReport]]:
    """Parse Markdown text, spool single-active-page renders to disk, stream into a PDF, and optionally run QA."""
    blocks = parse_markdown(text)
    renderer = HandwritingRenderer(config=config, font_manager=font_manager)
    if renderer.body_rf.used_fallback and renderer.body_rf.slot is not None:
        print(f"[fonts] {renderer.body_rf.fallback_reason}", file=sys.stderr)
    elif renderer.used_cursive_fallback:
        print("[fonts] Dancing Script unavailable; using Kalam fallback.", file=sys.stderr)
    with tempfile.TemporaryDirectory(prefix="handwrite_spool_") as spool_tmp:
        page_paths, page_sections = renderer.render_blocks_to_spool(blocks, Path(spool_tmp))
        if preview_png is not None and page_paths:
            png_dest = Path(preview_png).expanduser().resolve()
            png_dest.parent.mkdir(parents=True, exist_ok=True)
            from PIL import Image

            with Image.open(page_paths[0]) as first_page:
                first_page.convert("RGB").save(png_dest, format="PNG", optimize=True)
            print(f"Saved page 1 preview -> {png_dest}")
        saved_pdf = save_spooled_pages_as_pdf(
            page_paths,
            output_path=output_path,
            title=config.title or output_path.stem,
            page_sections=page_sections,
            delete_source_paths=True,
            low_memory=config.low_memory,
        )
    report: Optional[QAReport] = None
    if run_qa:
        report = audit_rendered_pdf(
            source_markdown=text,
            pdf_path=saved_pdf,
            source_path=source_path,
            renderer_placements=renderer.placement_summary(),
        )
    return saved_pdf, report


def render_text_to_pdf(
    text: str,
    output_path: Path,
    config: RenderConfig,
    font_manager: Optional[FontManager] = None,
    preview_png: Optional[Path] = None,
) -> Path:
    """Backward-compatible wrapper returning only the saved PDF path."""
    saved_pdf, _ = render_text_to_pdf_with_qa(
        text,
        output_path=output_path,
        config=config,
        font_manager=font_manager,
        preview_png=preview_png,
        run_qa=False,
    )
    return saved_pdf


def _emit_qa_report(report: QAReport, qa_target: Optional[str]) -> None:
    """Print concise QA summary and write JSON file when ``qa_target`` is a path."""
    stream = sys.stderr if not report.passed or report.warning_count > 0 else sys.stdout
    print(report.format_text(), file=stream)
    if qa_target and qa_target != "console":
        json_path = report.write_json(Path(qa_target))
        print(f"Saved QA report JSON -> {json_path}")


def batch_render_folder(
    input_dir: Path,
    out_dir: Path,
    args: argparse.Namespace,
    font_manager: Optional[FontManager] = None,
    explicit_flags: Optional[set[str]] = None,
) -> List[Path]:
    """Render all supported ``.md``/``.markdown``/``.txt`` files in ``input_dir`` into ``out_dir``."""
    src_dir = input_dir.expanduser().resolve()
    if not src_dir.is_dir():
        raise ValueError(f"Batch input directory not found: {src_dir}")
    dest_dir = out_dir.expanduser().resolve()
    dest_dir.mkdir(parents=True, exist_ok=True)

    sources = sorted(
        p for p in src_dir.iterdir()
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS and not p.name.startswith(".")
    )
    if not sources:
        return []

    fm = font_manager or FontManager(cache_dir=args.cache_dir, offline=args.offline, config_path=args.font_config)
    rendered_pdfs: List[Path] = []
    for src in sources:
        content = src.read_text(encoding="utf-8")
        title = args.title if args.title is not None else src.stem.replace("_", " ").replace("-", " ").title()
        cfg = _build_render_config(args, title_override=title, base_dir=src.parent, explicit_flags=explicit_flags)
        pdf_dest = dest_dir / f"{src.stem}.pdf"
        try:
            saved = render_text_to_pdf(content, pdf_dest, cfg, font_manager=fm)
        except Exception as exc:
            print(f"[batch][error] Failed to render '{src.name}': {exc}", file=sys.stderr)
            traceback.print_exc()
            raise
        print(f"[batch] Rendered '{src.name}' -> '{saved}'")
        rendered_pdfs.append(saved)
    return rendered_pdfs


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI entrypoint."""
    parser = build_parser()
    explicit_flags = _explicit_cli_flags(argv)
    args = parser.parse_args(argv)
    qa_target = getattr(args, "qa_report", None)
    qa_strict = bool(getattr(args, "qa_strict", False))
    run_qa = bool(qa_target) or qa_strict

    try:
        if args.validate_font is not None:
            font_path = args.validate_font.expanduser().resolve()
            out_png = args.validate_out or (Path.cwd() / f"{font_path.stem}_validation.png")
            report = validate_font_file(font_path, output_image=out_png)
            print(report.format_text())
            if report.passed and args.promote_slot:
                promoted = promote_font_to_slot(font_path, args.promote_slot, config_path=args.font_config)
                print(f"Promoted '{font_path.name}' -> slot '{args.promote_slot}' ({promoted})")
            elif args.promote_slot and not report.passed:
                print(f"Refusing to promote '{font_path.name}' into slot '{args.promote_slot}' because validation failed.", file=sys.stderr)
            return 0 if report.passed else 1

        if args.download_fonts:
            fm = FontManager(cache_dir=args.cache_dir, offline=args.offline, config_path=args.font_config)
            results = fm.download_all()
            print(f"Font cache directory: {fm.cache_dir}")
            for name, status in results.items():
                print(f"  - {name}: {status}")
            return 0

        if args.print_calibration:
            layout = _build_layout(args, explicit_flags=explicit_flags)
            out_path = args.output or default_output_path("print_calibration")
            page = render_print_calibration_page(layout)
            try:
                saved = save_images_as_pdf(
                    [page],
                    output_path=out_path,
                    title="handwrite_studio A4 Print Calibration",
                    subject="Pre-ruled notebook alignment grid (print at 100% Actual Size)",
                    page_texts=["HANDWRITE STUDIO A4 PRINT CALIBRATION 100.0 mm scale check"],
                )
                if args.preview_png is not None:
                    png_dest = args.preview_png.expanduser().resolve()
                    png_dest.parent.mkdir(parents=True, exist_ok=True)
                    page.save(png_dest, format="PNG", optimize=True)
            finally:
                page.close()
            print(f"Saved print calibration sheet -> {saved}")
            return 0

        if args.batch is not None:
            dest_dir = args.output_dir or args.output or (args.batch / "build")
            pdfs = batch_render_folder(args.batch, dest_dir, args, explicit_flags=explicit_flags)
            if not pdfs:
                print(f"Warning: No .md/.markdown/.txt files found in '{args.batch.expanduser().resolve()}'.", file=sys.stderr)
                return 0
            print(f"Batch complete: rendered {len(pdfs)} PDF(s) -> '{dest_dir.expanduser().resolve()}'")
            return 0

        if args.watch is not None:
            fm = FontManager(cache_dir=args.cache_dir, offline=args.offline, config_path=args.font_config)
            fm.resolve_element_slots(
                mode=args.font_mode,
                active_slot=args.font_slot,
                preset=args.font,
                custom_font=args.custom_font,
            )

            watch_dir = args.watch.expanduser().resolve()
            chosen_out = args.output_dir or args.output or watch_dir
            output_dir = chosen_out.expanduser().resolve()

            def handle_file(src_path: Path, pdf_target: Path) -> Path:
                try:
                    content = src_path.read_text(encoding="utf-8")
                    title = args.title if args.title is not None else src_path.stem.replace("_", " ").replace("-", " ").title()
                    cfg = _build_render_config(args, title_override=title, base_dir=src_path.parent, explicit_flags=explicit_flags)
                    saved_pdf, qa_rep = render_text_to_pdf_with_qa(
                        content, pdf_target, cfg, font_manager=fm, source_path=src_path, run_qa=run_qa
                    )
                    if qa_rep is not None:
                        _emit_qa_report(qa_rep, qa_target)
                    return saved_pdf
                except Exception as exc:
                    print(f"[watch][error] Failed to render '{src_path.name}': {exc}", file=sys.stderr)
                    traceback.print_exc()
                    raise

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
            cfg = _build_render_config(args, explicit_flags=explicit_flags)
            if run_qa:
                saved, qa_rep = render_text_to_pdf_with_qa(
                    content, out_path, cfg, preview_png=args.preview_png, run_qa=True
                )
                print(f"Rendered clipboard notes -> {saved}")
                if qa_rep is not None:
                    _emit_qa_report(qa_rep, qa_target)
                    if qa_strict and not qa_rep.passed:
                        return 3
            else:
                saved = render_text_to_pdf(content, out_path, cfg, preview_png=args.preview_png)
                print(f"Rendered clipboard notes -> {saved}")
            return 0

        if args.input is not None:
            input_path = args.input.expanduser().resolve()
            if not input_path.is_file():
                print(f"Error: Input file not found: {input_path}", file=sys.stderr)
                return 2
            content = input_path.read_text(encoding="utf-8")
            out_path = args.output or default_output_path(input_path.stem)
            cfg = _build_render_config(args, base_dir=input_path.parent, explicit_flags=explicit_flags)
            if run_qa:
                saved, qa_rep = render_text_to_pdf_with_qa(
                    content,
                    out_path,
                    cfg,
                    preview_png=args.preview_png,
                    source_path=input_path,
                    run_qa=True,
                )
                print(f"Rendered '{input_path}' -> {saved}")
                if qa_rep is not None:
                    _emit_qa_report(qa_rep, qa_target)
                    if qa_strict and not qa_rep.passed:
                        return 3
            else:
                saved = render_text_to_pdf(content, out_path, cfg, preview_png=args.preview_png)
                print(f"Rendered '{input_path}' -> {saved}")
            return 0

        parser.print_help()
        print("\nError: Provide one of --input, --batch, --clipboard, --watch, --print-calibration, --download-fonts, or --validate-font.", file=sys.stderr)
        return 2

    except FontUnavailableError as exc:
        print(f"Font error:\n{exc}", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"Unexpected error: {exc}", file=sys.stderr)
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
