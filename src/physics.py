"""Glyph-level handwriting physics, ink presets, highlighter strokes, and hand-drawn primitives."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

RGB = Tuple[int, int, int]
RGBA = Tuple[int, int, int, int]


@dataclass(frozen=True)
class InkPreset:
    """Visual and pressure characteristics for a writing instrument."""

    name: str
    rgb: RGB
    base_alpha: int
    alpha_variance: int
    grain: float
    stroke_bleed: float
    bold_offset: float = 1.1


INK_PRESETS: Dict[str, InkPreset] = {
    "blue_ballpoint": InkPreset(
        name="blue_ballpoint",
        rgb=(26, 56, 138),
        base_alpha=228,
        alpha_variance=22,
        grain=0.18,
        stroke_bleed=0.22,
        bold_offset=1.1,
    ),
    "dark_gel": InkPreset(
        name="dark_gel",
        rgb=(22, 24, 30),
        base_alpha=244,
        alpha_variance=11,
        grain=0.06,
        stroke_bleed=0.14,
        bold_offset=1.25,
    ),
    "fountain_blue": InkPreset(
        name="fountain_blue",
        rgb=(18, 66, 126),
        base_alpha=214,
        alpha_variance=36,
        grain=0.09,
        stroke_bleed=0.38,
        bold_offset=1.2,
    ),
    "pencil_graphite": InkPreset(
        name="pencil_graphite",
        rgb=(58, 62, 68),
        base_alpha=212,
        alpha_variance=30,
        grain=0.42,
        stroke_bleed=0.0,
        bold_offset=1.1,
    ),
}

HIGHLIGHTER_PRESETS: Dict[str, Optional[RGBA]] = {
    "yellow": (255, 232, 58, 96),
    "pink": (255, 118, 174, 86),
    "none": None,
}

RED_HEADING_RGB: RGB = (168, 34, 44)


@dataclass(frozen=True)
class PhysicsConfig:
    """Parameters governing organic handwriting imperfections."""

    baseline_jitter_px: float = 1.5
    rotation_deg: float = 1.2
    letter_spacing_jitter_px: float = 0.55
    word_spacing_jitter: float = 0.22
    line_drift_amplitude_px: float = 1.4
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
    """Deterministic generator for handwriting jitter, drift, pressure, and hand-sketched geometry."""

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
    ) -> GlyphTransform:
        """Compute bounded baseline jitter, rotation, spacing jitter, and ink opacity."""
        cfg = self.config
        dx = self.rng.uniform(-cfg.letter_spacing_jitter_px, cfg.letter_spacing_jitter_px)
        dy_jitter = self.rng.uniform(-cfg.baseline_jitter_px, cfg.baseline_jitter_px)
        dy = dy_jitter + self.line_drift_y(x_progress, line_phase)
        angle_deg = self.rng.uniform(-cfg.rotation_deg, cfg.rotation_deg)

        pressure_wave = math.sin(line_phase + char_index * cfg.pressure_wave_freq)
        alpha_delta = pressure_wave * (ink.alpha_variance * 0.55) + self.rng.uniform(
            -ink.alpha_variance * 0.55,
            ink.alpha_variance * 0.55,
        )
        base = min(255, ink.base_alpha + (18 if emphasize else 0))
        alpha = int(max(95, min(255, round(base + alpha_delta))))
        return GlyphTransform(dx=dx, dy=dy, angle_deg=angle_deg, alpha=alpha)

    def word_gap(self, base_space_width: float) -> float:
        """Return a naturally varied space width between words."""
        factor = 1.0 + self.rng.uniform(-self.config.word_spacing_jitter, self.config.word_spacing_jitter)
        return max(base_space_width * 0.65, base_space_width * factor)

    def wobbly_polyline(
        self,
        x0: float,
        y0: float,
        x1: float,
        y1: float,
        amplitude: float = 1.0,
        segments: Optional[int] = None,
    ) -> List[Tuple[float, float]]:
        """Subdivide a straight line segment with perpendicular hand-drawn wobble."""
        dx = x1 - x0
        dy = y1 - y0
        length = math.hypot(dx, dy)
        if length < 1.0:
            return [(x0, y0), (x1, y1)]
        if segments is None:
            segments = max(2, int(length / 32.0))
        nx = -dy / length
        ny = dx / length
        phase = self.rng.uniform(0.0, math.tau)
        pts: List[Tuple[float, float]] = []
        for i in range(segments + 1):
            t = i / segments
            envelope = math.sin(t * math.pi)
            wave = math.sin(phase + t * math.pi * self.rng.uniform(1.5, 2.2)) * 0.45
            jitter = self.rng.uniform(-0.75, 0.75)
            offset = (wave + jitter) * amplitude * (0.25 + 0.75 * envelope)
            pts.append((x0 + dx * t + nx * offset, y0 + dy * t + ny * offset))
        return pts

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
        """Draw an organic solid or dashed line segment."""
        if not dashed:
            pts = self.wobbly_polyline(x0, y0, x1, y1, amplitude=amplitude, segments=segments)
            draw.line(pts, fill=color, width=max(1, width), joint="curve")
            return

        dx = x1 - x0
        dy = y1 - y0
        total = math.hypot(dx, dy)
        if total < 1.0:
            return
        ux, uy = dx / total, dy / total
        pos = 0.0
        while pos < total:
            cur_dash = dash_len * self.rng.uniform(0.84, 1.18)
            cur_gap = gap_len * self.rng.uniform(0.82, 1.22)
            end = min(total, pos + cur_dash)
            sx = x0 + ux * pos
            sy = y0 + uy * pos
            ex = x0 + ux * end
            ey = y0 + uy * end
            pts = self.wobbly_polyline(sx, sy, ex, ey, amplitude=amplitude * 0.65, segments=2)
            draw.line(pts, fill=color, width=max(1, width), joint="curve")
            pos = end + cur_gap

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
        """Draw a continuous hand-drawn wavy underline for ``##`` headings."""
        length = max(1.0, x1 - x0)
        steps = max(10, int(length / 5.0))
        phase = self.rng.uniform(0.0, math.tau)
        pts: List[Tuple[float, float]] = []
        for i in range(steps + 1):
            t = i / steps
            x = x0 + length * t
            slope = (t - 0.5) * self.rng.uniform(-0.8, 0.8) if i == 0 else 0.0
            wy = math.sin(phase + (x - x0) * math.tau / wavelength) * wave_amp
            jy = self.rng.uniform(-0.45, 0.45)
            pts.append((x, y + wy + jy + slope))
        draw.line(pts, fill=color, width=max(1, width), joint="curve")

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
        """Draw a hand-drawn double underline for ``#`` headings."""
        self.draw_hand_line(
            draw,
            x0,
            y,
            x1 + self.rng.uniform(-3.0, 5.0),
            y + self.rng.uniform(-1.5, 1.8),
            color=color,
            width=width,
            amplitude=1.25,
        )
        second_alpha = max(90, int(color[3] * 0.82))
        self.draw_hand_line(
            draw,
            x0 + self.rng.uniform(2.0, 10.0),
            y + gap,
            x1 - self.rng.uniform(0.0, 12.0),
            y + gap + self.rng.uniform(-1.4, 1.8),
            color=(color[0], color[1], color[2], second_alpha),
            width=max(1, width - 1),
            amplitude=1.1,
        )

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
        """Draw a slightly imperfect hand-sketched rectangular border."""
        if fill is not None:
            draw.rounded_rectangle([x0, y0, x1, y1], radius=6, fill=fill)
        ov = self.rng.uniform(0.5, 2.8)
        self.draw_hand_line(draw, x0 - ov, y0, x1 + ov, y0 + self.rng.uniform(-1.0, 1.0), color, width, amplitude, dashed=dashed)
        self.draw_hand_line(draw, x1, y0 - ov, x1 + self.rng.uniform(-1.0, 1.0), y1 + ov, color, width, amplitude, dashed=dashed)
        self.draw_hand_line(draw, x1 + ov, y1, x0 - ov, y1 + self.rng.uniform(-1.0, 1.0), color, width, amplitude, dashed=dashed)
        self.draw_hand_line(draw, x0, y1 + ov, x0 + self.rng.uniform(-1.0, 1.0), y0 - ov, color, width, amplitude, dashed=dashed)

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
        """Draw a slightly imperfect hand-looped circle/ellipse around a number or bullet."""
        start_angle = self.rng.uniform(-0.4, 0.4)
        sweep = math.tau + self.rng.uniform(-0.08, 0.25)
        steps = 22
        pts: List[Tuple[float, float]] = []
        wobble_phase = self.rng.uniform(0.0, math.tau)
        for i in range(steps + 1):
            t = i / steps
            ang = start_angle + t * sweep
            r_mod = 1.0 + 0.055 * math.sin(wobble_phase + ang * 2.0) + self.rng.uniform(-0.025, 0.025)
            # Slight spiral tail if sweep slightly exceeds full turn.
            spiral = (t - 0.85) * 0.08 if t > 0.85 else 0.0
            pts.append((cx + math.cos(ang) * rx * (r_mod + spiral), cy + math.sin(ang) * ry * (r_mod + spiral)))
        draw.line(pts, fill=color, width=max(1, width), joint="curve")

    def draw_hand_star(
        self,
        draw: ImageDraw.ImageDraw,
        cx: float,
        cy: float,
        radius: float,
        color: RGBA,
        width: int = 2,
    ) -> None:
        """Draw a hand-sketched five-point star for ``> Important:`` callouts."""
        order = [0, 2, 4, 1, 3, 0]
        base_angle = -math.pi / 2 + self.rng.uniform(-0.1, 0.1)
        verts: List[Tuple[float, float]] = []
        for i in range(5):
            a = base_angle + i * (math.tau / 5.0)
            r = radius * self.rng.uniform(0.9, 1.12)
            verts.append((cx + math.cos(a) * r, cy + math.sin(a) * r))
        for a_idx, b_idx in zip(order, order[1:]):
            p0, p1 = verts[a_idx], verts[b_idx]
            self.draw_hand_line(draw, p0[0], p0[1], p1[0], p1[1], color=color, width=width, amplitude=0.5, segments=2)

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
        """Draw a left-margin hand-drawn bracket ``[`` for ``> Note:`` callouts."""
        self.draw_hand_line(draw, x + lip, y0, x, y0 + self.rng.uniform(-0.8, 0.8), color=color, width=width, amplitude=0.6, segments=2)
        self.draw_hand_line(draw, x, y0, x + self.rng.uniform(-1.5, 1.5), y1, color=color, width=width, amplitude=1.1)
        self.draw_hand_line(draw, x, y1, x + lip, y1 + self.rng.uniform(-0.8, 0.8), color=color, width=width, amplitude=0.6, segments=2)

    def draw_highlighter_stroke(
        self,
        overlay: Image.Image,
        x0: float,
        y0: float,
        x1: float,
        y1: float,
        color: RGBA,
    ) -> None:
        """Paint a translucent hand-drawn highlighter marker pass onto an RGBA overlay."""
        if x1 <= x0 or y1 <= y0:
            return
        draw = ImageDraw.Draw(overlay, "RGBA")
        pad_l = self.rng.uniform(4.0, 9.0)
        pad_r = self.rng.uniform(5.0, 11.0)
        sx0 = max(0.0, x0 - pad_l)
        sx1 = min(float(overlay.width - 1), x1 + pad_r)
        skew_top = self.rng.uniform(2.0, 6.0)
        slant = self.rng.uniform(-1.6, 1.6)

        steps = max(4, int((sx1 - sx0) / 48.0))
        top_edge: List[Tuple[float, float]] = []
        bot_edge: List[Tuple[float, float]] = []
        phase_t = self.rng.uniform(0.0, math.tau)
        phase_b = self.rng.uniform(0.0, math.tau)
        for i in range(steps + 1):
            t = i / steps
            x_base = sx0 + (sx1 - sx0) * t
            drift = (t - 0.5) * slant
            top_wob = math.sin(phase_t + t * math.pi * 2.1) * 1.4 + self.rng.uniform(-0.8, 0.8)
            bot_wob = math.sin(phase_b + t * math.pi * 2.3) * 1.6 + self.rng.uniform(-0.8, 0.8)
            top_edge.append((x_base + skew_top, y0 + drift + top_wob))
            bot_edge.append((x_base, y1 + drift + bot_wob))

        poly = top_edge + list(reversed(bot_edge))
        body_color = (color[0], color[1], color[2], color[3])
        draw.polygon(poly, fill=body_color)

        # Slightly darker pooling where the chisel tip touches down and lifts off.
        pool_alpha = min(145, int(color[3] * 0.45))
        pool_color = (color[0], max(0, color[1] - 18), max(0, color[2] - 18), pool_alpha)
        cap_w = min(10.0, (sx1 - sx0) * 0.25)
        draw.polygon(
            [
                (sx0 + skew_top, y0),
                (sx0 + skew_top + cap_w, y0 + 0.5),
                (sx0 + cap_w * 0.85, y1 - 0.5),
                (sx0, y1),
            ],
            fill=pool_color,
        )
        draw.polygon(
            [
                (sx1 + skew_top - cap_w, y0 + 0.5),
                (sx1 + skew_top, y0),
                (sx1, y1),
                (sx1 - cap_w * 0.85, y1 - 0.5),
            ],
            fill=pool_color,
        )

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
        """Render a single glyph as an RGBA bitmap with rotation, emphasis, and ink texture.

        Returns ``(image, anchor_x, anchor_y)`` where ``(anchor_x, anchor_y)`` is the
        baseline origin inside the returned image.
        """
        rgb = rgb_override if rgb_override is not None else ink.rgb
        bbox = font.getbbox(char, anchor="ls")
        if bbox is None:
            empty = Image.new("RGBA", (1, 1), (0, 0, 0, 0))
            return empty, 0, 0

        pad = 10
        left, top, right, bottom = bbox
        gw = max(1, (right - left) + pad * 2)
        gh = max(1, (bottom - top) + pad * 2)
        origin_x = pad - left
        origin_y = pad - top

        mask = Image.new("L", (gw, gh), 0)
        mask_draw = ImageDraw.Draw(mask)
        mask_draw.text((origin_x, origin_y), char, fill=255, font=font, anchor="ls")

        if bold:
            shift = max(1, int(round(ink.bold_offset)))
            bmask1 = Image.new("L", (gw, gh), 0)
            ImageDraw.Draw(bmask1).text((origin_x + shift, origin_y), char, fill=245, font=font, anchor="ls")
            mask = ImageChops.lighter(mask, bmask1)
            bmask2 = Image.new("L", (gw, gh), 0)
            ImageDraw.Draw(bmask2).text((origin_x, origin_y + 1), char, fill=175, font=font, anchor="ls")
            mask = ImageChops.lighter(mask, bmask2)

        if italic:
            shear = 0.21
            new_w = gw + int(math.ceil(gh * shear))
            mask = mask.transform(
                (new_w, gh),
                Image.Transform.AFFINE,
                (1.0, shear, -gh * shear * 0.5, 0.0, 1.0, 0.0),
                resample=Image.Resampling.BICUBIC,
            )
            origin_x = int(round(origin_x + (gh * shear * 0.5) - (origin_y * shear)))
            gw = new_w

        # Apply subtle graphite/ballpoint micro-texture for realism.
        if ink.grain > 0.01:
            pixels = mask.load()
            if pixels is not None:
                # Sample only non-empty bounding pixels quickly.
                grain_strength = ink.grain
                # Sparse deterministic dropout/variation using Python RNG on stride-1 for pencil or stride-2 otherwise.
                step = 1 if grain_strength >= 0.35 else 2
                for py in range(0, gh, step):
                    for px in range(0, gw, step):
                        val = pixels[px, py]
                        if val > 24:
                            factor = 1.0 - self.rng.uniform(0.0, grain_strength * 0.55)
                            pixels[px, py] = int(val * factor)

        if ink.stroke_bleed > 0.05:
            bleed = mask.filter(ImageFilter.GaussianBlur(radius=0.55))
            # Composite crisp stroke slightly over subtle edge bleed.
            combined = Image.eval(bleed, lambda p: int(p * ink.stroke_bleed))
            mask = Image.composite(mask, combined, mask)

        # Rotate around glyph center while tracking baseline anchor displacement.
        if abs(angle_deg) > 0.02:
            cx = gw / 2.0
            cy = gh / 2.0
            rotated_mask = mask.rotate(
                angle_deg,
                resample=Image.Resampling.BICUBIC,
                expand=True,
                fillcolor=0,
            )
            rw, rh = rotated_mask.size
            rad = -math.radians(angle_deg)
            ox = origin_x - cx
            oy = origin_y - cy
            rot_ox = ox * math.cos(rad) - oy * math.sin(rad) + rw / 2.0
            rot_oy = ox * math.sin(rad) + oy * math.cos(rad) + rh / 2.0
            mask = rotated_mask
            origin_x = int(round(rot_ox))
            origin_y = int(round(rot_oy))

        if alpha < 255:
            scale = alpha / 255.0
            mask = mask.point(lambda p: int(p * scale))

        glyph_img = Image.new("RGBA", mask.size, (rgb[0], rgb[1], rgb[2], 0))
        glyph_img.putalpha(mask)
        return glyph_img, origin_x, origin_y
