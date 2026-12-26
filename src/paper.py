"""A4 300 DPI paper templates, scan effect post-processing, and print calibration sheet."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from .effects import apply_scan_shader

DPI = 300
A4_WIDTH_MM = 210.0
A4_HEIGHT_MM = 297.0
MM_TO_PX = DPI / 25.4
A4_WIDTH_PX = 2480
A4_HEIGHT_PX = 3508

PAPER_PRESETS: Tuple[str, ...] = ("ruled", "margin_only", "grid", "dotted", "plain")
PAPER_CHOICES: Tuple[str, ...] = ("ruled", "unruled", "plain", "margin_only", "grid", "dotted")
PROFILE_CHOICES: Tuple[str, ...] = ("screen", "xerox", "reader")


@dataclass(frozen=True)
class RenderProfile:
    """Opinionated rendering preset bundling paper, ink, geometry, and v2 polish flags."""

    name: str
    paper: str
    ink: str
    highlighter: str
    red_headings: bool
    scan_effect: bool
    page_numbers: bool
    footer: bool
    section_dividers: bool
    exam_trap_rails: bool
    first_line_mm: float = 34.0
    line_height_mm: float = 8.0
    margin_line_mm: float = 24.0
    left_margin_mm: float = 28.0
    right_margin_mm: float = 16.0
    bottom_margin_mm: float = 16.0
    font_size_px: Optional[int] = None


RENDER_PROFILES: dict[str, RenderProfile] = {
    "screen": RenderProfile(
        name="screen",
        paper="ruled",
        ink="dark_gel",
        highlighter="yellow_pastel",
        red_headings=True,
        scan_effect=False,
        page_numbers=True,
        footer=True,
        section_dividers=False,
        exam_trap_rails=True,
        first_line_mm=34.0,
        line_height_mm=8.0,
        margin_line_mm=24.0,
        left_margin_mm=28.0,
        right_margin_mm=16.0,
        bottom_margin_mm=16.0,
        font_size_px=None,
    ),
    "xerox": RenderProfile(
        name="xerox",
        paper="plain",
        ink="black_fine",
        highlighter="none",
        red_headings=False,
        scan_effect=True,
        page_numbers=True,
        footer=True,
        section_dividers=False,
        exam_trap_rails=True,
        first_line_mm=32.0,
        line_height_mm=8.0,
        margin_line_mm=20.0,
        left_margin_mm=24.0,
        right_margin_mm=16.0,
        bottom_margin_mm=16.0,
        font_size_px=None,
    ),
    "reader": RenderProfile(
        name="reader",
        paper="margin_only",
        ink="black_fine",
        highlighter="yellow_pastel",
        red_headings=True,
        scan_effect=False,
        page_numbers=True,
        footer=True,
        section_dividers=True,
        exam_trap_rails=True,
        first_line_mm=32.0,
        line_height_mm=7.6,
        margin_line_mm=20.0,
        left_margin_mm=24.0,
        right_margin_mm=18.0,
        bottom_margin_mm=18.0,
        font_size_px=48,
    ),
}


def resolve_render_profile(name: Optional[str]) -> Optional[RenderProfile]:
    """Return a named ``RenderProfile`` (or ``None`` when no profile is selected)."""
    if not name:
        return None
    key = name.strip().lower()
    if key not in RENDER_PROFILES:
        valid = ", ".join(PROFILE_CHOICES)
        raise ValueError(f"Unknown profile '{name}'. Choose from: {valid}.")
    return RENDER_PROFILES[key]


def normalize_paper_preset(preset: str) -> str:
    """Normalize paper preset aliases (``unruled`` -> ``plain``)."""
    key = preset.strip().lower()
    if key == "unruled":
        return "plain"
    return key


def mm_to_px(mm: float) -> float:
    """Convert millimeters to pixels at 300 DPI."""
    return mm * MM_TO_PX


@dataclass(frozen=True)
class PaperLayout:
    """Physical layout geometry for an A4 sheet (in millimeters)."""

    preset: str = "ruled"
    top_header_mm: float = 24.0
    first_line_mm: float = 34.0
    line_height_mm: float = 8.0
    margin_line_mm: float = 24.0
    left_margin_mm: float = 28.0
    right_margin_mm: float = 16.0
    bottom_margin_mm: float = 16.0

    @property
    def width_px(self) -> int:
        return A4_WIDTH_PX

    @property
    def height_px(self) -> int:
        return A4_HEIGHT_PX

    @property
    def line_height_px(self) -> float:
        return mm_to_px(self.line_height_mm)

    @property
    def header_line_px(self) -> float:
        return mm_to_px(self.top_header_mm)

    @property
    def first_line_px(self) -> float:
        return mm_to_px(self.first_line_mm)

    @property
    def margin_line_px(self) -> float:
        return mm_to_px(self.margin_line_mm)

    @property
    def left_px(self) -> float:
        return mm_to_px(self.left_margin_mm)

    @property
    def right_px(self) -> float:
        return A4_WIDTH_PX - mm_to_px(self.right_margin_mm)

    @property
    def bottom_px(self) -> float:
        return A4_HEIGHT_PX - mm_to_px(self.bottom_margin_mm)

    @property
    def content_width_px(self) -> float:
        return max(100.0, self.right_px - self.left_px)

    @property
    def max_lines(self) -> int:
        usable = self.bottom_px - self.first_line_px
        return max(1, int(usable // self.line_height_px) + 1)


def create_paper_page(layout: PaperLayout) -> Image.Image:
    """Render an A4 @ 300 DPI background sheet for the configured paper preset."""
    preset = normalize_paper_preset(layout.preset)
    if preset not in PAPER_PRESETS:
        raise ValueError(f"Unknown paper preset '{layout.preset}'. Choose from: {', '.join(PAPER_CHOICES)}.")

    w, h = layout.width_px, layout.height_px
    if preset in ("plain", "margin_only"):
        bg = (255, 255, 255)
    elif preset == "grid":
        bg = (252, 252, 249)
    else:
        bg = (252, 251, 247)

    img = Image.new("RGB", (w, h), bg)
    draw = ImageDraw.Draw(img)

    margin_x = int(round(layout.margin_line_px))
    header_y = int(round(layout.header_line_px))
    step_y = layout.line_height_px

    if preset == "ruled":
        rule_color = (196, 214, 232)
        double_margin_color = (224, 152, 162)

        y = layout.first_line_px
        bottom_limit = layout.bottom_px + step_y * 0.25
        while y <= bottom_limit:
            yi = int(round(y))
            draw.line([(0, yi), (w, yi)], fill=rule_color, width=2)
            y += step_y

        # Classic notebook double header line and pink-red margin rule.
        draw.line([(0, header_y), (w, header_y)], fill=double_margin_color, width=3)
        draw.line([(0, header_y + 7), (w, header_y + 7)], fill=double_margin_color, width=2)
        draw.line([(margin_x, 0), (margin_x, h)], fill=double_margin_color, width=3)
        draw.line([(margin_x - 8, 0), (margin_x - 8, h)], fill=(234, 184, 190), width=1)

    elif preset == "margin_only":
        margin_color = (222, 148, 158)
        header_color = (226, 174, 182)
        draw.line([(0, header_y), (w, header_y)], fill=header_color, width=2)
        draw.line([(margin_x, 0), (margin_x, h)], fill=margin_color, width=3)

    elif preset == "grid":
        minor_step = mm_to_px(5.0)
        minor_color = (218, 229, 236)
        major_color = (188, 206, 218)
        left_pad = mm_to_px(10.0)
        top_pad = mm_to_px(10.0)
        right_lim = w - mm_to_px(10.0)
        bottom_lim = h - mm_to_px(10.0)

        idx = 0
        x = left_pad
        while x <= right_lim + 1:
            xi = int(round(x))
            is_major = idx % 5 == 0
            draw.line(
                [(xi, int(top_pad)), (xi, int(bottom_lim))],
                fill=major_color if is_major else minor_color,
                width=2 if is_major else 1,
            )
            idx += 1
            x = left_pad + idx * minor_step

        idx = 0
        y = top_pad
        while y <= bottom_lim + 1:
            yi = int(round(y))
            is_major = idx % 5 == 0
            draw.line(
                [(int(left_pad), yi), (int(right_lim), yi)],
                fill=major_color if is_major else minor_color,
                width=2 if is_major else 1,
            )
            idx += 1
            y = top_pad + idx * minor_step

    elif preset == "dotted":
        dot_step = mm_to_px(5.0)
        dot_color = (188, 194, 202)
        left_pad = mm_to_px(12.0)
        top_pad = mm_to_px(12.0)
        right_lim = w - mm_to_px(12.0)
        bottom_lim = h - mm_to_px(12.0)
        r = 2

        gy = 0
        y = top_pad
        while y <= bottom_lim + 1:
            gx = 0
            x = left_pad
            yi = int(round(y))
            while x <= right_lim + 1:
                xi = int(round(x))
                draw.ellipse([xi - r, yi - r, xi + r, yi + r], fill=dot_color)
                gx += 1
                x = left_pad + gx * dot_step
            gy += 1
            y = top_pad + gy * dot_step

    return img


def apply_scan_effect(page: Image.Image, seed: Optional[int] = None) -> Image.Image:
    """Backward-compatible wrapper delegating to ``src.effects.apply_scan_shader``."""
    return apply_scan_shader(page, seed=seed)


def _load_calibration_font(size: int, font_path: Optional[Path] = None, bold: bool = False) -> ImageFont.FreeTypeFont:
    candidates = []
    if font_path is not None:
        candidates.append(str(font_path))
    if bold:
        candidates.extend(
            [
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
                "C:/Windows/Fonts/arialbd.ttf",
            ]
        )
    candidates.extend(
        [
            "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
            "C:/Windows/Fonts/consola.ttf",
            "C:/Windows/Fonts/arial.ttf",
        ]
    )
    for cand in candidates:
        p = Path(cand)
        if p.is_file():
            try:
                return ImageFont.truetype(str(p), size=size)
            except Exception:
                continue
    return ImageFont.load_default()  # type: ignore[return-value]


def _draw_crosshair(draw: ImageDraw.ImageDraw, cx: float, cy: float, r: float, color: Tuple[int, int, int]) -> None:
    draw.ellipse([cx - r * 0.55, cy - r * 0.55, cx + r * 0.55, cy + r * 0.55], outline=color, width=3)
    draw.line([(cx - r, cy), (cx + r, cy)], fill=color, width=2)
    draw.line([(cx, cy - r), (cx, cy + r)], fill=color, width=2)


def render_print_calibration_page(layout: PaperLayout, font_path: Optional[Path] = None) -> Image.Image:
    """Generate a 1-page A4 @ 300 DPI alignment test sheet for pre-ruled notebook printing."""
    w, h = A4_WIDTH_PX, A4_HEIGHT_PX
    img = Image.new("RGB", (w, h), (255, 255, 255))
    draw = ImageDraw.Draw(img)

    title_font = _load_calibration_font(42, bold=True)
    head_font = _load_calibration_font(30, bold=True)
    label_font = _load_calibration_font(22, font_path=None)
    tiny_font = _load_calibration_font(18, font_path=None)

    ink_dark = (26, 30, 38)
    ink_muted = (92, 98, 110)
    cobalt = (28, 78, 168)
    crimson = (176, 42, 54)
    teal = (22, 128, 124)
    amber = (168, 108, 22)

    # Outer millimeter border frame at 10 mm inset.
    frame_mm = 10.0
    x0 = mm_to_px(frame_mm)
    y0 = mm_to_px(frame_mm)
    x1 = mm_to_px(A4_WIDTH_MM - frame_mm)
    y1 = mm_to_px(A4_HEIGHT_MM - frame_mm)
    draw.rectangle([x0, y0, x1, y1], outline=ink_dark, width=3)

    # Millimeter ticks along top and left edges.
    for mm_x in range(10, 201):
        px = mm_to_px(mm_x)
        if mm_x % 10 == 0:
            tick_h = 26
            draw.line([(px, y0), (px, y0 + tick_h)], fill=ink_dark, width=2)
            draw.line([(px, y1), (px, y1 - tick_h)], fill=ink_dark, width=2)
            if 20 <= mm_x <= 190:
                draw.text((px + 3, y0 + tick_h - 2), f"{mm_x}", fill=ink_muted, font=tiny_font)
        elif mm_x % 5 == 0:
            tick_h = 16
            draw.line([(px, y0), (px, y0 + tick_h)], fill=ink_muted, width=2)
            draw.line([(px, y1), (px, y1 - tick_h)], fill=ink_muted, width=2)
        else:
            tick_h = 9
            draw.line([(px, y0), (px, y0 + tick_h)], fill=(150, 155, 165), width=1)

    for mm_y in range(10, 288):
        py = mm_to_px(mm_y)
        if mm_y % 10 == 0:
            tick_w = 26
            draw.line([(x0, py), (x0 + tick_w, py)], fill=ink_dark, width=2)
            draw.line([(x1, py), (x1 - tick_w, py)], fill=ink_dark, width=2)
            if 20 <= mm_y <= 280:
                draw.text((x0 + tick_w + 4, py - 10), f"{mm_y}", fill=ink_muted, font=tiny_font)
        elif mm_y % 5 == 0:
            tick_w = 16
            draw.line([(x0, py), (x0 + tick_w, py)], fill=ink_muted, width=2)
            draw.line([(x1, py), (x1 - tick_w, py)], fill=ink_muted, width=2)
        else:
            tick_w = 9
            draw.line([(x0, py), (x0 + tick_w, py)], fill=(150, 155, 165), width=1)

    # Corner and center registration crosshairs.
    for cx_mm, cy_mm in [(18.0, 18.0), (192.0, 18.0), (18.0, 279.0), (192.0, 279.0), (105.0, 148.5)]:
        _draw_crosshair(draw, mm_to_px(cx_mm), mm_to_px(cy_mm), 34, crimson if cx_mm == 105.0 else ink_dark)

    # Title block inside header area.
    draw.text((mm_to_px(28), mm_to_px(17.5)), "HANDWRITE STUDIO — A4 PRINT CALIBRATION", fill=ink_dark, font=title_font)
    draw.text(
        (mm_to_px(28), mm_to_px(23.5)),
        "Print at 100% / Actual Size (disable Fit-to-Page). A4 = 210 x 297 mm @ 300 DPI (2480 x 3508 px).",
        fill=ink_muted,
        font=label_font,
    )

    # Vertical margin test guides with non-overlapping label alignments.
    guides = [
        (layout.margin_line_mm, f"margin {layout.margin_line_mm:.0f}mm", crimson, "left"),
        (layout.left_margin_mm, f"text {layout.left_margin_mm:.0f}mm", cobalt, "right"),
        (A4_WIDTH_MM - layout.right_margin_mm, f"right {A4_WIDTH_MM - layout.right_margin_mm:.0f}mm", cobalt, "left"),
    ]
    for guide_mm, g_label, col, side in guides:
        gx = mm_to_px(guide_mm)
        draw.line([(gx, mm_to_px(30)), (gx, mm_to_px(252))], fill=col, width=2)
        tw = draw.textlength(g_label, font=tiny_font)
        lx = (gx - tw - 8) if side == "left" else (gx + 8)
        draw.text((lx, mm_to_px(252.8)), g_label, fill=col, font=tiny_font)

    # Primary active horizontal baseline grid across full printable body zone.
    draw.text(
        (mm_to_px(layout.left_margin_mm + 2), mm_to_px(29.0)),
        f"Active Ruling: first_line={layout.first_line_mm:.1f}mm  |  pitch={layout.line_height_mm:.1f}mm",
        fill=cobalt,
        font=head_font,
    )
    y_mm = layout.first_line_mm
    line_num = 1
    while y_mm <= 246.0:
        py = mm_to_px(y_mm)
        draw.line([(mm_to_px(layout.margin_line_mm), py), (mm_to_px(A4_WIDTH_MM - layout.right_margin_mm), py)], fill=cobalt, width=2)
        draw.text((mm_to_px(layout.left_margin_mm + 2), py - 24), f"L{line_num:02d} ({y_mm:.1f} mm)", fill=cobalt, font=tiny_font)
        # Baseline sample marker ticks every 20 mm.
        for tx_mm in range(40, 191, 20):
            tx = mm_to_px(tx_mm)
            draw.line([(tx, py - 7), (tx, py + 7)], fill=(140, 168, 214), width=2)
        line_num += 1
        y_mm += layout.line_height_mm

    # Pitch comparison strips on the right edge (7 mm College / 8 mm Medium / 9 mm Wide).
    strip_x0 = mm_to_px(126)
    strip_x1 = mm_to_px(192)
    draw.rectangle([strip_x0, mm_to_px(38), strip_x1, mm_to_px(108)], fill=(250, 252, 252), outline=teal, width=2)
    draw.text((strip_x0 + 14, mm_to_px(40)), "7.0 mm Pitch Test (College)", fill=teal, font=label_font)
    for k in range(1, 9):
        py = mm_to_px(46 + k * 7.0)
        draw.line([(strip_x0 + 14, py), (strip_x1 - 14, py)], fill=teal, width=2)
        draw.text((strip_x1 - 92, py - 21), f"{46 + k * 7.0:.0f}mm", fill=teal, font=tiny_font)

    draw.rectangle([strip_x0, mm_to_px(116), strip_x1, mm_to_px(198)], fill=(254, 251, 245), outline=amber, width=2)
    draw.text((strip_x0 + 14, mm_to_px(118)), "9.0 mm Pitch Test (Wide)", fill=amber, font=label_font)
    for k in range(1, 8):
        py = mm_to_px(124 + k * 9.0)
        draw.line([(strip_x0 + 14, py), (strip_x1 - 14, py)], fill=amber, width=2)
        draw.text((strip_x1 - 92, py - 21), f"{124 + k * 9.0:.0f}mm", fill=amber, font=tiny_font)

    # Calibration instructions box at the bottom.
    box_x0, box_y0 = mm_to_px(24), mm_to_px(259)
    box_x1, box_y1 = mm_to_px(194), mm_to_px(274.5)
    draw.rectangle([box_x0, box_y0, box_x1, box_y1], fill=(247, 248, 251), outline=ink_dark, width=2)
    draw.text((box_x0 + 18, box_y0 + 14), "PRE-RULED SHEET CALIBRATION STEPS:", fill=ink_dark, font=label_font)
    draw.text(
        (box_x0 + 18, box_y0 + 48),
        "1. Hold this print over your pre-ruled sheet against a window. Measure vertical offset of L01 and spacing between lines.",
        fill=ink_muted,
        font=tiny_font,
    )
    draw.text(
        (box_x0 + 18, box_y0 + 78),
        "2. Re-run with: --paper plain (or margin_only) --first-line-mm <Y> --line-height-mm <PITCH> --margin-left-mm <X>",
        fill=ink_muted,
        font=tiny_font,
    )
    draw.text(
        (box_x0 + 18, box_y0 + 108),
        "3. Verify ruler above spans exactly 180 mm from tick 10 to tick 190 (scale check = 100.0%).",
        fill=ink_muted,
        font=tiny_font,
    )

    # Explicit 100 mm horizontal verification bar centered cleanly between L25 and L26.
    bar_y = mm_to_px(230.2)
    bar_x0 = mm_to_px(55)
    bar_x1 = mm_to_px(155)
    draw.rectangle([bar_x0, bar_y, bar_x1, bar_y + 10], fill=crimson)
    draw.text((bar_x0 + 18, bar_y - 28), "EXACT 100.0 mm SCALE CHECK BAR (measure with ruler)", fill=crimson, font=label_font)

    return img
