"""Realism & annotation engine: ink presets, mildliner highlighters, hand-drawn annotations, and scan shader."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageChops, ImageDraw, ImageFilter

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
    # Primary v2 presets (preserving exact dark_gel characteristics)
    "dark_gel": InkPreset(
        name="dark_gel",
        rgb=(22, 24, 30),
        base_alpha=244,
        alpha_variance=11,
        grain=0.06,
        stroke_bleed=0.14,
        bold_offset=1.25,
    ),
    "blue_ballpoint": InkPreset(
        name="blue_ballpoint",
        rgb=(26, 56, 138),
        base_alpha=228,
        alpha_variance=22,
        grain=0.18,
        stroke_bleed=0.22,
        bold_offset=1.1,
    ),
    "black_fine": InkPreset(
        name="black_fine",
        rgb=(16, 17, 20),
        base_alpha=248,
        alpha_variance=8,
        grain=0.04,
        stroke_bleed=0.06,
        bold_offset=0.95,
    ),
    "red_margin": InkPreset(
        name="red_margin",
        rgb=(174, 36, 44),
        base_alpha=232,
        alpha_variance=18,
        grain=0.12,
        stroke_bleed=0.16,
        bold_offset=1.15,
    ),
    # Backward-compatible v1 presets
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
    "yellow_pastel": (255, 238, 108, 168),
    "green_mint": (146, 236, 174, 158),
    "pink_soft": (255, 168, 204, 158),
    "blue_sky": (148, 212, 255, 156),
    "orange_warn": (255, 190, 118, 162),
    "none": None,
}

HIGHLIGHTER_ALIASES: Dict[str, str] = {
    "yellow": "yellow_pastel",
    "green": "green_mint",
    "mint": "green_mint",
    "pink": "pink_soft",
    "blue": "blue_sky",
    "sky": "blue_sky",
    "orange": "orange_warn",
    "warn": "orange_warn",
    "amber": "orange_warn",
}

ALL_HIGHLIGHTER_NAMES: Tuple[str, ...] = tuple(sorted(set(HIGHLIGHTER_PRESETS) | set(HIGHLIGHTER_ALIASES)))

RED_HEADING_RGB: RGB = (168, 34, 44)


def resolve_highlighter_name(name: Optional[str]) -> str:
    """Resolve short inline tags like ``green`` or ``yellow`` to canonical preset names."""
    if not name:
        return "none"
    key = name.strip().lower()
    if key in HIGHLIGHTER_PRESETS:
        return key
    return HIGHLIGHTER_ALIASES.get(key, "yellow_pastel")


def resolve_highlighter_color(name: Optional[str]) -> Optional[RGBA]:
    """Return RGBA preset tuple for a highlighter name or alias."""
    canonical = resolve_highlighter_name(name)
    return HIGHLIGHTER_PRESETS.get(canonical)


def wobbly_polyline(
    rng: random.Random,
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
    phase = rng.uniform(0.0, math.tau)
    pts: List[Tuple[float, float]] = []
    for i in range(segments + 1):
        t = i / segments
        envelope = math.sin(t * math.pi)
        wave = math.sin(phase + t * math.pi * rng.uniform(1.5, 2.2)) * 0.45
        jitter = rng.uniform(-0.75, 0.75)
        offset = (wave + jitter) * amplitude * (0.25 + 0.75 * envelope)
        pts.append((x0 + dx * t + nx * offset, y0 + dy * t + ny * offset))
    return pts


def draw_hand_line(
    rng: random.Random,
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
    """Draw an organic solid or dashed ink line segment."""
    if not dashed:
        pts = wobbly_polyline(rng, x0, y0, x1, y1, amplitude=amplitude, segments=segments)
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
        cur_dash = dash_len * rng.uniform(0.84, 1.18)
        cur_gap = gap_len * rng.uniform(0.82, 1.22)
        end = min(total, pos + cur_dash)
        sx, sy = x0 + ux * pos, y0 + uy * pos
        ex, ey = x0 + ux * end, y0 + uy * end
        pts = wobbly_polyline(rng, sx, sy, ex, ey, amplitude=amplitude * 0.65, segments=2)
        draw.line(pts, fill=color, width=max(1, width), joint="curve")
        pos = end + cur_gap


def draw_wobbly_underline(
    rng: random.Random,
    draw: ImageDraw.ImageDraw,
    x0: float,
    x1: float,
    y: float,
    color: RGBA,
    width: int = 3,
    amplitude: float = 1.65,
) -> None:
    """Draw a subtle hand-drawn wobbly underline beneath ``<u>`` or ``__text__``."""
    length = max(1.0, x1 - x0)
    segments = max(4, int(length / 26.0))
    dy_end = rng.uniform(-1.0, 1.2)
    draw_hand_line(
        rng,
        draw,
        x0 - rng.uniform(0.0, 3.0),
        y + rng.uniform(-0.8, 0.8),
        x1 + rng.uniform(1.0, 4.0),
        y + dy_end,
        color=color,
        width=width,
        amplitude=amplitude,
        segments=segments,
    )


def draw_wavy_underline(
    rng: random.Random,
    draw: ImageDraw.ImageDraw,
    x0: float,
    x1: float,
    y: float,
    color: RGBA,
    width: int = 3,
    wave_amp: float = 3.2,
    wavelength: float = 22.0,
) -> None:
    """Draw a continuous hand-drawn wavy underline for ``##`` headings."""
    length = max(1.0, x1 - x0)
    steps = max(10, int(length / 5.0))
    phase = rng.uniform(0.0, math.tau)
    pts: List[Tuple[float, float]] = []
    for i in range(steps + 1):
        t = i / steps
        x = x0 + length * t
        wy = math.sin(phase + (x - x0) * math.tau / wavelength) * wave_amp
        jy = rng.uniform(-0.45, 0.45)
        pts.append((x, y + wy + jy))
    draw.line(pts, fill=color, width=max(1, width), joint="curve")


