"""Multi-page handwriting layout and layered compositor engine."""

from __future__ import annotations

import gc
import math
import re
import tempfile
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from PIL import Image, ImageChops, ImageDraw, ImageFont

from .diagram_renderer import render_diagram_block
from .effects import (
    HIGHLIGHTER_PRESETS,
    INK_PRESETS,
    RED_HEADING_RGB,
    RGBA,
    RGB,
    InkPreset,
    apply_scan_shader,
    resolve_highlighter_color,
    resolve_highlighter_name,
)
from .fonts import FontManager, ResolvedFont
from .paper import A4_HEIGHT_PX, PaperLayout, create_paper_page, mm_to_px, normalize_paper_preset
from .parser import (
    Block,
    BulletItemBlock,
    CalloutBlock,
    CodeBlock,
    HeadingBlock,
    HorizontalRuleBlock,
    ImageBlock,
    InlineSpan,
    NumberedItemBlock,
    ParagraphBlock,
    TableBlock,
)
from .physics import HandwritingPhysics
from .pdf_builder import PageTextSections, normalize_text_line

_DATE_PREFIX_RE = re.compile(r"^\s*date\s*:\s*", re.IGNORECASE)
_SUPPRESSED_FENCE_LABELS = frozenset(
    {"", "text", "txt", "plain", "jsp", "rjsp", "java", "html", "diagram", "mindmap", "flow", "flowchart", "ascii"}
)
_JSP_INLINE_TAG_RE = re.compile(r"<%[=!@]?(?:(?!%>).){0,44}%>")
MAX_PAGES_PER_DOC = 250


def _normalize_date_text(raw: Optional[str]) -> Optional[str]:
    """Strip accidental leading 'Date:' prefixes so headers never show 'Date: Date: ...'."""
    if raw is None:
        return None
    cleaned = _DATE_PREFIX_RE.sub("", raw.strip()).strip()
    return cleaned or None


def _doc_has_matching_header_date(blocks: Sequence[Block], date_text: Optional[str] = None) -> bool:
    """Return True if the document already opens with a ``Date: ...`` header line (matching CLI date or not)."""
    _ = date_text  # Kept for signature compatibility with existing callers.
    pattern = re.compile(r"(?:^|\s)(?:\*\*|__)?date\s*:\s*\S+", re.IGNORECASE)
    for block in list(blocks)[:5]:
        if isinstance(block, (HeadingBlock, ParagraphBlock)):
            text = "".join(s.text for s in block.spans).strip()
            if pattern.search(text):
                return True
    return False


def _underline_segments(
    x0: float,
    x1: float,
    code_pill_rects: Sequence[Tuple[float, float, float]],
    gap_pad: float = 5.0,
) -> List[Tuple[float, float]]:
    """Split an underline span [x0, x1] so strokes never cut across inline code pill boxes."""
    if x1 <= x0:
        return []
    if not code_pill_rects:
        return [(x0, x1)]
    cuts = sorted((px0 - gap_pad, px1 + gap_pad) for px0, px1, _ in code_pill_rects)
    segments: List[Tuple[float, float]] = []
    cur = x0
    for cx0, cx1 in cuts:
        if cx1 <= cur:
            continue
        if cx0 > cur + 2.0:
            segments.append((cur, min(x1, cx0)))
        cur = max(cur, cx1)
        if cur >= x1:
            break
    if cur < x1 - 2.0:
        segments.append((cur, x1))
    return segments


@dataclass(frozen=True)
class RenderConfig:
    """User-configurable options governing handwriting layout, fonts, and effects."""

    font_preset: str = "neat"
    font_slot: Optional[str] = None
    font_mode: str = "document"  # "document" | "element"
    font_config: Optional[Path] = None
    custom_font: Optional[Path] = None
    ink_preset: str = "dark_gel"
    highlighter: str = "yellow_pastel"
    paper_preset: str = "ruled"
    title: Optional[str] = None
    date_text: Optional[str] = None
    page_numbers: bool = False
    footer: bool = False
    footer_text: Optional[str] = None
    red_headings: bool = False
    circle_headers: bool = False
    scan_effect: bool = False
    seed: Optional[int] = None
    font_size_px: Optional[int] = None
    offline: bool = False
    cache_dir: Optional[Path] = None
    base_dir: Optional[Path] = None
    low_memory: bool = False
    profile: Optional[str] = None
    section_dividers: bool = False
    exam_trap_rails: bool = False
    layout: PaperLayout = PaperLayout()


@dataclass(frozen=True)
class WordFragment:
    """Atomic styled fragment within a word token (allows mid-word highlights/code/underlines)."""

    text: str
    span: InlineSpan


@dataclass
class PageCanvas:
    """In-progress layered A4 page (paper base, multiply highlight map, tint layer, ink overlay)."""

    base: Image.Image
    hl_multiply: Image.Image
    tint: Image.Image
    ink: Image.Image
    line_index: int = 0
    cursor_y: float = 0.0
    header_lines: List[str] = field(default_factory=list)
    text_lines: List[str] = field(default_factory=list)
    footer_lines: List[str] = field(default_factory=list)


def _close_page_canvas(page: Optional[PageCanvas]) -> None:
    """Explicitly close PIL buffers on a PageCanvas to release C-heap memory immediately."""
    if page is None:
        return
    for attr in ("base", "hl_multiply", "tint", "ink"):
        img = getattr(page, attr, None)
        if img is not None:
            try:
                img.close()
            except Exception:
                pass


def _composite_and_close_canvas(page: PageCanvas) -> Image.Image:
    """Flatten a PageCanvas into an RGB image while immediately closing layers and intermediates."""
    base_with_hl = ImageChops.multiply(page.base, page.hl_multiply).convert("RGBA")
    composited = Image.alpha_composite(base_with_hl, page.tint)
    base_with_hl.close()
    final_rgba = Image.alpha_composite(composited, page.ink)
    composited.close()
    _close_page_canvas(page)
    rgb = final_rgba.convert("RGB")
    final_rgba.close()
    return rgb


