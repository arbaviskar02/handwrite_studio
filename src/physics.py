"""Glyph-level handwriting physics delegating ink/annotation drawing to ``src.effects``."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import List, Optional, Tuple

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from .effects import (
    HIGHLIGHTER_PRESETS,
    INK_PRESETS,
    RED_HEADING_RGB,
    RGBA,
    RGB,
    InkPreset,
    draw_chisel_highlighter_stroke,
    draw_double_underline as _draw_double_underline,
    draw_hand_box as _draw_hand_box,
    draw_hand_bracket as _draw_hand_bracket,
    draw_hand_circle as _draw_hand_circle,
    draw_hand_line as _draw_hand_line,
    draw_hand_star as _draw_hand_star,
    draw_wavy_underline as _draw_wavy_underline,
    draw_wobbly_underline as _draw_wobbly_underline,
    wobbly_polyline as _wobbly_polyline,
)


@dataclass(frozen=True)
class PhysicsConfig:
    """Parameters governing subtle organic handwriting imperfections."""

    baseline_jitter_px: float = 1.5
    rotation_deg: float = 1.2
    letter_spacing_jitter_px: float = 0.55
    word_spacing_jitter: float = 0.22
    line_drift_amplitude_px: float = 1.4
    line_slant_drift_deg: float = 0.14
    margin_wave_amplitude_px: float = 4.2
    margin_wave_period_lines: float = 15.0
    pressure_wave_freq: float = 0.16


@dataclass(frozen=True)
class GlyphTransform:
    """Per-glyph spatial and opacity perturbation."""

    dx: float
    dy: float
    angle_deg: float
    alpha: int


class HandwritingPhysics:
    """Deterministic generator for micro jitter, line slant drift, pressure, and hand-sketched geometry."""

    def __init__(self, seed: Optional[int] = None, config: Optional[PhysicsConfig] = None) -> None:
        self.seed = seed
        self.config = config or PhysicsConfig()
        self.rng = random.Random(seed)
        self._page_margin_phase = self.rng.uniform(0.0, math.tau)
        self._page_margin_freq_jitter = self.rng.uniform(0.88, 1.14)

    def reset_page(self) -> None:
        """Advance organic margin-wave phase cleanly for a new page."""
        self._page_margin_phase = self.rng.uniform(0.0, math.tau)
        self._page_margin_freq_jitter = self.rng.uniform(0.88, 1.14)

    def line_left_offset(self, line_index: int) -> float:
        """Return horizontal left-margin drift in pixels for a line index."""
        cfg = self.config
        period = max(4.0, cfg.margin_wave_period_lines * self._page_margin_freq_jitter)
        wave = math.sin(self._page_margin_phase + (math.tau * line_index / period))
        micro = self.rng.uniform(-0.22, 0.22)
        raw = (wave * 0.78 + micro) * cfg.margin_wave_amplitude_px
        return max(-cfg.margin_wave_amplitude_px, min(cfg.margin_wave_amplitude_px, raw))

    def new_line_phase(self) -> float:
        """Return a random phase offset for subtle vertical baseline drift across a line."""
        return self.rng.uniform(0.0, math.tau)

    def new_line_slant_deg(self) -> float:
        """Return an optional subtle line-level slope angle in degrees."""
        amp = self.config.line_slant_drift_deg
        if amp <= 0.0:
            return 0.0
        return self.rng.uniform(-amp, amp)

    def line_drift_y(self, x_progress: float, line_phase: float) -> float:
        """Return slow vertical drift across a line where ``x_progress`` is in [0, 1]."""
        p = max(0.0, min(1.0, x_progress))
        drift = math.sin(line_phase + p * math.pi * 1.4) * 0.65 + (p - 0.5) * 0.45
        return drift * self.config.line_drift_amplitude_px

    def glyph_transform(
        self,
        ink: InkPreset,
        char_index: int,
        x_progress: float,
        line_phase: float,
        emphasize: bool = False,
        line_slant_deg: float = 0.0,
        code_mode: bool = False,
    ) -> GlyphTransform:
        """Compute bounded baseline jitter, rotation, spacing jitter, and ink opacity.

        When ``code_mode`` is True, jitter and slant drift are heavily dialed back so
        JSP/Java syntax and punctuation remain crisp and easy to read.
        """
        cfg = self.config
        scale = 0.14 if code_mode else 1.0
        dx = self.rng.uniform(-cfg.letter_spacing_jitter_px, cfg.letter_spacing_jitter_px) * scale
        dy_jitter = self.rng.uniform(-cfg.baseline_jitter_px, cfg.baseline_jitter_px) * scale
        drift = 0.0 if code_mode else self.line_drift_y(x_progress, line_phase)
        slant_dy = 0.0 if code_mode else math.tan(math.radians(line_slant_deg)) * (x_progress - 0.5) * 420.0
        dy = dy_jitter + drift + slant_dy
        angle_deg = self.rng.uniform(-cfg.rotation_deg, cfg.rotation_deg) * (0.18 if code_mode else 1.0)

        pressure_wave = math.sin(line_phase + char_index * cfg.pressure_wave_freq)
        var = ink.alpha_variance * (0.35 if code_mode else 1.0)
        alpha_delta = pressure_wave * (var * 0.55) + self.rng.uniform(-var * 0.55, var * 0.55)
        base = min(255, ink.base_alpha + (18 if emphasize else 0))
        alpha = int(max(95, min(255, round(base + alpha_delta))))
        return GlyphTransform(dx=dx, dy=dy, angle_deg=angle_deg, alpha=alpha)

    def word_gap(self, base_space_width: float) -> float:
        """Return a naturally varied space width between words."""
        factor = 1.0 + self.rng.uniform(-self.config.word_spacing_jitter, self.config.word_spacing_jitter)
        return max(base_space_width * 0.65, base_space_width * factor)

    # Hand-drawn primitive wrappers (delegating to src.effects)
    def wobbly_polyline(
        self,
        x0: float,
        y0: float,
        x1: float,
        y1: float,
        amplitude: float = 1.0,
        segments: Optional[int] = None,
    ) -> List[Tuple[float, float]]:
        return _wobbly_polyline(self.rng, x0, y0, x1, y1, amplitude=amplitude, segments=segments)

    def draw_hand_line(
        self,
        draw: ImageDraw.ImageDraw,
        x0: float,
        y0: float,
        x1: float,
        y1: float,
        color: RGBA,
        width: int = 2,
        amplitude: float = 0.9,
        segments: Optional[int] = None,
        dashed: bool = False,
        dash_len: float = 16.0,
        gap_len: float = 10.0,
    ) -> None:
        _draw_hand_line(self.rng, draw, x0, y0, x1, y1, color, width, amplitude, segments, dashed, dash_len, gap_len)

    def draw_wobbly_underline(
        self,
        draw: ImageDraw.ImageDraw,
        x0: float,
        x1: float,
        y: float,
        color: RGBA,
        width: int = 3,
        amplitude: float = 1.65,
    ) -> None:
        _draw_wobbly_underline(self.rng, draw, x0, x1, y, color, width=width, amplitude=amplitude)

    def draw_wavy_underline(
        self,
        draw: ImageDraw.ImageDraw,
        x0: float,
        x1: float,
        y: float,
        color: RGBA,
        width: int = 3,
        wave_amp: float = 3.0,
        wavelength: float = 22.0,
    ) -> None:
        _draw_wavy_underline(self.rng, draw, x0, x1, y, color, width=width, wave_amp=wave_amp, wavelength=wavelength)

    def draw_double_underline(
        self,
        draw: ImageDraw.ImageDraw,
        x0: float,
        x1: float,
        y: float,
        color: RGBA,
        width: int = 3,
        gap: float = 7.0,
    ) -> None:
        _draw_double_underline(self.rng, draw, x0, x1, y, color, width=width, gap=gap)

    def draw_hand_box(
        self,
        draw: ImageDraw.ImageDraw,
        x0: float,
        y0: float,
        x1: float,
        y1: float,
        color: RGBA,
        width: int = 2,
        dashed: bool = False,
        fill: Optional[RGBA] = None,
        amplitude: float = 1.0,
    ) -> None:
        _draw_hand_box(self.rng, draw, x0, y0, x1, y1, color, width, dashed, fill, amplitude)

    def draw_hand_circle(
        self,
        draw: ImageDraw.ImageDraw,
        cx: float,
        cy: float,
        rx: float,
        ry: float,
        color: RGBA,
        width: int = 2,
    ) -> None:
        _draw_hand_circle(self.rng, draw, cx, cy, rx, ry, color, width=width)

    def draw_hand_star(
        self,
        draw: ImageDraw.ImageDraw,
        cx: float,
        cy: float,
        radius: float,
        color: RGBA,
        width: int = 2,
    ) -> None:
        _draw_hand_star(self.rng, draw, cx, cy, radius, color, width=width)

    def draw_hand_bracket(
        self,
        draw: ImageDraw.ImageDraw,
        x: float,
        y0: float,
        y1: float,
        color: RGBA,
        width: int = 3,
        lip: float = 12.0,
    ) -> None:
        _draw_hand_bracket(self.rng, draw, x, y0, y1, color, width=width, lip=lip)

    def draw_highlighter_stroke(
        self,
        overlay_white_rgb: Image.Image,
        x0: float,
        y0: float,
        x1: float,
        y1: float,
        color: RGBA,
    ) -> None:
        draw_chisel_highlighter_stroke(self.rng, overlay_white_rgb, x0, y0, x1, y1, color)

    def render_glyph(
        self,
        char: str,
        font: ImageFont.FreeTypeFont,
        ink: InkPreset,
        angle_deg: float,
        alpha: int,
        rgb_override: Optional[RGB] = None,
        bold: bool = False,
        italic: bool = False,
    ) -> Tuple[Image.Image, int, int]:
        """Render a single glyph as an RGBA bitmap with rotation, emphasis, and ink texture."""
        rgb = rgb_override if rgb_override is not None else ink.rgb
        bbox = font.getbbox(char, anchor="ls")
        if bbox is None:
            return Image.new("RGBA", (1, 1), (0, 0, 0, 0)), 0, 0

        pad = 10
        left, top, right, bottom = bbox
        gw = max(1, (right - left) + pad * 2)
        gh = max(1, (bottom - top) + pad * 2)
        origin_x = pad - left
        origin_y = pad - top

        mask = Image.new("L", (gw, gh), 0)
        ImageDraw.Draw(mask).text((origin_x, origin_y), char, fill=255, font=font, anchor="ls")

        if bold:
            shift = max(1, int(round(ink.bold_offset)))
            bmask1 = Image.new("L", (gw, gh), 0)
            ImageDraw.Draw(bmask1).text((origin_x + shift, origin_y), char, fill=245, font=font, anchor="ls")
            prev = mask
            mask = ImageChops.lighter(prev, bmask1)
            prev.close()
            bmask1.close()
            bmask2 = Image.new("L", (gw, gh), 0)
            ImageDraw.Draw(bmask2).text((origin_x, origin_y + 1), char, fill=175, font=font, anchor="ls")
            prev = mask
            mask = ImageChops.lighter(prev, bmask2)
            prev.close()
            bmask2.close()

        if italic:
            shear = 0.21
            new_w = gw + int(math.ceil(gh * shear))
            prev = mask
            mask = prev.transform(
                (new_w, gh),
                Image.Transform.AFFINE,
                (1.0, shear, -gh * shear * 0.5, 0.0, 1.0, 0.0),
                resample=Image.Resampling.BICUBIC,
            )
            prev.close()
            origin_x = int(round(origin_x + (gh * shear * 0.5) - (origin_y * shear)))
            gw = new_w

        if ink.grain > 0.01:
            pixels = mask.load()
            if pixels is not None:
                grain_strength = ink.grain
                step = 1 if grain_strength >= 0.35 else 2
                for py in range(0, gh, step):
                    for px in range(0, gw, step):
                        val = pixels[px, py]
                        if val > 24:
                            factor = 1.0 - self.rng.uniform(0.0, grain_strength * 0.55)
                            pixels[px, py] = int(val * factor)

        if ink.stroke_bleed > 0.05:
            bleed = mask.filter(ImageFilter.GaussianBlur(radius=0.55))
            combined = Image.eval(bleed, lambda p: int(p * ink.stroke_bleed))
            bleed.close()
            prev = mask
            mask = Image.composite(prev, combined, prev)
            prev.close()
            combined.close()

        if abs(angle_deg) > 0.02:
            cx, cy = gw / 2.0, gh / 2.0
            rotated_mask = mask.rotate(angle_deg, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=0)
            mask.close()
            rw, rh = rotated_mask.size
            rad = -math.radians(angle_deg)
            ox, oy = origin_x - cx, origin_y - cy
            origin_x = int(round(ox * math.cos(rad) - oy * math.sin(rad) + rw / 2.0))
            origin_y = int(round(ox * math.sin(rad) + oy * math.cos(rad) + rh / 2.0))
            mask = rotated_mask

        if alpha < 255:
            scale = alpha / 255.0
            prev = mask
            mask = prev.point(lambda p: int(p * scale))
            prev.close()

        glyph_img = Image.new("RGBA", mask.size, (rgb[0], rgb[1], rgb[2], 0))
        glyph_img.putalpha(mask)
        mask.close()
        return glyph_img, origin_x, origin_y


__all__ = [
    "GlyphTransform",
    "HIGHLIGHTER_PRESETS",
    "HandwritingPhysics",
    "INK_PRESETS",
    "InkPreset",
    "PhysicsConfig",
    "RED_HEADING_RGB",
    "RGBA",
    "RGB",
]