def draw_double_underline(
    rng: random.Random,
    draw: ImageDraw.ImageDraw,
    x0: float,
    x1: float,
    y: float,
    color: RGBA,
    width: int = 3,
    gap: float = 7.0,
) -> None:
    """Draw a hand-drawn double underline for ``#`` headings."""
    draw_hand_line(
        rng,
        draw,
        x0,
        y,
        x1 + rng.uniform(-3.0, 5.0),
        y + rng.uniform(-1.5, 1.8),
        color=color,
        width=width,
        amplitude=1.25,
    )
    second_alpha = max(90, int(color[3] * 0.82))
    draw_hand_line(
        rng,
        draw,
        x0 + rng.uniform(2.0, 10.0),
        y + gap,
        x1 - rng.uniform(0.0, 12.0),
        y + gap + rng.uniform(-1.4, 1.8),
        color=(color[0], color[1], color[2], second_alpha),
        width=max(1, width - 1),
        amplitude=1.1,
    )


def draw_hand_box(
    rng: random.Random,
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
    ov = rng.uniform(0.5, 2.8)
    draw_hand_line(rng, draw, x0 - ov, y0, x1 + ov, y0 + rng.uniform(-1.0, 1.0), color, width, amplitude, dashed=dashed)
    draw_hand_line(rng, draw, x1, y0 - ov, x1 + rng.uniform(-1.0, 1.0), y1 + ov, color, width, amplitude, dashed=dashed)
    draw_hand_line(rng, draw, x1 + ov, y1, x0 - ov, y1 + rng.uniform(-1.0, 1.0), color, width, amplitude, dashed=dashed)
    draw_hand_line(rng, draw, x0, y1 + ov, x0 + rng.uniform(-1.0, 1.0), y0 - ov, color, width, amplitude, dashed=dashed)


def draw_hand_circle(
    rng: random.Random,
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    rx: float,
    ry: float,
    color: RGBA,
    width: int = 2,
) -> None:
    """Draw an organic hand-looped ellipse (used for circled numbers ①–⑧ and key terms)."""
    start_angle = rng.uniform(-0.4, 0.4)
    sweep = math.tau + rng.uniform(0.02, 0.34)
    steps = 28
    pts: List[Tuple[float, float]] = []
    wobble_phase = rng.uniform(0.0, math.tau)
    for i in range(steps + 1):
        t = i / steps
        ang = start_angle + t * sweep
        r_mod = 1.0 + 0.05 * math.sin(wobble_phase + ang * 2.0) + rng.uniform(-0.022, 0.022)
        spiral = (t - 0.84) * 0.075 if t > 0.84 else 0.0
        pts.append((cx + math.cos(ang) * rx * (r_mod + spiral), cy + math.sin(ang) * ry * (r_mod + spiral)))
    draw.line(pts, fill=color, width=max(1, width), joint="curve")


def draw_hand_star(
    rng: random.Random,
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    radius: float,
    color: RGBA,
    width: int = 2,
) -> None:
    """Draw a hand-sketched five-point star for ``> Important:`` callouts."""
    order = [0, 2, 4, 1, 3, 0]
    base_angle = -math.pi / 2 + rng.uniform(-0.1, 0.1)
    verts: List[Tuple[float, float]] = []
    for i in range(5):
        a = base_angle + i * (math.tau / 5.0)
        r = radius * rng.uniform(0.9, 1.12)
        verts.append((cx + math.cos(a) * r, cy + math.sin(a) * r))
    for a_idx, b_idx in zip(order, order[1:]):
        p0, p1 = verts[a_idx], verts[b_idx]
        draw_hand_line(rng, draw, p0[0], p0[1], p1[0], p1[1], color=color, width=width, amplitude=0.5, segments=2)


def draw_hand_bracket(
    rng: random.Random,
    draw: ImageDraw.ImageDraw,
    x: float,
    y0: float,
    y1: float,
    color: RGBA,
    width: int = 3,
    lip: float = 12.0,
) -> None:
    """Draw a left-margin hand-drawn bracket ``[`` or vertical bar for blockquotes/callouts."""
    draw_hand_line(rng, draw, x + lip, y0, x, y0 + rng.uniform(-0.8, 0.8), color=color, width=width, amplitude=0.6, segments=2)
    draw_hand_line(rng, draw, x, y0, x + rng.uniform(-1.5, 1.5), y1, color=color, width=width, amplitude=1.1)
    draw_hand_line(rng, draw, x, y1, x + lip, y1 + rng.uniform(-0.8, 0.8), color=color, width=width, amplitude=0.6, segments=2)


def draw_chisel_highlighter_stroke(
    rng: random.Random,
    overlay_white_rgb: Image.Image,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    color: RGBA,
) -> None:
    """Paint a feathered chisel-tip marker stroke onto a white RGB multiply layer.

    Using a white multiply layer (composited via ``ImageChops.multiply`` onto the
    paper before ink is drawn) preserves paper ruling lines cleanly and yields rich,
    translucent mildliner shading with organic feathered start/end caps.
    """
    if x1 <= x0 or y1 <= y0:
        return

    pad_l = rng.uniform(8.0, 14.0)
    pad_r = rng.uniform(9.0, 16.0)
    pad_v = 8.0
    sx0 = max(0, int(math.floor(x0 - pad_l)))
    sy0 = max(0, int(math.floor(y0 - pad_v)))
    sx1 = min(overlay_white_rgb.width, int(math.ceil(x1 + pad_r)))
    sy1 = min(overlay_white_rgb.height, int(math.ceil(y1 + pad_v)))
    pw = sx1 - sx0
    ph = sy1 - sy0
    if pw <= 4 or ph <= 4:
        return

    # Local alpha mask (0..255) for uneven chisel-tip body + tapered feathered edges.
    mask = Image.new("L", (pw, ph), 0)
    m_draw = ImageDraw.Draw(mask)

    local_y0 = (y0 - sy0)
    local_y1 = (y1 - sy0)
    mid_skew = rng.uniform(2.5, 6.5)
    slant = rng.uniform(-1.5, 1.5)
    steps = max(5, int(pw / 38.0))
    phase_t = rng.uniform(0.0, math.tau)
    phase_b = rng.uniform(0.0, math.tau)

    left_in = rng.uniform(3.0, 6.0)
    right_in = pw - rng.uniform(3.0, 7.0)
    span = max(1.0, right_in - left_in)

    top_pts: List[Tuple[float, float]] = []
    bot_pts: List[Tuple[float, float]] = []
    for i in range(steps + 1):
        t = i / steps
        xb = left_in + span * t
        drift = (t - 0.5) * slant
        # Slightly taper thickness near start and lift-off.
        end_taper = min(1.0, min(t, 1.0 - t) / 0.08)
        taper_px = (1.0 - end_taper) * 2.2
        top_wob = math.sin(phase_t + t * math.pi * 2.1) * 1.35 + rng.uniform(-0.85, 0.85)
        bot_wob = math.sin(phase_b + t * math.pi * 2.4) * 1.55 + rng.uniform(-0.85, 0.85)
        top_pts.append((xb + mid_skew, local_y0 + drift + top_wob + taper_px))
        bot_pts.append((xb, local_y1 + drift + bot_wob - taper_px))

    m_draw.polygon(top_pts + list(reversed(bot_pts)), fill=int(color[3] * 0.92))

    # Subtle feathered ink-pool streaks along the chisel edges and entry/exit caps.
    edge_h = max(3, int((local_y1 - local_y0) * 0.18))
    m_draw.line(top_pts, fill=min(255, int(color[3] * 1.06)), width=edge_h)
    cap_w = min(14.0, span * 0.18)
    m_draw.polygon(
        [
            (left_in + mid_skew, local_y0 + 1),
            (left_in + mid_skew + cap_w, local_y0 + 1),
            (left_in + cap_w * 0.85, local_y1 - 1),
            (left_in, local_y1 - 1),
        ],
        fill=min(255, int(color[3] * 1.12)),
    )
    m_draw.polygon(
        [
            (right_in + mid_skew - cap_w, local_y0 + 1),
            (right_in + mid_skew, local_y0 + 1),
            (right_in, local_y1 - 1),
            (right_in - cap_w * 0.85, local_y1 - 1),
        ],
        fill=min(255, int(color[3] * 1.08)),
    )

    # Slight horizontal feathering blur at stroke boundaries.
    raw_mask = mask
    mask = raw_mask.filter(ImageFilter.GaussianBlur(radius=1.6))
    raw_mask.close()

    # Compute white-relative multiply tint patch so repeated strokes blend realistically.
    r, g, b = color[0], color[1], color[2]
    # Scale RGB smoothly toward white based on feathered mask opacity.
    tint_patch = Image.new("RGB", (pw, ph), (r, g, b))
    white_patch = Image.new("RGB", (pw, ph), (255, 255, 255))
    blended = Image.composite(tint_patch, white_patch, mask)
    tint_patch.close()
    white_patch.close()
    mask.close()

    existing = overlay_white_rgb.crop((sx0, sy0, sx1, sy1))
    multiplied = ImageChops.multiply(existing, blended)
    existing.close()
    blended.close()
    overlay_white_rgb.paste(multiplied, (sx0, sy0))
    multiplied.close()


MAX_SCAN_DIM_PX = 4500
MAX_SCAN_PIXELS = 14_000_000


def apply_scan_shader(page: Image.Image, seed: Optional[int] = None) -> Image.Image:
    """Apply subtle notebook scan shader: grain, vignette/edge shadow, 0.2–0.5° skew, and contrast compression."""
    w, h = page.size
    if w <= 0 or h <= 0:
        raise ValueError(f"Scan shader received invalid image dimensions: {w}x{h}")
    if w > MAX_SCAN_DIM_PX or h > MAX_SCAN_DIM_PX or (w * h) > MAX_SCAN_PIXELS:
        raise ValueError(
            f"Scan shader refused oversized image buffer: {w}x{h} ({w * h:,} px exceeds limit "
            f"{MAX_SCAN_DIM_PX}px / {MAX_SCAN_PIXELS:,} px)."
        )

    rng = random.Random(seed)
    work = page.convert("RGB")

    # 1. Fine deterministic paper fiber texture.
    nw, nh = max(128, w // 4), max(128, h // 4)
    noise_small = Image.frombytes("L", (nw, nh), rng.randbytes(nw * nh))
    noise_full = noise_small.resize((w, h), resample=Image.Resampling.BILINEAR)
    noise_small.close()
    grain_l = noise_full.point(lambda p: max(240, min(255, int(249 + (p - 128) * 0.052))))
    noise_full.close()
    grain_b = grain_l.point(lambda p: max(235, p - 2))
    grain_rgb = Image.merge("RGB", (grain_l, grain_l, grain_b))
    grain_l.close()
    grain_b.close()
    prev = work
    work = ImageChops.multiply(work, grain_rgb)
    prev.close()
    grain_rgb.close()

    # 2. Warm directional lighting gradient & soft page-edge vignette.
    gw, gh = 48, 68
    light_small = Image.new("RGB", (gw, gh))
    light_px = light_small.load()
    corner_x = rng.uniform(0.20, 0.36)
    corner_y = rng.uniform(0.14, 0.28)
    for y in range(gh):
        ny = y / (gh - 1)
        for x in range(gw):
            nx = x / (gw - 1)
            dist = math.hypot((nx - corner_x) * 0.9, (ny - corner_y) * 0.85)
            vignette = min(1.0, max(0.0, dist))
            edge_x = abs(nx - 0.5) * 2.0
            edge_y = abs(ny - 0.5) * 2.0
            border_dim = max(0.0, max(edge_x, edge_y) - 0.68) * 0.18
            shade = 1.0 - (vignette * 0.075) - border_dim
            r = int(max(204, min(255, round(255 * shade))))
            g = int(max(198, min(255, round(252 * (shade - 0.008 * vignette)))))
            b = int(max(188, min(255, round(243 * (shade - 0.028 * vignette)))))
            if light_px is not None:
                light_px[x, y] = (r, g, b)
    light_full = light_small.resize((w, h), resample=Image.Resampling.BICUBIC)
    light_small.close()
    prev = work
    work = ImageChops.multiply(work, light_full)
    prev.close()
    light_full.close()

    # 3. Light contrast compression (lifts harsh pure blacks slightly and softens white peaks).
    lut = [int(round(13 + (v / 255.0) * (248 - 13))) for v in range(256)]
    prev = work
    work = work.point(lut * 3)
    prev.close()

    # 4. Very gentle scanner optical blur.
    prev = work
    work = work.filter(ImageFilter.GaussianBlur(radius=0.32))
    prev.close()

    # 5. Minimal organic flatbed skew (~0.2–0.5°) with soft edge shadow.
    skew_deg = rng.choice([-1.0, 1.0]) * rng.uniform(0.20, 0.50)
    backdrop_color = (224, 221, 215)
    inset_w = int(round(w * 0.976))
    inset_h = int(round(h * 0.976))
    shrunk = work.resize((inset_w, inset_h), resample=Image.Resampling.BICUBIC)
    work.close()

    canvas = Image.new("RGBA", (w, h), (*backdrop_color, 255))
    shadow_mask = Image.new("L", (inset_w, inset_h), 90)
    shadow_rot = shadow_mask.rotate(skew_deg, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=0)
    shadow_mask.close()
    shadow_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sx = (w - shadow_rot.width) // 2 + 7
    sy = (h - shadow_rot.height) // 2 + 10
    shadow_patch = Image.new("RGBA", shadow_rot.size, (52, 48, 42, 0))
    shadow_patch.putalpha(shadow_rot)
    shadow_rot.close()
    shadow_layer.alpha_composite(shadow_patch, dest=(sx, sy))
    shadow_patch.close()
    blurred_shadow = shadow_layer.filter(ImageFilter.GaussianBlur(radius=14))
    shadow_layer.close()
    canvas.alpha_composite(blurred_shadow)
    blurred_shadow.close()

    page_rgba = shrunk.convert("RGBA")
    shrunk.close()
    ImageDraw.Draw(page_rgba).rectangle([0, 0, inset_w - 1, inset_h - 1], outline=(194, 190, 182, 220), width=2)
    page_rot = page_rgba.rotate(skew_deg, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=(0, 0, 0, 0))
    page_rgba.close()
    px = (w - page_rot.width) // 2
    py = (h - page_rot.height) // 2
    canvas.alpha_composite(page_rot, dest=(px, py))
    page_rot.close()

    result = canvas.convert("RGB")
    canvas.close()
    return result