class HandwritingRenderer:
    """Renders parsed Markdown blocks into realistic 300 DPI A4 PIL Images."""

    def __init__(self, config: RenderConfig, font_manager: Optional[FontManager] = None) -> None:
        self.config = config
        if config.ink_preset not in INK_PRESETS:
            valid = ", ".join(sorted(INK_PRESETS))
            raise ValueError(f"Unknown ink preset '{config.ink_preset}'. Choose from: {valid}.")

        self.ink: InkPreset = INK_PRESETS[config.ink_preset]
        self.default_hl_name = resolve_highlighter_name(config.highlighter)
        self.highlighter_color: Optional[RGBA] = HIGHLIGHTER_PRESETS.get(self.default_hl_name)

        normalized_paper = normalize_paper_preset(config.paper_preset)
        self.layout = PaperLayout(
            preset=normalized_paper,
            top_header_mm=config.layout.top_header_mm,
            first_line_mm=config.layout.first_line_mm,
            line_height_mm=config.layout.line_height_mm,
            margin_line_mm=config.layout.margin_line_mm,
            left_margin_mm=config.layout.left_margin_mm,
            right_margin_mm=config.layout.right_margin_mm,
            bottom_margin_mm=config.layout.bottom_margin_mm,
        )
        self.physics = HandwritingPhysics(seed=config.seed)
        self.font_manager = font_manager or FontManager(
            cache_dir=config.cache_dir,
            offline=config.offline,
            config_path=config.font_config,
        )

        # Resolve per-element or per-document fonts from the 4-slot config.
        self.role_fonts: Dict[str, ResolvedFont] = self.font_manager.resolve_element_slots(
            mode=config.font_mode,
            active_slot=config.font_slot,
            preset=config.font_preset,
            custom_font=config.custom_font,
        )
        self.body_rf = self.role_fonts["body"]
        self.heading_rf = self.role_fonts["heading"]
        self.quote_rf = self.role_fonts["blockquote"]
        self.code_rf = self.role_fonts["code"]
        self.used_cursive_fallback = bool(
            self.heading_rf.slot == "cursive" and self.heading_rf.used_fallback
        )

        # Preserve backward-compatible attributes for callers inspecting font paths.
        self.hand_path = self.body_rf.path
        self.hand_spec = self.body_rf.spec
        self.mono_path = self.code_rf.path
        self.mono_spec = self.code_rf.spec

        base_px = config.font_size_px if config.font_size_px else int(round(self.layout.line_height_px * 0.60))
        self.base_font_size = max(24, base_px)

        self.body_font = self._load_role_font(self.body_rf, 1.0)
        self.quote_font = self._load_role_font(self.quote_rf, 1.02 if self.quote_rf.slot == "cursive" else 1.0)
        self.h1_font = self._load_role_font(self.heading_rf, 1.44)
        self.h2_font = self._load_role_font(self.heading_rf, 1.24)
        self.h3_font = self._load_role_font(self.heading_rf, 1.10)
        self.header_font = self._load_role_font(self.heading_rf, 1.08)
        self.meta_font = self._load_role_font(self.body_rf, 0.76)
        self.small_font = self._load_role_font(self.body_rf, 0.84)

        code_scale = self.code_rf.spec.size_scale
        self.mono_font = self.font_manager.load(
            self.code_rf.path,
            int(round(self.base_font_size * code_scale)),
            variable_weight=self.code_rf.spec.variable_weight,
        )
        self.mono_label_font = self.font_manager.load(
            self.code_rf.path,
            int(round(self.base_font_size * code_scale * 0.72)),
            variable_weight=self.code_rf.spec.variable_weight,
        )

        self.space_w = self._measure_text("n n", self.body_font) - self._measure_text("nn", self.body_font)
        if self.space_w <= 2:
            self.space_w = self.base_font_size * 0.28

        self._active_page: Optional[PageCanvas] = None
        self._page_count: int = 0
        self._max_concurrent_active_pages: int = 0
        self._active_spool_dir: Optional[Path] = None
        self._spooled_raw_paths: List[Path] = []
        self._spooled_final_paths: List[Path] = []
        self._completed_page_sections: List[PageTextSections] = []
        self._spool_single_pass: bool = False
        self._active_block_type: str = "init"
        self._next_block_reserve_px: float = 0.0
        self._code_block_placements: List[Dict[str, object]] = []
        self._callout_placements: List[Dict[str, object]] = []
        self._table_placements: List[Dict[str, object]] = []
        self._image_placements: List[Dict[str, object]] = []
        self._exam_trap_rails_drawn: int = 0

        # Bounded per-renderer font memoization to avoid per-glyph font_manager.load() calls.
        self._max_dynamic_font_cache = 32
        self._inline_code_font_cache: "OrderedDict[int, ImageFont.FreeTypeFont]" = OrderedDict()
        self._circled_digit_font_cache: "OrderedDict[int, ImageFont.FreeTypeFont]" = OrderedDict()
        self._fragment_font_load_count = 0
        self._circled_font_load_count = 0

        self._base_paper_template = create_paper_page(self.layout).convert("RGB")

    @property
    def pages(self) -> List[PageCanvas]:
        """Return at most the single active ``PageCanvas`` (never retains prior pages)."""
        return [self._active_page] if self._active_page is not None else []

    @property
    def page_count(self) -> int:
        """Total number of pages created during the current or most recent render."""
        return self._page_count

    def placement_summary(self) -> Dict[str, object]:
        """Return block placement telemetry for post-render QA auditing."""
        return {
            "code_blocks": list(self._code_block_placements),
            "tables": list(self._table_placements),
            "callouts": list(self._callout_placements),
            "images": list(self._image_placements),
        }

    def _get_inline_code_font(self, base_font_size: int) -> ImageFont.FreeTypeFont:
        cached = self._inline_code_font_cache.get(base_font_size)
        if cached is not None:
            self._inline_code_font_cache.move_to_end(base_font_size)
            return cached
        scale = base_font_size / max(1, self.body_font.size)
        code_size = int(round(self.base_font_size * self.code_rf.spec.size_scale * scale))
        font = self.font_manager.load(
            self.code_rf.path,
            code_size,
            variable_weight=self.code_rf.spec.variable_weight,
        )
        self._fragment_font_load_count += 1
        self._inline_code_font_cache[base_font_size] = font
        while len(self._inline_code_font_cache) > self._max_dynamic_font_cache:
            self._inline_code_font_cache.popitem(last=False)
        return font

    def _get_circled_digit_font(self, font_size: int) -> ImageFont.FreeTypeFont:
        digit_size = max(18, int(round(font_size * 0.70)))
        cached = self._circled_digit_font_cache.get(digit_size)
        if cached is not None:
            self._circled_digit_font_cache.move_to_end(digit_size)
            return cached
        font = self.font_manager.load(
            self.body_rf.path,
            digit_size,
            variable_weight=self.body_rf.spec.variable_weight,
        )
        self._circled_font_load_count += 1
        self._circled_digit_font_cache[digit_size] = font
        while len(self._circled_digit_font_cache) > self._max_dynamic_font_cache:
            self._circled_digit_font_cache.popitem(last=False)
        return font

    def _load_role_font(self, rf: ResolvedFont, scale: float) -> ImageFont.FreeTypeFont:
        return self.font_manager.load(
            rf.path,
            int(round(self.base_font_size * scale * rf.spec.size_scale)),
            variable_weight=rf.spec.variable_weight,
        )

    def _measure_text(self, text: str, font: ImageFont.FreeTypeFont) -> float:
        if not text:
            return 0.0
        try:
            return float(font.getlength(text))
        except Exception:
            bbox = font.getbbox(text)
            return float(bbox[2] - bbox[0]) if bbox else 0.0

    def _ink_rgba(self, alpha: Optional[int] = None, rgb_override: Optional[RGB] = None) -> RGBA:
        rgb = rgb_override if rgb_override is not None else self.ink.rgb
        a = self.ink.base_alpha if alpha is None else alpha
        return (rgb[0], rgb[1], rgb[2], max(0, min(255, a)))

    def _span_hl_color(self, span: InlineSpan) -> Optional[RGBA]:
        if not span.highlight:
            return None
        if span.highlight_color:
            return resolve_highlighter_color(span.highlight_color)
        return self.highlighter_color

    def _flush_active_page(self) -> None:
        """Composite, write to disk spool, close all PIL buffers, and clear the active canvas."""
        page = self._active_page
        if page is None:
            return
        if self._active_spool_dir is None:
            _close_page_canvas(page)
            self._active_page = None
            return

        page_idx = self._page_count
        self._completed_page_sections.append(
            PageTextSections(
                header=list(page.header_lines),
                body=list(page.text_lines),
                footer=list(page.footer_lines),
            )
        )
        self._active_page = None
        rgb = _composite_and_close_canvas(page)
        del page

        if self._spool_single_pass:
            if self.config.scan_effect:
                page_seed = (self.config.seed + page_idx * 997) if self.config.seed is not None else None
                scanned = apply_scan_shader(rgb, seed=page_seed)
                rgb.close()
                rgb = scanned
            dest = self._active_spool_dir / f"page_{page_idx:04d}.png"
            rgb.save(dest, format="PNG", compress_level=1)
            rgb.close()
            self._spooled_final_paths.append(dest)
        else:
            raw_dest = self._active_spool_dir / f"raw_{page_idx:04d}.png"
            rgb.save(raw_dest, format="PNG", compress_level=1)
            rgb.close()
            self._spooled_raw_paths.append(raw_dest)

        if self.config.low_memory:
            gc.collect()

    def _new_page(self) -> PageCanvas:
        if self._page_count >= MAX_PAGES_PER_DOC:
            cur_y = self._active_page.cursor_y if self._active_page is not None else 0.0
            raise RuntimeError(
                f"Runaway page generation aborted after {self._page_count} pages "
                f"(limit={MAX_PAGES_PER_DOC}, block={self._active_block_type}, "
                f"cursor_y={cur_y:.1f}, max_width={self.layout.content_width_px:.1f})."
            )
        if self._active_page is not None:
            self._flush_active_page()
        self.physics.reset_page()
        w, h = self.layout.width_px, self.layout.height_px
        safe_first_y = max(self.layout.first_line_px, self.layout.header_line_px + self.body_font.size * 1.45)
        page = PageCanvas(
            base=self._base_paper_template.copy(),
            hl_multiply=Image.new("RGB", (w, h), (255, 255, 255)),
            tint=Image.new("RGBA", (w, h), (0, 0, 0, 0)),
            ink=Image.new("RGBA", (w, h), (0, 0, 0, 0)),
            line_index=0,
            cursor_y=safe_first_y,
        )
        self._draw_page_header(page)
        self._active_page = page
        self._page_count += 1
        self._max_concurrent_active_pages = max(self._max_concurrent_active_pages, 1)
        return page

    def _current_page(self) -> PageCanvas:
        if self._active_page is None:
            return self._new_page()
        return self._active_page

    def _ensure_space(self, needed_height: float) -> PageCanvas:
        page = self._current_page()
        if page.cursor_y + needed_height > self.layout.bottom_px + 4.0 and page.line_index > 0:
            return self._new_page()
        return page

    def _advance_lines(self, page: PageCanvas, count: float) -> None:
        page.cursor_y += self.layout.line_height_px * count
        page.line_index += max(1, int(round(count)))

    def _draw_page_header(self, page: PageCanvas) -> None:
        header_baseline = self.layout.header_line_px - 20.0
        reserve_right = 230.0 if self.config.page_numbers else 0.0
        date_reserve = 340.0 if self.config.date_text else 0.0
        max_title_w = max(200.0, self.layout.content_width_px - reserve_right - date_reserve - 24.0)

        if self.config.title and self._page_count == 0:
            title_font = self.header_font
            title_text = self.config.title
            if self._measure_text(title_text, title_font) > max_title_w:
                title_font = self.body_font
            self._draw_styled_run(
                page,
                spans=[InlineSpan(text=title_text, bold=True)],
                start_x=self.layout.left_px,
                baseline_y=header_baseline,
                font=title_font,
                rgb_override=RED_HEADING_RGB if self.config.red_headings else None,
                x_progress_width=max(400.0, self.layout.content_width_px),
                text_target=page.header_lines,
            )
        elif self.config.title:
            title_font = self.meta_font
            title_text = self.config.title
            if self._measure_text(title_text, title_font) > max_title_w:
                while title_text and self._measure_text(title_text + "...", title_font) > max_title_w:
                    title_text = title_text[:-1].rstrip()
                title_text = f"{title_text}..." if title_text else self.config.title
            self._draw_styled_run(
                page,
                spans=[InlineSpan(text=title_text, italic=True)],
                start_x=self.layout.left_px,
                baseline_y=header_baseline,
                font=title_font,
                alpha_scale=0.68,
                text_target=page.header_lines,
            )

        clean_date = _normalize_date_text(self.config.date_text)
        # Keep document's own Date: intact and avoid injecting a conflicting CLI Date: in headers.
        show_date = bool(clean_date) and not getattr(self, "_suppress_page1_date", False)
        if show_date and clean_date:
            date_label = f"Date: {clean_date}"
            date_w = self._measure_text(date_label, self.meta_font)
            date_x = self.layout.right_px - reserve_right - date_w - 16.0
            self._draw_styled_run(
                page,
                spans=[InlineSpan(text=date_label)],
                start_x=max(self.layout.left_px, date_x),
                baseline_y=header_baseline,
                font=self.meta_font,
                alpha_scale=0.85,
                text_target=page.header_lines,
            )

    def _stamp_page_number(self, page: PageCanvas, page_num: int, total_pages: int) -> None:
        header_baseline = self.layout.header_line_px - 20.0
        box_w = 186.0
        box_h = 68.0
        box_x1 = self.layout.right_px
        box_x0 = box_x1 - box_w
        box_y1 = self.layout.header_line_px - 6.0
        box_y0 = box_y1 - box_h

        ink_draw = ImageDraw.Draw(page.ink, "RGBA")
        fill_tint: RGBA = (255, 255, 255, 110)
        border_col = self._ink_rgba(alpha=min(230, self.ink.base_alpha - 10))
        self.physics.draw_hand_box(ink_draw, box_x0, box_y0, box_x1, box_y1, color=border_col, width=3, fill=fill_tint, amplitude=0.9)

        label = f"Pg {page_num}/{total_pages}"
        text_w = self._measure_text(label, self.meta_font)
        tx = box_x0 + (box_w - text_w) / 2.0
        ty = box_y0 + box_h * 0.72
        self._draw_styled_run(
            page,
            spans=[InlineSpan(text=label)],
            start_x=tx,
            baseline_y=ty if ty < header_baseline + 24 else header_baseline,
            font=self.meta_font,
            alpha_scale=0.92,
            text_target=page.header_lines,
        )

    def _stamp_page_footer(self, page: PageCanvas, page_num: int, total_pages: int, y_offset: float = 0.0) -> None:
        footer_baseline = A4_HEIGHT_PX - mm_to_px(7.8) - y_offset
        rule_y = footer_baseline - self.meta_font.size * 0.95
        ink_draw = ImageDraw.Draw(page.ink, "RGBA")
        rule_col = self._ink_rgba(alpha=max(65, int(self.ink.base_alpha * 0.28)))
        self.physics.draw_hand_line(ink_draw, self.layout.left_px, rule_y, self.layout.right_px, rule_y, rule_col, width=2, amplitude=0.6)

        left_label = self.config.footer_text or self.config.title or ""
        left_end = self.layout.left_px
        if left_label:
            self._draw_styled_run(
                page,
                spans=[InlineSpan(text=left_label)],
                start_x=self.layout.left_px,
                baseline_y=footer_baseline,
                font=self.meta_font,
                alpha_scale=0.72,
                disable_jitter=True,
                text_target=page.footer_lines,
            )
            left_end = self.layout.left_px + self._measure_text(left_label, self.meta_font)

        page_label = f"Page {page_num} of {total_pages}"
        pw = self._measure_text(page_label, self.meta_font)
        right_start = self.layout.right_px - pw

        clean_date = _normalize_date_text(self.config.date_text)
        if clean_date:
            # Label footer export date explicitly so it never conflicts with the document's note Date:.
            footer_date_label = f"Rendered: {clean_date}"
            dw = self._measure_text(footer_date_label, self.meta_font)
            cx = (self.layout.left_px + self.layout.right_px - dw) / 2.0
            if (not left_label or cx > left_end + 40.0) and cx + dw < right_start - 40.0:
                self._draw_styled_run(
                    page,
                    spans=[InlineSpan(text=footer_date_label)],
                    start_x=cx,
                    baseline_y=footer_baseline,
                    font=self.meta_font,
                    alpha_scale=0.68,
                    disable_jitter=True,
                    text_target=page.footer_lines,
                )

        self._draw_styled_run(
            page,
            spans=[InlineSpan(text=page_label)],
            start_x=right_start,
            baseline_y=footer_baseline,
            font=self.meta_font,
            alpha_scale=0.80,
            disable_jitter=True,
            text_target=page.footer_lines,
        )

    def _tokenize_words(self, spans: Sequence[InlineSpan]) -> List[List[WordFragment]]:
        tokens: List[List[WordFragment]] = []
        current_word: List[WordFragment] = []

        def flush_word() -> None:
            if current_word:
                tokens.append(list(current_word))
                current_word.clear()

        for span in spans:
            if not span.text:
                continue
            buf: List[str] = []
            text = span.text
            i = 0
            n = len(text)
            while i < n:
                # Keep short JSP tags (<%= ... %>, <%! ... %>, <%@ ... %>, <% ... %>) atomic
                # so line wrapping never splits opening/closing delimiters across lines.
                if text.startswith("<%", i):
                    m_jsp = _JSP_INLINE_TAG_RE.match(text, i)
                    if m_jsp:
                        if buf:
                            current_word.append(WordFragment("".join(buf), span))
                            buf.clear()
                        current_word.append(WordFragment(m_jsp.group(0), span))
                        i = m_jsp.end()
                        continue
                ch = text[i]
                if ch.isspace():
                    if buf:
                        current_word.append(WordFragment("".join(buf), span))
                        buf.clear()
                    flush_word()
                    tokens.append([WordFragment(" ", span)])
                else:
                    buf.append(ch)
                i += 1
            if buf:
                current_word.append(WordFragment("".join(buf), span))
        flush_word()
        return tokens

    def _fragment_font(self, frag_span: InlineSpan, base_font: ImageFont.FreeTypeFont) -> ImageFont.FreeTypeFont:
        if frag_span.code:
            return self._get_inline_code_font(base_font.size)
        return base_font

    def _measure_token(self, token: Sequence[WordFragment], base_font: ImageFont.FreeTypeFont) -> float:
        return sum(self._measure_text(frag.text, self._fragment_font(frag.span, base_font)) for frag in token)

    def _wrap_spans(
        self,
        spans: Sequence[InlineSpan],
        max_width: float,
        base_font: ImageFont.FreeTypeFont,
    ) -> List[List[InlineSpan]]:
        tokens = self._tokenize_words(spans)
        if not tokens:
            return [[]]

        lines: List[List[InlineSpan]] = []
        current_line: List[WordFragment] = []
        current_w = 0.0

        def finalize_line() -> None:
            while current_line and current_line[-1].text.isspace():
                current_line.pop()
            merged: List[InlineSpan] = []
            for frag in current_line:
                if merged and (
                    merged[-1].bold == frag.span.bold
                    and merged[-1].italic == frag.span.italic
                    and merged[-1].highlight == frag.span.highlight
                    and merged[-1].highlight_color == frag.span.highlight_color
                    and merged[-1].underline == frag.span.underline
                    and merged[-1].circled == frag.span.circled
                    and merged[-1].code == frag.span.code
                ):
                    p = merged[-1]
                    merged[-1] = InlineSpan(
                        text=p.text + frag.text,
                        bold=p.bold,
                        italic=p.italic,
                        highlight=p.highlight,
                        highlight_color=p.highlight_color,
                        underline=p.underline,
                        circled=p.circled,
                        code=p.code,
                    )
                else:
                    merged.append(
                        InlineSpan(
                            text=frag.text,
                            bold=frag.span.bold,
                            italic=frag.span.italic,
                            highlight=frag.span.highlight,
                            highlight_color=frag.span.highlight_color,
                            underline=frag.span.underline,
                            circled=frag.span.circled,
                            code=frag.span.code,
                        )
                    )
            lines.append(merged)
            current_line.clear()

        for token in tokens:
            is_space = len(token) == 1 and token[0].text.isspace()
            if is_space and not current_line:
                continue

            tok_w = self._measure_token(token, base_font)
            if current_line and not is_space and current_w + tok_w > max_width:
                finalize_line()
                current_w = 0.0

            if not current_line and not is_space and tok_w > max_width:
                for frag in token:
                    f = self._fragment_font(frag.span, base_font)
                    for ch in frag.text:
                        ch_w = self._measure_text(ch, f)
                        if current_w + ch_w > max_width and current_line:
                            finalize_line()
                            current_w = 0.0
                        current_line.append(WordFragment(ch, frag.span))
                        current_w += ch_w
                continue

            current_line.extend(token)
            current_w += tok_w

        if current_line:
            finalize_line()
        return lines if lines else [[]]

    def _draw_styled_run(
        self,
        page: PageCanvas,
        spans: Sequence[InlineSpan],
        start_x: float,
        baseline_y: float,
        font: ImageFont.FreeTypeFont,
        rgb_override: Optional[RGB] = None,
        x_progress_width: Optional[float] = None,
        alpha_scale: float = 1.0,
        disable_jitter: bool = False,
        code_mode: bool = False,
        record_text: bool = True,
        text_target: Optional[List[str]] = None,
        text_prefix: str = "",
        code_pill_rects: Optional[List[Tuple[float, float, float]]] = None,
    ) -> float:
        x = start_x
        if record_text:
            plain_line = f"{text_prefix}{''.join(s.text for s in spans)}"
            normalized_line = normalize_text_line(plain_line, strip_leading=not code_mode)
            if normalized_line.strip():
                target = page.text_lines if text_target is None else text_target
                target.append(normalized_line)
        line_phase = self.physics.new_line_phase()
        line_slant = 0.0 if (disable_jitter or code_mode) else self.physics.new_line_slant_deg()
        progress_w = x_progress_width or self.layout.content_width_px
        char_idx = 0

        hl_start_x: Optional[float] = None
        hl_active_color: Optional[RGBA] = None
        hl_top_y = baseline_y - font.size * 0.78
        hl_bot_y = baseline_y + font.size * 0.25

        code_start_x: Optional[float] = None
        ul_start_x: Optional[float] = None
        circle_start_x: Optional[float] = None
        pill_pad_x = max(10.0, font.size * 0.16)
        pill_outer_gap = max(6.0, font.size * 0.10)

        tint_draw = ImageDraw.Draw(page.tint, "RGBA")
        ink_draw = ImageDraw.Draw(page.ink, "RGBA")

        def flush_highlight(end_x: float) -> None:
            nonlocal hl_start_x, hl_active_color
            if hl_start_x is not None and hl_active_color is not None and end_x > hl_start_x + 2.0:
                self.physics.draw_highlighter_stroke(
                    page.hl_multiply,
                    hl_start_x,
                    hl_top_y,
                    end_x,
                    hl_bot_y,
                    hl_active_color,
                )
            hl_start_x = None
            hl_active_color = None

        def flush_code_bg(end_x: float) -> float:
            nonlocal code_start_x
            if code_start_x is not None and end_x > code_start_x + 2.0:
                px0 = code_start_x - pill_pad_x
                px1 = end_x + pill_pad_x
                py0 = baseline_y - font.size * 0.78
                py1 = baseline_y + font.size * 0.29
                fill_col: RGBA = (224, 229, 238, 134)
                tint_draw.rounded_rectangle([px0, py0, px1, py1], radius=6, fill=fill_col)
                if code_pill_rects is not None:
                    code_pill_rects.append((px0, px1, py1))
                end_x += pill_outer_gap
            code_start_x = None
            return end_x

        def flush_underline(end_x: float) -> None:
            nonlocal ul_start_x
            if ul_start_x is not None and end_x > ul_start_x + 2.0:
                ul_rgb = rgb_override if rgb_override is not None else self.ink.rgb
                ul_col = (ul_rgb[0], ul_rgb[1], ul_rgb[2], min(236, self.ink.base_alpha))
                # Drop wobbly underline below descenders cleanly.
                ul_y = baseline_y + max(8.0, font.size * 0.24)
                self.physics.draw_wobbly_underline(ink_draw, ul_start_x, end_x, ul_y, ul_col, width=3, amplitude=1.6)
            ul_start_x = None

        def flush_circle(end_x: float) -> float:
            nonlocal circle_start_x
            if circle_start_x is not None and end_x > circle_start_x + 2.0:
                c_rgb = rgb_override if rgb_override is not None else RED_HEADING_RGB
                c_col = (c_rgb[0], c_rgb[1], c_rgb[2], min(226, self.ink.base_alpha))
                cx = (circle_start_x + end_x) / 2.0
                cy = baseline_y - font.size * 0.28
                rx = (end_x - circle_start_x) / 2.0 + 11.0
                ry = font.size * 0.66
                self.physics.draw_hand_circle(ink_draw, cx, cy, rx, ry, c_col, width=3)
                end_x += 10.0
            circle_start_x = None
            return end_x

        circled_inline_map = {"①": "1", "②": "2", "③": "3", "④": "4", "⑤": "5", "⑥": "6", "⑦": "7", "⑧": "8"}

        for span in spans:
            if not span.text:
                continue
            cur_font = self._fragment_font(span, font)
            span_hl = self._span_hl_color(span)

            if span_hl is not None:
                if hl_start_x is None:
                    hl_start_x = x
                    hl_active_color = span_hl
                elif hl_active_color != span_hl:
                    flush_highlight(x)
                    hl_start_x = x
                    hl_active_color = span_hl
            elif hl_start_x is not None:
                flush_highlight(x)

            if span.code and not code_mode:
                if code_start_x is None:
                    if x > start_x + 1.0:
                        x += pill_outer_gap
                    code_start_x = x
            elif code_start_x is not None:
                x = flush_code_bg(x)

            if span.underline:
                if ul_start_x is None:
                    ul_start_x = x
            elif ul_start_x is not None:
                flush_underline(x)

            if span.circled:
                if circle_start_x is None:
                    x += 10.0
                    circle_start_x = x
            elif circle_start_x is not None:
                x = flush_circle(x)

            span_is_code = code_mode or span.code
            for ch in span.text:
                if ch in circled_inline_map:
                    # Draw crisp hand-looped circled digits inline to avoid missing-glyph tofu boxes.
                    digit = circled_inline_map[ch]
                    r_circ = font.size * 0.42
                    cx_c = x + r_circ + 4.0
                    cy_c = baseline_y - font.size * 0.30
                    c_col = self._ink_rgba(alpha=min(238, self.ink.base_alpha), rgb_override=rgb_override)
                    self.physics.draw_hand_circle(ink_draw, cx_c, cy_c, r_circ, r_circ, c_col, width=2)
                    d_font = self._get_circled_digit_font(font.size)
                    dw = self._measure_text(digit, d_font)
                    g_img, ax, ay = self.physics.render_glyph(digit, d_font, self.ink, 0.0, int(min(255, round(self.ink.base_alpha * alpha_scale))), rgb_override=rgb_override, bold=True)
                    page.ink.alpha_composite(g_img, dest=(int(round(cx_c - dw / 2.0 - ax)), int(round(baseline_y - font.size * 0.06 - ay))))
                    g_img.close()
                    x += r_circ * 2.0 + 9.0
                    char_idx += 1
                    continue
                adv = self._measure_text(ch, cur_font)
                if ch == " ":
                    gap = adv if (disable_jitter or span_is_code) else self.physics.word_gap(adv)
                    x += gap
                    char_idx += 1
                    continue
                if ch == "\t":
                    x += adv * 4.0
                    char_idx += 1
                    continue

                x_prog = (x - self.layout.left_px) / max(1.0, progress_w)
                if disable_jitter:
                    dx = dy = angle = 0.0
                    alpha = int(min(255, round(self.ink.base_alpha * alpha_scale)))
                else:
                    tf = self.physics.glyph_transform(
                        self.ink,
                        char_idx,
                        x_prog,
                        line_phase,
                        emphasize=span.bold,
                        line_slant_deg=line_slant,
                        code_mode=span_is_code,
                    )
                    dx, dy, angle = tf.dx, tf.dy, tf.angle_deg
                    alpha = int(min(255, round(tf.alpha * alpha_scale)))

                glyph_rgb = rgb_override
                if span.code and glyph_rgb is None and not code_mode:
                    glyph_rgb = (36, 46, 66)

                glyph_img, ax, ay = self.physics.render_glyph(
                    ch,
                    cur_font,
                    self.ink,
                    angle_deg=angle,
                    alpha=alpha,
                    rgb_override=glyph_rgb,
                    bold=span.bold,
                    italic=span.italic and not span_is_code,
                )
                dest_x = int(round(x + dx - ax))
                dest_y = int(round(baseline_y + dy - ay))
                page.ink.alpha_composite(glyph_img, dest=(dest_x, dest_y))
                glyph_img.close()
                x += adv + (0.0 if disable_jitter or span_is_code else dx * 0.4)
                char_idx += 1

        flush_highlight(x)
        x = flush_code_bg(x)
        flush_underline(x)
        x = flush_circle(x)
        return x

    def _render_heading(self, block: HeadingBlock) -> None:
        lh = self.layout.line_height_px
        if block.level == 1:
            font = self.h1_font
            extra_top = 0.30
            extra_bottom = 0.62
            underline_kind = "double"
            rgb_override = RED_HEADING_RGB if self.config.red_headings else None
        elif block.level == 2:
            font = self.h2_font
            extra_top = 0.24
            extra_bottom = 0.42
            underline_kind = "wavy"
            rgb_override = RED_HEADING_RGB if self.config.red_headings else None
        else:
            font = self.h3_font
            extra_top = 0.14
            extra_bottom = 0.28
            underline_kind = "single"
            rgb_override = None

        wrapped = self._wrap_spans(block.spans, self.layout.content_width_px, font)
        needed = (len(wrapped) + extra_top + extra_bottom) * lh + self._next_block_reserve_px
        safe_first_y = max(self.layout.first_line_px, self.layout.header_line_px + self.body_font.size * 1.45)
        full_page_capacity = self.layout.bottom_px - (safe_first_y - lh * 0.40)
        if needed > full_page_capacity:
            needed = (len(wrapped) + extra_top + extra_bottom) * lh
        page = self._ensure_space(needed)
        if page.line_index > 0:
            self._advance_lines(page, extra_top)

        ink_draw = ImageDraw.Draw(page.ink, "RGBA")
        if self.config.section_dividers and block.level == 2 and page.line_index > 0:
            div_y = page.cursor_y - font.size * 0.96 - 10.0
            if div_y > self.layout.header_line_px + 14.0:
                div_col = self._ink_rgba(alpha=max(55, int(self.ink.base_alpha * 0.28)))
                self.physics.draw_hand_line(
                    ink_draw,
                    self.layout.left_px,
                    div_y,
                    self.layout.right_px,
                    div_y,
                    div_col,
                    width=2,
                    amplitude=0.55,
                )
        ul_rgb = rgb_override if rgb_override is not None else self.ink.rgb
        ul_color = (ul_rgb[0], ul_rgb[1], ul_rgb[2], min(240, self.ink.base_alpha))

        for spans_line in wrapped:
            baseline_y = page.cursor_y
            start_x = self.layout.left_px + self.physics.line_left_offset(page.line_index) * 0.45
            styled_spans = [
                InlineSpan(
                    s.text,
                    bold=True,
                    italic=s.italic,
                    highlight=s.highlight,
                    highlight_color=s.highlight_color,
                    underline=False,  # Heading supplies its own double/wavy underline below descenders.
                    circled=s.circled or (self.config.circle_headers and block.level == 1),
                    code=s.code,
                )
                for s in spans_line
            ]
            pill_rects: List[Tuple[float, float, float]] = []
            end_x = self._draw_styled_run(
                page,
                styled_spans,
                start_x=start_x,
                baseline_y=baseline_y,
                font=font,
                rgb_override=rgb_override,
                code_pill_rects=pill_rects,
            )
            # Clear descenders and inline code pill backgrounds cleanly before drawing heading underlines.
            ul_y = baseline_y + max(13.0, font.size * 0.22)
            if pill_rects:
                max_pill_bot = max(py1 for _, _, py1 in pill_rects)
                ul_y = max(ul_y, max_pill_bot + 9.0)
            segments = _underline_segments(start_x - 2.0, end_x + 8.0, pill_rects, gap_pad=5.0)
            for seg_x0, seg_x1 in segments:
                if underline_kind == "double":
                    self.physics.draw_double_underline(ink_draw, seg_x0, seg_x1, ul_y, ul_color, width=4, gap=8.0)
                elif underline_kind == "wavy":
                    self.physics.draw_wavy_underline(ink_draw, seg_x0, seg_x1, ul_y + 2.0, ul_color, width=3, wave_amp=3.4, wavelength=24.0)
                else:
                    self.physics.draw_hand_line(ink_draw, seg_x0, ul_y, seg_x1, ul_y, ul_color, width=2, amplitude=1.1)
            self._heading_underlines.append(
                {
                    "text": "".join(s.text for s in styled_spans),
                    "baseline_y": baseline_y,
                    "ul_y": ul_y,
                    "pill_rects": pill_rects,
                    "segments": segments,
                }
            )
            self._advance_lines(page, (1.30 if pill_rects else 1.22) if block.level == 1 else (1.14 if pill_rects else 1.05))

        self._advance_lines(page, extra_bottom)

    def _render_paragraph(self, block: ParagraphBlock) -> None:
        lh = self.layout.line_height_px
        wrapped = self._wrap_spans(block.spans, self.layout.content_width_px, self.body_font)
        plain = "".join(s.text for s in block.spans)
        is_jsp_directive = any(tok in plain for tok in ("<%", "%>", "<jsp:"))
        if wrapped and (len(wrapped) <= 2 or (is_jsp_directive and len(wrapped) <= 8)):
            safe_first_y = max(self.layout.first_line_px, self.layout.header_line_px + self.body_font.size * 1.45)
            full_page_capacity = self.layout.bottom_px - (safe_first_y - lh * 0.40)
            needed_h = len(wrapped) * lh
            if needed_h <= full_page_capacity:
                self._ensure_space(needed_h)
        for line_spans in wrapped:
            page = self._ensure_space(lh * 0.45)
            start_x = self.layout.left_px + self.physics.line_left_offset(page.line_index)
            self._draw_styled_run(page, line_spans, start_x=start_x, baseline_y=page.cursor_y, font=self.body_font)
            self._advance_lines(page, 1.0)
        if wrapped:
            self._advance_lines(self._current_page(), 0.25)

    def _render_bullet_item(self, block: BulletItemBlock) -> None:
        indent_px = 42.0 + block.indent * 52.0
        text_x_base = self.layout.left_px + indent_px
        max_w = max(200.0, self.layout.right_px - text_x_base)
        wrapped = self._wrap_spans(block.spans, max_w, self.body_font)

        for idx, line_spans in enumerate(wrapped):
            page = self._ensure_space(self.layout.line_height_px * 0.45)
            wave = self.physics.line_left_offset(page.line_index)
            line_x = text_x_base + wave
            if idx == 0:
                ink_draw = ImageDraw.Draw(page.ink, "RGBA")
                mx = line_x - 24.0
                my = page.cursor_y - self.body_font.size * 0.30
                marker_col = self._ink_rgba(alpha=min(245, self.ink.base_alpha + 8))
                if block.marker == "dash":
                    self.physics.draw_hand_line(ink_draw, mx - 11.0, my, mx + 9.0, my + 0.5, marker_col, width=4, amplitude=0.7, segments=2)
                elif block.marker == "circle":
                    self.physics.draw_hand_circle(ink_draw, mx, my, 7.5, 7.0, marker_col, width=3)
                else:
                    r = 6.2
                    ink_draw.ellipse([mx - r, my - r, mx + r, my + r], fill=marker_col)
            self._draw_styled_run(page, line_spans, start_x=line_x, baseline_y=page.cursor_y, font=self.body_font)
            self._advance_lines(page, 1.0)

    def _render_numbered_item(self, block: NumberedItemBlock) -> None:
        indent_px = 70.0 + block.indent * 52.0
        text_x_base = self.layout.left_px + indent_px
        max_w = max(200.0, self.layout.right_px - text_x_base)
        wrapped = self._wrap_spans(block.spans, max_w, self.body_font)

        for idx, line_spans in enumerate(wrapped):
            page = self._ensure_space(self.layout.line_height_px * 0.45)
            wave = self.physics.line_left_offset(page.line_index)
            line_x = text_x_base + wave
            marker_prefix = ""
            if idx == 0:
                ink_draw = ImageDraw.Draw(page.ink, "RGBA")
                num_str = str(block.number)
                cx = line_x - 36.0
                cy = page.cursor_y - self.body_font.size * 0.30
                if block.circled and 1 <= block.number <= 8:
                    rx = 21.5 if len(num_str) <= 1 else 26.5
                    ry = 21.5
                    circle_col = self._ink_rgba(alpha=min(238, self.ink.base_alpha))
                    self.physics.draw_hand_circle(ink_draw, cx, cy, rx, ry, circle_col, width=3)
                    nw = self._measure_text(num_str, self.small_font)
                    self._draw_styled_run(
                        page,
                        [InlineSpan(text=num_str, bold=True)],
                        start_x=cx - nw / 2.0,
                        baseline_y=page.cursor_y - 2.0,
                        font=self.small_font,
                        record_text=False,
                    )
                    marker_prefix = f"({block.number}) "
                else:
                    label = f"{num_str}."
                    nw = self._measure_text(label, self.body_font)
                    self._draw_styled_run(
                        page,
                        [InlineSpan(text=label, bold=True)],
                        start_x=line_x - nw - 14.0,
                        baseline_y=page.cursor_y,
                        font=self.body_font,
                        record_text=False,
                    )
                    marker_prefix = f"{block.number}. "
            self._draw_styled_run(
                page,
                line_spans,
                start_x=line_x,
                baseline_y=page.cursor_y,
                font=self.body_font,
                text_prefix=marker_prefix,
            )
            self._advance_lines(page, 1.0)

    def _wrap_code_lines(self, code: str, max_chars: int) -> List[str]:
        max_chars = max(4, int(max_chars))
        out: List[str] = []
        for raw in code.split("\n"):
            expanded = raw.expandtabs(4)
            if not expanded.strip():
                out.append("")
                continue
            if len(expanded) <= max_chars:
                out.append(expanded)
                continue
            lead_spaces = len(expanded) - len(expanded.lstrip(" "))
            prefix = " " * min(lead_spaces + 2, max(0, max_chars // 3))
            cur_lead = lead_spaces
            cur = expanded
            while len(cur) > max_chars:
                # Search strictly past the current line's leading indent so continuation
                # spaces inside `prefix` can never be matched as a break point forever.
                split_at = cur.rfind(" ", cur_lead + 1, max_chars)
                if split_at == -1:
                    split_at = max_chars
                chunk = cur[:split_at]
                rest = cur[split_at:].lstrip(" ")
                if not chunk.strip() and not rest:
                    cur = ""
                    break
                if len(prefix) + len(rest) >= len(cur):
                    split_at = max_chars
                    chunk = cur[:split_at]
                    rest = cur[split_at:].lstrip(" ")
                out.append(chunk)
                if not rest:
                    cur = ""
                    break
                cur = prefix + rest
                cur_lead = len(prefix)
            if cur:
                out.append(cur)
        return out or [""]

    def _render_code_block(self, block: CodeBlock) -> None:
        lh = self.layout.line_height_px
        raw_lang = block.language.strip()
        safe_first_y = max(self.layout.first_line_px, self.layout.header_line_px + self.body_font.size * 1.45)
        full_page_capacity = self.layout.bottom_px - (safe_first_y - lh * 0.40)

        # Native offline graphical diagram & mind-map pass (atomic across page breaks).
        diag_max_w = int(max(360.0, self.layout.content_width_px - 24.0))
        diag = render_diagram_block(
            code=block.code,
            language=raw_lang,
            max_width=diag_max_w,
            label_font=self.body_font,
            root_font=self.h2_font,
            small_font=self.small_font,
            ink=self.ink,
            highlighter_name=self.default_hl_name,
            physics=self.physics,
        )
        if diag is not None:
            tint_img = diag.tint_layer
            ink_img = diag.ink_layer
            draw_w, draw_h = diag.width, diag.height
            try:
                # Never split a diagram mid-graphic: scale down cleanly if taller than a single full page.
                max_diag_h = max(180.0, full_page_capacity - 24.0)
                if draw_h > max_diag_h:
                    ratio = max_diag_h / float(draw_h)
                    draw_w = max(1, int(round(draw_w * ratio)))
                    draw_h = max(1, int(round(draw_h * ratio)))
                    prev_tint, prev_ink = tint_img, ink_img
                    tint_img = prev_tint.resize((draw_w, draw_h), Image.Resampling.LANCZOS)
                    ink_img = prev_ink.resize((draw_w, draw_h), Image.Resampling.LANCZOS)
                    prev_tint.close()
                    prev_ink.close()

                page = self._current_page()
                top_y = page.cursor_y - lh * 0.32
                if top_y + draw_h > self.layout.bottom_px and page.line_index > 0:
                    page = self._new_page()
                    top_y = page.cursor_y - lh * 0.32

                draw_x = int(round(self.layout.left_px + max(0.0, (self.layout.content_width_px - draw_w) / 2.0)))
                draw_y = int(round(max(self.layout.header_line_px + 8.0, top_y)))
                page.tint.alpha_composite(tint_img, dest=(draw_x, draw_y))
                page.ink.alpha_composite(ink_img, dest=(draw_x, draw_y))
            finally:
                tint_img.close()
                ink_img.close()

            for raw_txt in diag.text_lines:
                safe_txt = normalize_text_line(raw_txt, strip_leading=True)
                if safe_txt.strip():
                    page.text_lines.append(safe_txt)

            self._code_block_placements.append(
                {
                    "language": raw_lang,
                    "kind": diag.kind,
                    "line_count": len(block.code.splitlines()),
                    "pages": [self._page_count],
                    "chunks": 1,
                }
            )
            next_line_idx = max(
                page.line_index + 1,
                int(math.ceil((draw_y + draw_h + lh * 0.42 - self.layout.first_line_px) / lh)),
            )
            page.line_index = next_line_idx
            page.cursor_y = self.layout.first_line_px + next_line_idx * lh
            return

        # Extra vertical step & bottom padding ensures descenders never touch the dashed frame.
        code_step = max(lh * 0.78, self.mono_font.size * 1.48)
        indent_x = self.layout.left_px + 30.0
        box_x0 = indent_x
        box_x1 = self.layout.right_px - 18.0
        pad_x = 30.0
        pad_top = 30.0
        pad_bottom = 34.0
        inner_w = max(200.0, (box_x1 - box_x0) - pad_x * 2)

        char_w = max(8.0, self._measure_text("M", self.mono_font))
        max_chars = max(18, int(inner_w // char_w))
        code_lines = self._wrap_code_lines(block.code, max_chars)

        # Keep fenced code/ASCII diagrams atomic whenever the full box fits on one page.
        full_box_h = pad_top + pad_bottom + len(code_lines) * code_step

        page = self._current_page()
        if full_box_h + lh * 0.15 <= full_page_capacity and page.line_index > 0:
            if (page.cursor_y - lh * 0.40) + full_box_h + lh * 0.15 > self.layout.bottom_px:
                page = self._new_page()

        # Strip fence-language labels (jsp, rjsp, java, html, text, diagram, mindmap, etc.) from rendered output.
        display_lang = "" if raw_lang.lower() in _SUPPRESSED_FENCE_LABELS else raw_lang

        remaining = list(code_lines)
        first_chunk = True
        pages_used: List[int] = []
        while remaining:
            page = self._current_page()
            avail_h = self.layout.bottom_px - (page.cursor_y - lh * 0.40)
            max_rows_here = int((avail_h - pad_top - pad_bottom + 1e-6) // code_step)
            if full_box_h <= full_page_capacity and (
                len(remaining) <= max_rows_here
                or (page.cursor_y - lh * 0.40) + full_box_h <= self.layout.bottom_px + 1e-6
            ):
                chunk_rows = remaining
                remaining = []
            elif max_rows_here < 4 and page.line_index > 0:
                page = self._new_page()
                avail_h = self.layout.bottom_px - (page.cursor_y - lh * 0.40)
                max_rows_here = max(2, int((avail_h - pad_top - pad_bottom) // code_step))
                chunk_rows = remaining[:max_rows_here]
                remaining = remaining[len(chunk_rows) :]
            else:
                chunk_rows = remaining[: max(1, max_rows_here)]
                remaining = remaining[len(chunk_rows) :]

            pages_used.append(self._page_count)
            box_y0 = page.cursor_y - lh * 0.40
            box_y1 = box_y0 + pad_top + pad_bottom + len(chunk_rows) * code_step

            tint_draw = ImageDraw.Draw(page.tint, "RGBA")
            tint_draw.rounded_rectangle([box_x0, box_y0, box_x1, box_y1], radius=8, fill=(238, 241, 246, 132))
            ink_draw = ImageDraw.Draw(page.ink, "RGBA")
            border_col = self._ink_rgba(alpha=min(210, self.ink.base_alpha - 20), rgb_override=(52, 66, 92))
            self.physics.draw_hand_box(
                ink_draw,
                box_x0,
                box_y0,
                box_x1,
                box_y1,
                color=border_col,
                width=3,
                dashed=True,
                amplitude=1.0,
            )

            badge_text = ""
            if first_chunk and display_lang:
                badge_text = f" {display_lang} "
            elif not first_chunk:
                badge_text = f" {display_lang} (cont.) " if display_lang else " (cont.) "

            if badge_text:
                tw = self._measure_text(badge_text, self.mono_label_font)
                tx0 = box_x0 + 22.0
                ty0 = box_y0 - 15.0
                paper_bg = self._base_paper_template.getpixel((int(box_x0 + 30), int(max(0, box_y0 - 20))))
                pill_rgb = paper_bg[:3]
                ink_draw.rectangle([tx0, ty0, tx0 + tw + 6, ty0 + 32], fill=(pill_rgb[0], pill_rgb[1], pill_rgb[2], 252))
                self._draw_styled_run(
                    page,
                    [InlineSpan(text=badge_text, code=True)],
                    start_x=tx0 + 2,
                    baseline_y=box_y0 + 8.0,
                    font=self.mono_label_font,
                    rgb_override=(64, 78, 108),
                    alpha_scale=0.95,
                    disable_jitter=True,
                    code_mode=True,
                    record_text=False,
                )
            first_chunk = False

            cur_y = box_y0 + pad_top + self.mono_font.size * 0.90
            for code_line in chunk_rows:
                self._draw_styled_run(
                    page,
                    [InlineSpan(text=code_line, code=True)],
                    start_x=box_x0 + pad_x,
                    baseline_y=cur_y,
                    font=self.mono_font,
                    rgb_override=(28, 36, 52),
                    x_progress_width=inner_w,
                    code_mode=True,
                )
                cur_y += code_step

            next_line_idx = max(page.line_index + 1, int(math.ceil((box_y1 + lh * 0.35 - self.layout.first_line_px) / lh)))
            page.line_index = next_line_idx
            page.cursor_y = self.layout.first_line_px + next_line_idx * lh
            if remaining:
                self._new_page()

        self._code_block_placements.append(
            {
                "language": raw_lang,
                "line_count": len(code_lines),
                "pages": pages_used,
                "chunks": len(pages_used),
            }
        )

    def _render_callout(self, block: CalloutBlock) -> None:
        lh = self.layout.line_height_px
        bracket_x = self.layout.left_px + 28.0
        text_x = bracket_x + 34.0
        max_w = max(220.0, self.layout.right_px - text_x - 10.0)
        q_font = self.quote_font

        all_lines: List[Tuple[List[InlineSpan], bool]] = []
        for p_idx, para in enumerate(block.paragraphs):
            spans = list(para)
            if p_idx == 0 and block.label:
                spans = [InlineSpan(text=f"{block.label} ", bold=True)] + spans
            for l_spans in self._wrap_spans(spans, max_w, q_font):
                all_lines.append((l_spans, False))
            if p_idx + 1 < len(block.paragraphs):
                all_lines.append(([], True))
        if not all_lines and block.label:
            all_lines.append(([InlineSpan(text=block.label, bold=True)], False))

        total_h = max(1, len(all_lines)) * lh
        safe_first_y = max(self.layout.first_line_px, self.layout.header_line_px + self.body_font.size * 1.45)
        full_page_capacity = self.layout.bottom_px - (safe_first_y - lh * 0.40)
        keep_h = total_h if total_h <= full_page_capacity else min(total_h, lh * 4.0)
        page = self._ensure_space(keep_h)
        start_line_y = page.cursor_y - q_font.size * 0.72
        is_trap = bool(getattr(block, "is_exam_trap", False) or block.kind == "exam_trap")
        is_important = is_trap or block.kind in ("important", "warning", "caution")
        accent_rgb = RED_HEADING_RGB if is_important else self.ink.rgb
        accent_col = (accent_rgb[0], accent_rgb[1], accent_rgb[2], min(240, self.ink.base_alpha))
        use_trap_rail = is_trap and self.config.exam_trap_rails

        def draw_margin_decoration(target_page: PageCanvas, y0: float, y1: float, draw_badge: bool) -> None:
            if use_trap_rail:
                tint_draw = ImageDraw.Draw(target_page.tint, "RGBA")
                tint_draw.rounded_rectangle(
                    [bracket_x - 4.0, y0 - 6.0, self.layout.right_px - 6.0, y1 + 8.0],
                    radius=8,
                    fill=(255, 236, 232, 118),
                )
                ink_draw = ImageDraw.Draw(target_page.ink, "RGBA")
                # Crisp double-stroke crimson left-rail accent bar.
                self.physics.draw_hand_line(ink_draw, bracket_x - 2.0, y0 - 4.0, bracket_x - 2.0, y1 + 6.0, accent_col, width=7, amplitude=0.7)
                self.physics.draw_hand_line(
                    ink_draw,
                    bracket_x + 7.0,
                    y0 - 2.0,
                    bracket_x + 7.0,
                    y1 + 4.0,
                    (accent_rgb[0], accent_rgb[1], accent_rgb[2], 145),
                    width=2,
                    amplitude=0.6,
                )
                if draw_badge:
                    # Subtle margin diamond badge with "!" alert mark.
                    dx = self.layout.left_px - 10.0
                    dy = y0 + 22.0
                    r = 16.0
                    ink_draw.polygon([(dx, dy - r), (dx + r, dy), (dx, dy + r), (dx - r, dy)], outline=accent_col, fill=(255, 240, 236, 230), width=3)
                    ink_draw.line([(dx, dy - 8.0), (dx, dy + 2.0)], fill=accent_col, width=4)
                    ink_draw.ellipse([dx - 2.5, dy + 5.5, dx + 2.5, dy + 10.5], fill=accent_col)
                    self._exam_trap_rails_drawn += 1
                return

            ink_draw = ImageDraw.Draw(target_page.ink, "RGBA")
            self.physics.draw_hand_bracket(ink_draw, bracket_x, y0, y1, color=accent_col, width=4, lip=14.0)
            if draw_badge:
                star_cx = self.layout.left_px - 4.0
                star_cy = y0 + 26.0
                self.physics.draw_hand_star(ink_draw, star_cx, star_cy, radius=18.0, color=accent_col, width=3)

        chunk_start_y = start_line_y
        active_page = page
        drew_star = False
        pages_used: List[int] = [self._page_count]

        for line_spans, is_gap in all_lines:
            if active_page.cursor_y > self.layout.bottom_px and active_page.line_index > 0:
                draw_margin_decoration(active_page, chunk_start_y, active_page.cursor_y - lh * 0.70, is_important and not drew_star)
                drew_star = True
                active_page = self._new_page()
                pages_used.append(self._page_count)
                chunk_start_y = active_page.cursor_y - q_font.size * 0.72

            if is_gap:
                self._advance_lines(active_page, 0.5)
                continue

            wave = self.physics.line_left_offset(active_page.line_index) * 0.45
            if is_important and line_spans and block.label and line_spans[0].text.startswith(block.label):
                label_len = len(block.label)
                head_text = line_spans[0].text[:label_len]
                tail_text = line_spans[0].text[label_len:]
                end_x = self._draw_styled_run(
                    active_page,
                    [InlineSpan(text=head_text, bold=True)],
                    start_x=text_x + wave,
                    baseline_y=active_page.cursor_y,
                    font=q_font,
                    rgb_override=RED_HEADING_RGB,
                )
                rem_spans = ([InlineSpan(text=tail_text, bold=line_spans[0].bold)] if tail_text else []) + list(line_spans[1:])
                self._draw_styled_run(active_page, rem_spans, start_x=end_x, baseline_y=active_page.cursor_y, font=q_font)
            else:
                self._draw_styled_run(active_page, line_spans, start_x=text_x + wave, baseline_y=active_page.cursor_y, font=q_font)
            self._advance_lines(active_page, 1.0)

        end_line_y = active_page.cursor_y - lh + q_font.size * 0.30
        draw_margin_decoration(active_page, chunk_start_y, max(chunk_start_y + 42.0, end_line_y), is_important and not drew_star)
        self._callout_placements.append(
            {
                "kind": block.kind,
                "label": block.label,
                "is_exam_trap": is_trap,
                "pages": pages_used,
                "chunks": len(pages_used),
            }
        )
        self._advance_lines(active_page, 0.38)

    def _compute_table_col_widths(self, table: TableBlock, total_w: float) -> List[float]:
        col_count = len(table.headers)
        if col_count == 0:
            return []
        cell_font = self.small_font
        weights: List[float] = []
        for c in range(col_count):
            max_len = self._measure_text("".join(s.text for s in table.headers[c]), cell_font) + 48.0
            for row in table.rows:
                if c < len(row):
                    w = self._measure_text("".join(s.text for s in row[c]), cell_font) + 48.0
                    max_len = max(max_len, w)
            weights.append(max(120.0, min(max_len, total_w * 0.55)))

        s = sum(weights)
        if s <= 0:
            return [total_w / col_count] * col_count
        scaled = [total_w * (w / s) for w in weights]
        min_w = min(130.0, total_w / col_count)
        scaled = [max(min_w, w) for w in scaled]
        fix_s = sum(scaled)
        return [total_w * (w / fix_s) for w in scaled]

    def _draw_table_row(
        self,
        page: PageCanvas,
        y_top: float,
        col_widths: List[float],
        alignments: List[str],
        cells: List[List[InlineSpan]],
        is_header: bool,
    ) -> float:
        cell_font = self.small_font
        row_step = max(self.layout.line_height_px * 0.76, cell_font.size * 1.45)
        pad_x = 18.0
        pad_top = 15.0
        pad_bottom = 20.0  # Generous descender clearance above bottom cell border.

        wrapped_cells: List[List[List[InlineSpan]]] = []
        max_lines = 1
        for c, w in enumerate(col_widths):
            spans = cells[c] if c < len(cells) else []
            if is_header:
                spans = [
                    InlineSpan(
                        s.text,
                        bold=True,
                        italic=s.italic,
                        highlight=s.highlight,
                        highlight_color=s.highlight_color,
                        underline=s.underline,
                        circled=s.circled,
                        code=s.code,
                    )
                    for s in spans
                ]
            lines = self._wrap_spans(spans, max(40.0, w - pad_x * 2), cell_font)
            wrapped_cells.append(lines)
            max_lines = max(max_lines, len(lines))

        row_h = pad_top + pad_bottom + max_lines * row_step
        x0 = self.layout.left_px + 8.0
        x1 = x0 + sum(col_widths)
        y_bot = y_top + row_h

        if is_header:
            tint_draw = ImageDraw.Draw(page.tint, "RGBA")
            tint_draw.rectangle([x0, y_top, x1, y_bot], fill=(230, 236, 246, 140))

        ink_draw = ImageDraw.Draw(page.ink, "RGBA")
        grid_col = self._ink_rgba(alpha=min(220, self.ink.base_alpha - 12))
        self.physics.draw_hand_line(ink_draw, x0, y_bot, x1, y_bot, grid_col, width=3 if is_header else 2, amplitude=0.95)

        cx = x0
        for c, w in enumerate(col_widths):
            self.physics.draw_hand_line(ink_draw, cx, y_top, cx, y_bot, grid_col, width=2, amplitude=0.8)
            align = alignments[c] if c < len(alignments) else "left"
            lines = wrapped_cells[c]
            text_y = y_top + pad_top + cell_font.size * 0.85
            for line_spans in lines:
                lw = sum(self._measure_text(s.text, self._fragment_font(s, cell_font)) for s in line_spans)
                if align == "center":
                    tx = cx + max(pad_x, (w - lw) / 2.0)
                elif align == "right":
                    tx = cx + max(pad_x, w - pad_x - lw)
                else:
                    tx = cx + pad_x
                self._draw_styled_run(page, line_spans, start_x=tx, baseline_y=text_y, font=cell_font, x_progress_width=max(100.0, w))
                text_y += row_step
            cx += w
        self.physics.draw_hand_line(ink_draw, x1, y_top, x1, y_bot, grid_col, width=2, amplitude=0.8)
        return y_bot

    def _render_table(self, block: TableBlock) -> None:
        if not block.headers:
            return
        total_w = self.layout.content_width_px - 16.0
        col_widths = self._compute_table_col_widths(block, total_w)
        x0 = self.layout.left_px + 8.0
        x1 = x0 + sum(col_widths)
        lh = self.layout.line_height_px
        page = self._ensure_space(lh * 2.6)

        def start_table_on_page(p: PageCanvas) -> float:
            y_top = p.cursor_y - lh * 0.45
            ink_draw = ImageDraw.Draw(p.ink, "RGBA")
            grid_col = self._ink_rgba(alpha=min(220, self.ink.base_alpha - 12))
            self.physics.draw_hand_line(ink_draw, x0, y_top, x1, y_top, grid_col, width=3, amplitude=1.0)
            return self._draw_table_row(p, y_top, col_widths, block.alignments, block.headers, is_header=True)

        pages_used: List[int] = [self._page_count]
        rows_on_page = 0
        y_cur = start_table_on_page(page)
        for row in block.rows:
            if y_cur + lh * 0.98 > self.layout.bottom_px and (page.line_index > 0 or rows_on_page > 0):
                page = self._new_page()
                pages_used.append(self._page_count)
                rows_on_page = 0
                y_cur = start_table_on_page(page)
            y_cur = self._draw_table_row(page, y_cur, col_widths, block.alignments, row, is_header=False)
            rows_on_page += 1
            page.cursor_y = y_cur
            page.line_index = max(page.line_index, rows_on_page)

        self._table_placements.append(
            {
                "headers": ["".join(s.text for s in h).strip() for h in block.headers],
                "row_count": len(block.rows),
                "pages": pages_used,
                "chunks": len(pages_used),
            }
        )
        next_idx = max(page.line_index + 1, int(math.ceil((y_cur + lh * 0.45 - self.layout.first_line_px) / lh)))
        page.line_index = next_idx
        page.cursor_y = self.layout.first_line_px + next_idx * lh

    def _render_image(self, block: ImageBlock) -> None:
        lh = self.layout.line_height_px
        safe_first_y = max(self.layout.first_line_px, self.layout.header_line_px + self.body_font.size * 1.45)
        raw_path = Path(block.path).expanduser()
        if raw_path.is_absolute():
            resolved = raw_path
        elif self.config.base_dir is not None:
            resolved = (Path(self.config.base_dir) / raw_path).resolve()
        else:
            resolved = raw_path.resolve()

        alt_label = block.alt.strip() or raw_path.name or "Embedded image"
        caption_h = (self.meta_font.size * 1.45) if block.alt.strip() else 0.0
        max_w = max(240.0, self.layout.content_width_px * 0.90)
        max_h = max(180.0, min((self.layout.bottom_px - safe_first_y) - caption_h - 48.0, self.layout.content_width_px * 0.68))

        loaded: Optional[Image.Image] = None
        error_note = ""
        if resolved.is_file():
            try:
                with Image.open(resolved) as src:
                    rgba = src.convert("RGBA")
                    white_bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
                    composited = Image.alpha_composite(white_bg, rgba)
                    rgba.close()
                    white_bg.close()
                    loaded = composited.convert("RGB")
                    composited.close()
            except Exception as exc:
                error_note = str(exc)
        else:
            error_note = "file not found"

        if loaded is None:
            box_w = min(max_w, self.layout.content_width_px * 0.86)
            box_h = max(136.0, lh * 1.65)
            page = self._current_page()
            top_y = page.cursor_y - lh * 0.25
            if top_y + box_h > self.layout.bottom_px and page.line_index > 0:
                page = self._new_page()
                top_y = page.cursor_y - lh * 0.25

            bx0 = self.layout.left_px + (self.layout.content_width_px - box_w) / 2.0
            bx1 = bx0 + box_w
            by0 = top_y
            by1 = by0 + box_h
            td = ImageDraw.Draw(page.tint, "RGBA")
            td.rounded_rectangle([bx0, by0, bx1, by1], radius=8, fill=(242, 240, 236, 130))
            idraw = ImageDraw.Draw(page.ink, "RGBA")
            self.physics.draw_hand_box(
                idraw, bx0, by0, bx1, by1,
                color=self._ink_rgba(alpha=min(195, self.ink.base_alpha - 25), rgb_override=(120, 72, 68)),
                width=3, dashed=True, amplitude=1.0,
            )
            msg = f"[Image missing: {alt_label}]"
            mw = self._measure_text(msg, self.meta_font)
            idraw.text((bx0 + (box_w - mw) / 2.0, by0 + (box_h - self.meta_font.size) / 2.0 - 4.0), msg, font=self.meta_font, fill=self._ink_rgba(alpha=210, rgb_override=(112, 58, 54)))
            page.text_lines.append(normalize_text_line(msg, strip_leading=True))
            self._image_placements.append(
                {"path": str(block.path), "alt": alt_label, "status": "fallback", "reason": error_note, "page": self._page_count}
            )
            next_idx = max(page.line_index + 1, int(math.ceil((by1 + lh * 0.35 - self.layout.first_line_px) / lh)))
            page.line_index = next_idx
            page.cursor_y = self.layout.first_line_px + next_idx * lh
            return

        # Deterministic aspect-preserving sizing (cap upscaling at 2.0x to avoid pixelation).
        src_w, src_h = loaded.size
        scale = min(max_w / max(1.0, src_w), max_h / max(1.0, src_h), 2.0)
        draw_w = max(1, int(round(src_w * scale)))
        draw_h = max(1, int(round(src_h * scale)))
        resized = loaded.resize((draw_w, draw_h), Image.Resampling.LANCZOS) if (draw_w, draw_h) != (src_w, src_h) else loaded
        if resized is not loaded:
            loaded.close()
        total_h = draw_h + caption_h + 16.0

        try:
            page = self._current_page()
            top_y = page.cursor_y - lh * 0.25
            if top_y + total_h > self.layout.bottom_px and page.line_index > 0:
                page = self._new_page()
                top_y = page.cursor_y - lh * 0.25

            dx = int(round(self.layout.left_px + (self.layout.content_width_px - draw_w) / 2.0))
            dy = int(round(max(self.layout.header_line_px + 8.0, top_y)))
            # Multiply composite onto hl_multiply so white backgrounds drop cleanly over rulings/paper texture.
            region = page.hl_multiply.crop((dx, dy, dx + draw_w, dy + draw_h))
            blended = ImageChops.multiply(region, resized)
            region.close()
            page.hl_multiply.paste(blended, (dx, dy))
            blended.close()
        finally:
            resized.close()

        if block.alt.strip():
            cap = block.alt.strip()
            cw = self._measure_text(cap, self.meta_font)
            cap_x = self.layout.left_px + max(0.0, (self.layout.content_width_px - cw) / 2.0)
            cap_y = dy + draw_h + self.meta_font.size * 1.05
            self._draw_styled_run(
                page,
                [InlineSpan(text=cap, italic=True)],
                start_x=cap_x,
                baseline_y=cap_y,
                font=self.meta_font,
                alpha_scale=0.78,
                disable_jitter=True,
            )
        else:
            page.text_lines.append(normalize_text_line(f"[Image: {alt_label}]", strip_leading=True))

        self._image_placements.append(
            {"path": str(resolved), "alt": alt_label, "status": "embedded", "size": (draw_w, draw_h), "page": self._page_count}
        )
        next_idx = max(page.line_index + 1, int(math.ceil((dy + total_h + lh * 0.35 - self.layout.first_line_px) / lh)))
        page.line_index = next_idx
        page.cursor_y = self.layout.first_line_px + next_idx * lh

    def _render_hr(self) -> None:
        page = self._ensure_space(self.layout.line_height_px)
        ink_draw = ImageDraw.Draw(page.ink, "RGBA")
        y = page.cursor_y - self.layout.line_height_px * 0.25
        col = self._ink_rgba(alpha=min(200, self.ink.base_alpha - 25))
        self.physics.draw_hand_line(ink_draw, self.layout.left_px + 24, y, self.layout.right_px - 24, y, col, width=2, amplitude=1.4)
        self._advance_lines(page, 0.75)

    def _finalize_spooled_pages(self, spool_dir: Path) -> Tuple[List[Path], List[PageTextSections]]:
        """Stamp total-page-dependent header/footer strips and optional scan shader one page at a time."""
        if self._spool_single_pass:
            return list(self._spooled_final_paths), list(self._completed_page_sections)

        total_pages = self._page_count
        final_paths: List[Path] = []
        final_sections: List[PageTextSections] = []
        w = self.layout.width_px
        header_h = min(A4_HEIGHT_PX, max(120, int(math.ceil(self.layout.header_line_px + 28.0))))
        footer_baseline = A4_HEIGHT_PX - mm_to_px(7.8)
        footer_y0 = max(0, int(math.floor(footer_baseline - self.meta_font.size * 0.95 - 36.0)))
        footer_h = max(1, A4_HEIGHT_PX - footer_y0)

        for idx, (raw_path, sec) in enumerate(zip(self._spooled_raw_paths, self._completed_page_sections), start=1):
            with Image.open(raw_path) as src:
                rgb = src.convert("RGB")

            header_lines = list(sec.header)
            footer_lines = list(sec.footer)
            if self.config.page_numbers or self.config.footer:
                rgba = rgb.convert("RGBA")
                rgb.close()
                if self.config.page_numbers:
                    h_ink = Image.new("RGBA", (w, header_h), (0, 0, 0, 0))
                    h_dummy = PageCanvas(
                        base=h_ink,
                        hl_multiply=h_ink,
                        tint=h_ink,
                        ink=h_ink,
                        header_lines=header_lines,
                    )
                    self._stamp_page_number(h_dummy, idx, total_pages)
                    rgba.alpha_composite(h_ink, dest=(0, 0))
                    h_ink.close()
                if self.config.footer:
                    f_ink = Image.new("RGBA", (w, footer_h), (0, 0, 0, 0))
                    f_dummy = PageCanvas(
                        base=f_ink,
                        hl_multiply=f_ink,
                        tint=f_ink,
                        ink=f_ink,
                        footer_lines=footer_lines,
                    )
                    self._stamp_page_footer(f_dummy, idx, total_pages, y_offset=float(footer_y0))
                    rgba.alpha_composite(f_ink, dest=(0, footer_y0))
                    f_ink.close()
                rgb = rgba.convert("RGB")
                rgba.close()

            if self.config.scan_effect:
                page_seed = (self.config.seed + idx * 997) if self.config.seed is not None else None
                scanned = apply_scan_shader(rgb, seed=page_seed)
                rgb.close()
                rgb = scanned

            final_path = spool_dir / f"page_{idx:04d}.png"
            rgb.save(final_path, format="PNG", compress_level=1)
            rgb.close()
            raw_path.unlink(missing_ok=True)
            final_paths.append(final_path)
            final_sections.append(PageTextSections(header=header_lines, body=list(sec.body), footer=footer_lines))

            if self.config.low_memory:
                gc.collect()

        self._spooled_raw_paths.clear()
        self._spooled_final_paths = list(final_paths)
        self._completed_page_sections = list(final_sections)
        return final_paths, final_sections

    def _estimate_next_block_reserve(self, next_block: Optional[Block]) -> float:
        """Reserve space below a heading so it does not strand above its first content block."""
        lh = self.layout.line_height_px
        if next_block is None:
            return 0.0
        if isinstance(next_block, CodeBlock):
            code_step = max(lh * 0.78, self.mono_font.size * 1.48)
            box_x0 = self.layout.left_px + 30.0
            box_x1 = self.layout.right_px - 18.0
            inner_w = max(200.0, (box_x1 - box_x0) - 60.0)
            char_w = max(8.0, self._measure_text("M", self.mono_font))
            max_chars = max(18, int(inner_w // char_w))
            code_lines = self._wrap_code_lines(next_block.code, max_chars)
            est_h = 30.0 + 34.0 + len(code_lines) * code_step + lh * 0.35
            return est_h if len(code_lines) <= 14 else lh * 4.0
        if isinstance(next_block, CalloutBlock):
            max_w = max(220.0, self.layout.right_px - (self.layout.left_px + 62.0) - 10.0)
            line_cnt = 0
            for p_idx, para in enumerate(next_block.paragraphs):
                spans = ([InlineSpan(text=f"{next_block.label} ", bold=True)] + list(para)) if (p_idx == 0 and next_block.label) else list(para)
                line_cnt += len(self._wrap_spans(spans, max_w, self.quote_font))
            return max(lh * 2.0, min(line_cnt, 10) * lh + lh * 0.38)
        if isinstance(next_block, ParagraphBlock):
            max_w = max(220.0, self.layout.content_width_px - 12.0)
            para_lines = self._wrap_spans(next_block.spans, max_w, self.body_font)
            line_cnt = max(1, len(para_lines))
            if line_cnt <= 3:
                return line_cnt * lh + lh * 0.35
            return lh * 2.4
        if isinstance(next_block, TableBlock):
            row_step = max(lh * 0.76, self.small_font.size * 1.45)
            sample_rows = min(len(next_block.rows), 2)
            # Header + up to 2 body rows so heading stays anchored with the table start.
            return (1 + sample_rows) * (row_step + 35.0) + lh * 0.45
        return lh * 2.0

    def render_blocks_to_spool(
        self,
        blocks: Sequence[Block],
        spool_dir: Path,
    ) -> Tuple[List[Path], List[PageTextSections]]:
        """Render blocks using a single active ``PageCanvas``, spooling finished PNGs to ``spool_dir``."""
        target_dir = Path(spool_dir)
        target_dir.mkdir(parents=True, exist_ok=True)

        self._active_page = None
        self._page_count = 0
        self._max_concurrent_active_pages = 0
        self._active_spool_dir = target_dir
        self._spooled_raw_paths = []
        self._spooled_final_paths = []
        self._completed_page_sections = []
        self._spool_single_pass = not (self.config.page_numbers or self.config.footer)
        self._heading_underlines: List[Dict[str, object]] = []
        self._code_block_placements = []
        self._callout_placements = []
        self._table_placements = []
        self._image_placements = []
        self._exam_trap_rails_drawn = 0
        self._next_block_reserve_px = 0.0
        clean_date = _normalize_date_text(self.config.date_text)
        self._suppress_page1_date = _doc_has_matching_header_date(blocks, clean_date)

        try:
            self._active_block_type = "init"
            self._new_page()
            total_blocks = len(blocks)
            for b_idx, block in enumerate(blocks):
                self._active_block_type = type(block).__name__
                next_blk = blocks[b_idx + 1] if b_idx + 1 < total_blocks else None
                self._next_block_reserve_px = self._estimate_next_block_reserve(next_blk) if isinstance(block, HeadingBlock) else 0.0
                if isinstance(block, HeadingBlock):
                    self._render_heading(block)
                elif isinstance(block, ParagraphBlock):
                    self._render_paragraph(block)
                elif isinstance(block, BulletItemBlock):
                    self._render_bullet_item(block)
                elif isinstance(block, NumberedItemBlock):
                    self._render_numbered_item(block)
                elif isinstance(block, CodeBlock):
                    self._render_code_block(block)
                elif isinstance(block, CalloutBlock):
                    self._render_callout(block)
                elif isinstance(block, TableBlock):
                    self._render_table(block)
                elif isinstance(block, ImageBlock):
                    self._render_image(block)
                elif isinstance(block, HorizontalRuleBlock):
                    self._render_hr()

            self._flush_active_page()
            final_paths, page_sections = self._finalize_spooled_pages(target_dir)
        finally:
            self._next_block_reserve_px = 0.0
            self._active_block_type = "idle"
            if self._active_page is not None:
                _close_page_canvas(self._active_page)
                self._active_page = None
            self._active_spool_dir = None

        self.page_sections = page_sections
        self.page_texts = [sec.combined_text() for sec in page_sections]
        return final_paths, page_sections

    def render_blocks_with_sections(self, blocks: Sequence[Block]) -> Tuple[List[Image.Image], List[PageTextSections]]:
        """Render parsed Markdown blocks and return ``(page_images, per_page_text_sections)``.

        Internally renders with a single active ``PageCanvas`` spooled to disk, then loads
        final RGB page images for callers that explicitly need in-memory ``List[Image.Image]``.
        """
        with tempfile.TemporaryDirectory(prefix="handwrite_spool_") as tmp_dir:
            paths, page_sections = self.render_blocks_to_spool(blocks, Path(tmp_dir))
            rendered: List[Image.Image] = []
            for path in paths:
                with Image.open(path) as img:
                    rendered.append(img.convert("RGB"))
            return rendered, page_sections

    def render_blocks_with_text(self, blocks: Sequence[Block]) -> Tuple[List[Image.Image], List[str]]:
        """Render parsed Markdown blocks and return ``(page_images, per_page_plain_texts)``."""
        images, sections = self.render_blocks_with_sections(blocks)
        return images, [sec.combined_text() for sec in sections]

    def render_blocks(self, blocks: Sequence[Block]) -> List[Image.Image]:
        """Render parsed Markdown blocks into finished A4 @ 300 DPI RGB Images."""
        images, _ = self.render_blocks_with_sections(blocks)
        return images
