"""4-slot font manager, config/fonts.json loader, caching, and font validation gate."""

from __future__ import annotations

import json
import os
import shutil
import struct
from collections import OrderedDict, deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set, Tuple

import requests
from PIL import Image, ImageChops, ImageDraw, ImageFont

VALID_FONT_MAGICS = (
    b"\x00\x01\x00\x00",
    b"OTTO",
    b"true",
    b"typ1",
    b"ttcf",
)

MIN_FONT_BYTES = 4096
DEFAULT_CACHE_ENV = "HANDWRITE_STUDIO_FONT_DIR"
REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_FONT_CONFIG_PATH = REPO_ROOT / "config" / "fonts.json"

FONT_SLOTS: Tuple[str, ...] = ("blend", "playpen", "cursive", "wildcard")
FONT_MODES: Tuple[str, ...] = ("document", "element")

VALIDATION_SNIPPET_PUNCT = ". , : ; < > = / ( ) [ ] { }"
VALIDATION_SNIPPET_CIRCLED = "① ②"
VALIDATION_SNIPPET_JSP = '<jsp:useBean property="age" value="35" />'
VALIDATION_COUNTER_CHARS = "oeabdpq0689"

SYSTEM_MONO_CANDIDATES: Tuple[str, ...] = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
    "/usr/share/fonts/truetype/freefont/FreeMono.ttf",
    "/System/Library/Fonts/Menlo.ttc",
    "/System/Library/Fonts/Courier.ttc",
    "C:/Windows/Fonts/consola.ttf",
    "C:/Windows/Fonts/cour.ttf",
)


class FontUnavailableError(RuntimeError):
    """Raised when a required font cannot be loaded locally or downloaded."""


@dataclass(frozen=True)
class FontSpec:
    """Metadata and remote download sources for a handwriting font preset or slot."""

    key: str
    display_name: str
    filename: str
    urls: Tuple[str, ...]
    size_scale: float = 1.0
    baseline_bias: float = 0.0
    variable_weight: Optional[int] = None
    fallback_preset: Optional[str] = None
    fallback_filename: Optional[str] = None
    fallback_urls: Tuple[str, ...] = ()


@dataclass(frozen=True)
class FontSlotConfig:
    """Configuration entry for one of the 4 named slots in ``config/fonts.json``."""

    slot: str
    file: str
    display_name: str
    description: str
    fallback_preset: str
    size_scale: float = 1.0
    variable_weight: Optional[int] = None


@dataclass(frozen=True)
class FontsConfig:
    """Parsed contents of ``config/fonts.json``."""

    config_path: Path
    fonts_dir: Path
    default_mode: str
    default_slot: str
    slots: Dict[str, FontSlotConfig]
    element_map: Dict[str, str]


@dataclass(frozen=True)
class ResolvedFont:
    """Resolved font file path plus its layout metadata."""

    path: Path
    spec: FontSpec
    slot: Optional[str] = None
    used_fallback: bool = False
    fallback_reason: str = ""


@dataclass(frozen=True)
class FontValidationReport:
    """Structured result returned by the ``--validate-font`` gate."""

    font_path: Path
    passed: bool
    missing_glyphs: List[str] = field(default_factory=list)
    tofu_collisions: List[str] = field(default_factory=list)
    filled_counters: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    preview_image_path: Optional[Path] = None

    def format_text(self) -> str:
        status = "PASS" if self.passed else "FAIL"
        lines = [f"Font validation [{status}]: {self.font_path}"]
        if self.missing_glyphs:
            lines.append("  Missing cmap glyphs: " + " ".join(self.missing_glyphs))
        if self.tofu_collisions:
            lines.append("  .notdef box collisions: " + " ".join(self.tofu_collisions))
        if self.filled_counters:
            lines.append("  Filled counter warnings: " + " ".join(self.filled_counters))
        for note in self.notes:
            lines.append(f"  Note: {note}")
        if self.preview_image_path:
            lines.append(f"  Preview PNG: {self.preview_image_path}")
        return "\n".join(lines)


FONT_PRESETS: Dict[str, FontSpec] = {
    "neat": FontSpec(
        key="neat",
        display_name="Patrick Hand",
        filename="PatrickHand-Regular.ttf",
        urls=(
            "https://raw.githubusercontent.com/google/fonts/main/ofl/patrickhand/PatrickHand-Regular.ttf",
            "https://github.com/google/fonts/raw/main/ofl/patrickhand/PatrickHand-Regular.ttf",
        ),
        size_scale=1.0,
    ),
    "playpen": FontSpec(
        key="playpen",
        display_name="Playpen Sans",
        filename="PlaypenSans[wght].ttf",
        urls=(
            "https://raw.githubusercontent.com/google/fonts/main/ofl/playpensans/PlaypenSans%5Bwght%5D.ttf",
            "https://github.com/google/fonts/raw/main/ofl/playpensans/PlaypenSans%5Bwght%5D.ttf",
        ),
        size_scale=0.86,
        variable_weight=400,
    ),
    "casual": FontSpec(
        key="casual",
        display_name="Caveat",
        filename="Caveat[wght].ttf",
        urls=(
            "https://raw.githubusercontent.com/google/fonts/main/ofl/caveat/Caveat%5Bwght%5D.ttf",
            "https://github.com/google/fonts/raw/main/ofl/caveat/Caveat%5Bwght%5D.ttf",
        ),
        size_scale=1.18,
        variable_weight=450,
    ),
    "cursive": FontSpec(
        key="cursive",
        display_name="Dancing Script",
        filename="DancingScript[wght].ttf",
        urls=(
            "https://raw.githubusercontent.com/google/fonts/main/ofl/dancingscript/DancingScript%5Bwght%5D.ttf",
            "https://github.com/google/fonts/raw/main/ofl/dancingscript/DancingScript%5Bwght%5D.ttf",
        ),
        size_scale=1.06,
        variable_weight=450,
        fallback_filename="Kalam-Regular.ttf",
        fallback_urls=(
            "https://raw.githubusercontent.com/google/fonts/main/ofl/kalam/Kalam-Regular.ttf",
            "https://github.com/google/fonts/raw/main/ofl/kalam/Kalam-Regular.ttf",
        ),
    ),
    "fast_notes": FontSpec(
        key="fast_notes",
        display_name="Indie Flower",
        filename="IndieFlower-Regular.ttf",
        urls=(
            "https://raw.githubusercontent.com/google/fonts/main/ofl/indieflower/IndieFlower-Regular.ttf",
            "https://github.com/google/fonts/raw/main/ofl/indieflower/IndieFlower-Regular.ttf",
        ),
        size_scale=0.98,
    ),
}

MONO_FONT_SPEC = FontSpec(
    key="mono",
    display_name="Courier Prime",
    filename="CourierPrime-Regular.ttf",
    urls=(
        "https://raw.githubusercontent.com/google/fonts/main/ofl/courierprime/CourierPrime-Regular.ttf",
        "https://github.com/google/fonts/raw/main/ofl/courierprime/CourierPrime-Regular.ttf",
    ),
    size_scale=0.80,
)


def default_cache_dir() -> Path:
    """Return the default font cache directory."""
    env_override = os.environ.get(DEFAULT_CACHE_ENV)
    if env_override:
        return Path(env_override).expanduser().resolve()
    return (Path.home() / ".cache" / "handwrite_studio" / "fonts").resolve()


def _normalize_rel_path(base_dir: Path, raw_path: str) -> Path:
    """Resolve Windows- or POSIX-style relative paths cleanly against ``base_dir``."""
    normalized = raw_path.replace("\\", "/")
    candidate = Path(normalized).expanduser()
    if candidate.is_absolute():
        return candidate.resolve()
    return (base_dir / candidate).resolve()


def load_fonts_config(config_path: Optional[Path] = None) -> FontsConfig:
    """Load the 4-slot font configuration from ``config/fonts.json``."""
    path = Path(config_path).expanduser().resolve() if config_path else DEFAULT_FONT_CONFIG_PATH
    base_dir = path.parent.parent if path.parent.name == "config" else path.parent

    if not path.is_file():
        default_slots = {
            "blend": FontSlotConfig("blend", "anant_neat_blend.ttf", "Anant Neat Blend", "Default prose", "neat", 1.0, None),
            "playpen": FontSlotConfig("playpen", "PlaypenSans-Regular.ttf", "Playpen Sans", "Technical/code fallback", "playpen", 0.86, 400),
            "cursive": FontSlotConfig("cursive", "user_cursive.ttf", "Cursive Slot", "Headings/quotes", "cursive", 1.06, 450),
            "wildcard": FontSlotConfig("wildcard", "wildcard.ttf", "Wildcard Slot", "Swappable 4th slot", "casual", 1.12, 450),
        }
        return FontsConfig(
            config_path=path,
            fonts_dir=(base_dir / "fonts" / "custom").resolve(),
            default_mode="document",
            default_slot="blend",
            slots=default_slots,
            element_map={"body": "blend", "heading": "cursive", "blockquote": "cursive", "callout": "cursive", "code": "playpen"},
        )

    data = json.loads(path.read_text(encoding="utf-8"))
    fonts_dir = _normalize_rel_path(base_dir, str(data.get("fonts_dir", "./fonts/custom")))
    raw_slots = data.get("slots", {})
    slots: Dict[str, FontSlotConfig] = {}
    for slot_name in FONT_SLOTS:
        entry = raw_slots.get(slot_name, {})
        slots[slot_name] = FontSlotConfig(
            slot=slot_name,
            file=str(entry.get("file", f"{slot_name}.ttf")),
            display_name=str(entry.get("display_name", slot_name)),
            description=str(entry.get("description", "")),
            fallback_preset=str(entry.get("fallback_preset", "neat")),
            size_scale=float(entry.get("size_scale", 1.0)),
            variable_weight=int(entry["variable_weight"]) if entry.get("variable_weight") is not None else None,
        )

    raw_map = data.get("element_map", {})
    element_map = {
        "body": str(raw_map.get("body", "blend")),
        "heading": str(raw_map.get("heading", "cursive")),
        "blockquote": str(raw_map.get("blockquote", "cursive")),
        "callout": str(raw_map.get("callout", "cursive")),
        "code": str(raw_map.get("code", "playpen")),
    }
    return FontsConfig(
        config_path=path,
        fonts_dir=fonts_dir,
        default_mode=str(data.get("default_mode", "document")),
        default_slot=str(data.get("default_slot", "blend")),
        slots=slots,
        element_map=element_map,
    )


def promote_font_to_slot(
    font_path: Path,
    slot: str,
    config_path: Optional[Path] = None,
) -> Path:
    """Copy a validated font file into ``fonts/custom/`` and update ``config/fonts.json``."""
    if slot not in FONT_SLOTS:
        raise ValueError(f"Unknown slot '{slot}'. Choose from: {', '.join(FONT_SLOTS)}.")
    cfg = load_fonts_config(config_path)
    cfg.fonts_dir.mkdir(parents=True, exist_ok=True)

    src = Path(font_path).expanduser().resolve()
    dest = cfg.fonts_dir / src.name
    if src != dest:
        shutil.copy2(src, dest)

    raw = json.loads(cfg.config_path.read_text(encoding="utf-8")) if cfg.config_path.is_file() else {}
    raw.setdefault("fonts_dir", "./fonts/custom")
    raw.setdefault("default_mode", cfg.default_mode)
    raw.setdefault("default_slot", cfg.default_slot)
    raw.setdefault("slots", {})
    raw["slots"].setdefault(slot, {})
    raw["slots"][slot]["file"] = src.name
    raw["slots"][slot]["display_name"] = src.stem
    raw.setdefault("element_map", cfg.element_map)
    cfg.config_path.parent.mkdir(parents=True, exist_ok=True)
    cfg.config_path.write_text(json.dumps(raw, indent=2) + "\n", encoding="utf-8")
    return dest


def _is_valid_font_file(path: Path) -> bool:
    """Verify that a path points to a readable, non-trivial TTF/OTF/TTC file."""
    if not path.is_file():
        return False
    try:
        if path.stat().st_size < MIN_FONT_BYTES:
            return False
        with path.open("rb") as fh:
            header = fh.read(4)
        return header in VALID_FONT_MAGICS
    except OSError:
        return False


def _download_font(urls: Tuple[str, ...], dest: Path, timeout: float = 20.0) -> Tuple[bool, List[str]]:
    """Download a font from candidate URLs atomically into ``dest``."""
    errors: List[str] = []
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest.with_suffix(dest.suffix + ".tmp")

    for url in urls:
        try:
            resp = requests.get(url, timeout=timeout, stream=True)
            resp.raise_for_status()
            with tmp_path.open("wb") as fh:
                for chunk in resp.iter_content(chunk_size=16384):
                    if chunk:
                        fh.write(chunk)
            if not _is_valid_font_file(tmp_path):
                errors.append(f"{url} -> downloaded file was invalid or truncated")
                tmp_path.unlink(missing_ok=True)
                continue
            os.replace(tmp_path, dest)
            return True, errors
        except Exception as exc:
            tmp_path.unlink(missing_ok=True)
            errors.append(f"{url} -> {exc}")

    return False, errors


def _apply_variable_weight(font: ImageFont.FreeTypeFont, weight: Optional[int]) -> None:
    """Set the 'wght' axis on variable fonts when supported by Pillow/FreeType."""
    if weight is None:
        return
    try:
        axes = font.get_variation_axes()
    except Exception:
        return
    if not axes:
        return

    values: List[float] = []
    found_wght = False
    for axis in axes:
        name = axis.get("name", b"")
        if isinstance(name, bytes):
            name = name.decode("ascii", errors="ignore")
        default_val = float(axis.get("default", 0))
        min_val = float(axis.get("minimum", default_val))
        max_val = float(axis.get("maximum", default_val))
        if name.lower() in ("weight", "wght"):
            values.append(max(min_val, min(max_val, float(weight))))
            found_wght = True
        else:
            values.append(default_val)

    if found_wght:
        try:
            font.set_variation_by_axes(values)
        except Exception:
            pass


def read_font_cmap(font_path: Path) -> Set[int]:
    """Extract mapped Unicode codepoints (non-zero glyph ID) from a TTF/OTF ``cmap`` table."""
    data = font_path.read_bytes()
    if len(data) < 12:
        return set()
    sfnt = data[:4]
    if sfnt == b"ttcf":
        if len(data) < 16:
            return set()
        ttc_offset = struct.unpack_from(">I", data, 12)[0]
        base = ttc_offset
    else:
        base = 0

    if base + 12 > len(data):
        return set()
    num_tables = struct.unpack_from(">H", data, base + 4)[0]
    cmap_offset: Optional[int] = None
    cmap_len = 0
    for idx in range(num_tables):
        entry = base + 12 + idx * 16
        if entry + 16 > len(data):
            break
        tag, _, offset, length = struct.unpack_from(">4sIII", data, entry)
        if tag == b"cmap":
            cmap_offset = offset
            cmap_len = length
            break
    if cmap_offset is None or cmap_offset + 4 > len(data):
        return set()

    _, num_subtables = struct.unpack_from(">HH", data, cmap_offset)
    subtables: List[Tuple[int, int, int]] = []
    for idx in range(num_subtables):
        rec = cmap_offset + 4 + idx * 8
        if rec + 8 > len(data):
            break
        platform_id, encoding_id, rel_offset = struct.unpack_from(">HHI", data, rec)
        sub_off = cmap_offset + rel_offset
        if sub_off + 2 <= min(len(data), cmap_offset + cmap_len + 1024):
            subtables.append((platform_id, encoding_id, sub_off))

    # Prefer full Unicode tables then BMP Unicode tables.
    priority = {(3, 10): 0, (0, 4): 1, (0, 3): 2, (3, 1): 3, (0, 0): 4}
    subtables.sort(key=lambda item: priority.get((item[0], item[1]), 99))

    codepoints: Set[int] = set()
    for _, _, sub_off in subtables:
        fmt = struct.unpack_from(">H", data, sub_off)[0]
        if fmt == 4 and sub_off + 14 <= len(data):
            length, _, seg_count_x2 = struct.unpack_from(">HHH", data, sub_off + 2)
            seg_count = seg_count_x2 // 2
            end_codes_off = sub_off + 14
            start_codes_off = end_codes_off + seg_count * 2 + 2
            id_delta_off = start_codes_off + seg_count * 2
            id_range_off = id_delta_off + seg_count * 2
            if id_range_off + seg_count * 2 > len(data):
                continue
            for s in range(seg_count):
                end_c = struct.unpack_from(">H", data, end_codes_off + s * 2)[0]
                start_c = struct.unpack_from(">H", data, start_codes_off + s * 2)[0]
                id_delta = struct.unpack_from(">h", data, id_delta_off + s * 2)[0]
                range_pos = id_range_off + s * 2
                range_val = struct.unpack_from(">H", data, range_pos)[0]
                if start_c == 0xFFFF and end_c == 0xFFFF:
                    continue
                for cp in range(start_c, end_c + 1):
                    if range_val == 0:
                        gid = (cp + id_delta) & 0xFFFF
                    else:
                        glyph_addr = range_pos + range_val + (cp - start_c) * 2
                        if glyph_addr + 2 > sub_off + length or glyph_addr + 2 > len(data):
                            continue
                        raw_gid = struct.unpack_from(">H", data, glyph_addr)[0]
                        gid = (raw_gid + id_delta) & 0xFFFF if raw_gid != 0 else 0
                    if gid != 0:
                        codepoints.add(cp)
        elif fmt == 12 and sub_off + 16 <= len(data):
            num_groups = struct.unpack_from(">I", data, sub_off + 12)[0]
            grp_off = sub_off + 16
            for g in range(num_groups):
                pos = grp_off + g * 12
                if pos + 12 > len(data):
                    break
                start_c, end_c, start_g = struct.unpack_from(">III", data, pos)
                for offset_cp in range(0, min(end_c - start_c + 1, 65536)):
                    if start_g + offset_cp != 0:
                        codepoints.add(start_c + offset_cp)
        if codepoints:
            break
    return codepoints


def _render_char_mask(font: ImageFont.FreeTypeFont, ch: str, canvas_size: int = 120) -> Image.Image:
    mask = Image.new("L", (canvas_size, canvas_size), 0)
    draw = ImageDraw.Draw(mask)
    draw.text((canvas_size // 2, int(canvas_size * 0.72)), ch, fill=255, font=font, anchor="ms")
    return mask


def _count_enclosed_holes(mask: Image.Image, threshold: int = 110) -> int:
    """Count enclosed interior background pockets (counters) inside a binarized glyph mask."""
    bbox = mask.getbbox()
    if bbox is None:
        return 0
    pad = 2
    x0 = max(0, bbox[0] - pad)
    y0 = max(0, bbox[1] - pad)
    x1 = min(mask.width, bbox[2] + pad)
    y1 = min(mask.height, bbox[3] + pad)
    crop = mask.crop((x0, y0, x1, y1))
    cw, ch = crop.size
    px = crop.load()
    if px is None:
        return 0

    visited = [[False] * cw for _ in range(ch)]
    # Flood-fill exterior background from border pixels.
    queue: deque[Tuple[int, int]] = deque()
    for x in range(cw):
        for y in (0, ch - 1):
            if px[x, y] < threshold and not visited[y][x]:
                visited[y][x] = True
                queue.append((x, y))
    for y in range(ch):
        for x in (0, cw - 1):
            if px[x, y] < threshold and not visited[y][x]:
                visited[y][x] = True
                queue.append((x, y))

    while queue:
        cx, cy = queue.popleft()
        for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
            if 0 <= nx < cw and 0 <= ny < ch and not visited[ny][nx] and px[nx, ny] < threshold:
                visited[ny][nx] = True
                queue.append((nx, ny))

    holes = 0
    for y in range(ch):
        for x in range(cw):
            if px[x, y] < threshold and not visited[y][x]:
                # Measure component area so 1-px antialiasing specks are ignored.
                area = 0
                comp_q: deque[Tuple[int, int]] = deque([(x, y)])
                visited[y][x] = True
                while comp_q:
                    cx, cy = comp_q.popleft()
                    area += 1
                    for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
                        if 0 <= nx < cw and 0 <= ny < ch and not visited[ny][nx] and px[nx, ny] < threshold:
                            visited[ny][nx] = True
                            comp_q.append((nx, ny))
                if area >= 6:
                    holes += 1
    return holes


def validate_font_file(
    font_path: Path,
    output_image: Optional[Path] = None,
    variable_weight: Optional[int] = 400,
) -> FontValidationReport:
    """Run the font validation gate for missing glyphs, .notdef boxes, and filled counters."""
    resolved = Path(font_path).expanduser().resolve()
    if not resolved.exists():
        raise FontUnavailableError(f"Font file not found for validation: {resolved}")
    if not _is_valid_font_file(resolved):
        raise FontUnavailableError(f"File is not a valid TTF/OTF/TTC font: {resolved}")

    try:
        test_font = ImageFont.truetype(str(resolved), size=56)
        _apply_variable_weight(test_font, variable_weight)
        label_font = ImageFont.load_default()
    except Exception as exc:
        raise FontUnavailableError(f"Unable to load font '{resolved}': {exc}") from exc

    required_text = VALIDATION_SNIPPET_PUNCT + VALIDATION_SNIPPET_CIRCLED + VALIDATION_SNIPPET_JSP
    required_chars: List[str] = []
    seen: Set[str] = set()
    for ch in required_text:
        if ch != " " and ch not in seen:
            seen.add(ch)
            required_chars.append(ch)

    cmap = read_font_cmap(resolved)
    missing_glyphs: List[str] = []
    for ch in required_chars:
        if cmap and ord(ch) not in cmap:
            missing_glyphs.append(ch)

    # Rasterize unmapped sentinel to detect .notdef box collisions.
    notdef_mask = _render_char_mask(test_font, "\uffff")
    notdef_has_ink = notdef_mask.getbbox() is not None
    tofu_collisions: List[str] = []
    for ch in required_chars:
        if ch in missing_glyphs:
            continue
        cmask = _render_char_mask(test_font, ch)
        if cmask.getbbox() is None:
            missing_glyphs.append(ch)
        elif notdef_has_ink and ImageChops.difference(cmask, notdef_mask).getbbox() is None:
            tofu_collisions.append(ch)

    # Check enclosed loops/counters on representative glyphs.
    filled_counters: List[str] = []
    for ch in VALIDATION_COUNTER_CHARS:
        if ch in missing_glyphs:
            continue
        cmask = _render_char_mask(test_font, ch)
        holes = _count_enclosed_holes(cmask)
        min_expected = 2 if ch == "8" else 1
        if holes < min_expected:
            filled_counters.append(f"{ch}(holes={holes}<{min_expected})")

    notes: List[str] = []
    if cmap:
        notes.append(f"Detected {len(cmap)} mapped Unicode codepoints in cmap.")
    if any(ch in missing_glyphs for ch in ("①", "②")):
        notes.append("Note: ①/② missing natively (handwrite_studio still draws vector circles in list mode, but native glyphs are required to pass this gate).")

    passed = not missing_glyphs and not tofu_collisions and not filled_counters

    preview_path: Optional[Path] = None
    if output_image is not None:
        preview_path = Path(output_image).expanduser().resolve()
        preview_path.parent.mkdir(parents=True, exist_ok=True)
        card = Image.new("RGB", (1400, 620), (252, 251, 247))
        draw = ImageDraw.Draw(card)
        status_col = (24, 128, 68) if passed else (178, 36, 44)
        status_label = "PASS" if passed else "FAIL"

        # Use a clean system font for metadata labels when available.
        meta_font: ImageFont.FreeTypeFont | ImageFont.ImageFont = label_font
        for cand in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", *SYSTEM_MONO_CANDIDATES):
            if Path(cand).is_file():
                try:
                    meta_font = ImageFont.truetype(cand, size=22)
                    break
                except Exception:
                    pass

        draw.rectangle([24, 24, 1376, 596], outline=(210, 214, 222), width=2)
        draw.rectangle([48, 44, 178, 92], fill=status_col)
        draw.text((76, 56), status_label, fill=(255, 255, 255), font=meta_font)
        draw.text((200, 56), f"Font Validation Gate — {resolved.name}", fill=(24, 28, 36), font=meta_font)

        draw.line([(48, 114), (1352, 114)], fill=(215, 220, 228), width=2)
        draw.text((54, 134), "Punctuation & Brackets:", fill=(92, 98, 110), font=meta_font)
        draw.text((54, 172), f"{VALIDATION_SNIPPET_PUNCT}   {VALIDATION_SNIPPET_CIRCLED}", fill=(20, 24, 32), font=test_font)

        draw.text((54, 266), "JSP Tag Test:", fill=(92, 98, 110), font=meta_font)
        draw.text((54, 304), VALIDATION_SNIPPET_JSP, fill=(20, 24, 32), font=test_font)

        draw.text((54, 398), "Counter Integrity Strip (loops must stay open):", fill=(92, 98, 110), font=meta_font)
        draw.text((54, 434), "o  e  a  b  d  p  q  0  6  8  9", fill=(20, 24, 32), font=test_font)

        summary_y = 528
        if passed:
            draw.text((54, summary_y), "All required glyphs mapped cleanly with open counters.", fill=status_col, font=meta_font)
        else:
            issues = []
            if missing_glyphs:
                miss_desc = ", ".join(f"{c}(U+{ord(c):04X})" for c in missing_glyphs[:8])
                issues.append(f"Missing: {miss_desc}")
            if tofu_collisions:
                issues.append(f"Tofu: {''.join(tofu_collisions)}")
            if filled_counters:
                issues.append(f"Counters: {', '.join(filled_counters)}")
            draw.text((54, summary_y), " | ".join(issues)[:110], fill=status_col, font=meta_font)

        card.save(preview_path, format="PNG", optimize=True)

    return FontValidationReport(
        font_path=resolved,
        passed=passed,
        missing_glyphs=missing_glyphs,
        tofu_collisions=tofu_collisions,
        filled_counters=filled_counters,
        notes=notes,
        preview_image_path=preview_path,
    )


class FontManager:
    """4-slot handwriting font manager backed by ``config/fonts.json`` and preset caching."""

    def __init__(
        self,
        cache_dir: Optional[Path] = None,
        offline: bool = False,
        config_path: Optional[Path] = None,
        max_cache_size: int = 64,
    ) -> None:
        self.cache_dir = Path(cache_dir).expanduser().resolve() if cache_dir else default_cache_dir()
        self.offline = offline
        self.config: FontsConfig = load_fonts_config(config_path)
        self._max_cache_size = max(1, int(max_cache_size))
        self._font_cache: "OrderedDict[Tuple[str, int, Optional[int]], ImageFont.FreeTypeFont]" = OrderedDict()

    def resolve_preset_path(self, preset: str) -> Tuple[Path, FontSpec, bool]:
        """Return ``(path, spec, used_fallback)`` for a named handwriting preset."""
        if preset not in FONT_PRESETS:
            valid = ", ".join(sorted(FONT_PRESETS))
            raise FontUnavailableError(f"Unknown font preset '{preset}'. Choose from: {valid}.")

        spec = FONT_PRESETS[preset]
        primary_path = self.cache_dir / spec.filename
        if _is_valid_font_file(primary_path):
            return primary_path, spec, False

        fallback_path = self.cache_dir / spec.fallback_filename if spec.fallback_filename else None
        if fallback_path and _is_valid_font_file(fallback_path) and self.offline:
            fallback_spec = FontSpec(
                key=spec.key,
                display_name="Kalam (fallback)",
                filename=spec.fallback_filename or spec.filename,
                urls=spec.fallback_urls,
                size_scale=0.98,
            )
            return fallback_path, fallback_spec, True

        if self.offline:
            raise self._build_offline_error(spec, primary_path, ["offline mode enabled (--offline)"])

        ok, errors = _download_font(spec.urls, primary_path)
        if ok:
            return primary_path, spec, False

        if fallback_path and spec.fallback_urls:
            if _is_valid_font_file(fallback_path):
                fallback_spec = FontSpec(
                    key=spec.key,
                    display_name="Kalam (fallback)",
                    filename=spec.fallback_filename or spec.filename,
                    urls=spec.fallback_urls,
                    size_scale=0.98,
                )
                return fallback_path, fallback_spec, True
            fb_ok, fb_errors = _download_font(spec.fallback_urls, fallback_path)
            errors.extend(fb_errors)
            if fb_ok:
                fallback_spec = FontSpec(
                    key=spec.key,
                    display_name="Kalam (fallback)",
                    filename=spec.fallback_filename or spec.filename,
                    urls=spec.fallback_urls,
                    size_scale=0.98,
                )
                return fallback_path, fallback_spec, True

        raise self._build_offline_error(spec, primary_path, errors)

    def resolve_slot(self, slot: str) -> ResolvedFont:
        """Resolve one of the 4 configured slots (``blend``, ``playpen``, ``cursive``, ``wildcard``)."""
        if slot not in FONT_SLOTS:
            raise FontUnavailableError(f"Unknown font slot '{slot}'. Choose from: {', '.join(FONT_SLOTS)}.")
        slot_cfg = self.config.slots[slot]
        custom_candidate = _normalize_rel_path(self.config.fonts_dir, slot_cfg.file)
        if _is_valid_font_file(custom_candidate):
            spec = FontSpec(
                key=slot,
                display_name=slot_cfg.display_name,
                filename=custom_candidate.name,
                urls=(),
                size_scale=slot_cfg.size_scale,
                variable_weight=slot_cfg.variable_weight,
            )
            return ResolvedFont(path=custom_candidate, spec=spec, slot=slot, used_fallback=False)

        # Fall back cleanly to the slot's cached Google Fonts preset.
        fb_path, fb_spec, _ = self.resolve_preset_path(slot_cfg.fallback_preset)
        return ResolvedFont(
            path=fb_path,
            spec=fb_spec,
            slot=slot,
            used_fallback=True,
            fallback_reason=f"'{custom_candidate.name}' not found in {self.config.fonts_dir}; using preset '{fb_spec.key}'",
        )

    def resolve_custom_font(self, custom_font: Path) -> Tuple[Path, FontSpec]:
        """Validate and return a user-supplied TTF/OTF font path."""
        resolved = Path(custom_font).expanduser().resolve()
        if not resolved.exists():
            raise FontUnavailableError(
                f"Custom font file not found: {resolved}\n"
                "Check the --custom-font path and ensure the .ttf/.otf file exists."
            )
        if not _is_valid_font_file(resolved):
            raise FontUnavailableError(
                f"Custom font file is unreadable or not a valid TTF/OTF font: {resolved}"
            )
        try:
            ImageFont.truetype(str(resolved), size=32)
        except Exception as exc:
            raise FontUnavailableError(f"Failed to load custom font '{resolved}': {exc}") from exc

        spec = FontSpec(
            key="custom",
            display_name=resolved.stem,
            filename=resolved.name,
            urls=(),
            size_scale=1.0,
        )
        return resolved, spec

    def get_font_pair(
        self,
        preset: str = "neat",
        custom_font: Optional[Path] = None,
        slot: Optional[str] = None,
    ) -> Tuple[Path, FontSpec, bool]:
        """Resolve a custom font, a named slot, or a preset font."""
        if custom_font is not None:
            path, spec = self.resolve_custom_font(custom_font)
            return path, spec, False
        if slot is not None:
            res = self.resolve_slot(slot)
            return res.path, res.spec, res.used_fallback and slot == "cursive"
        return self.resolve_preset_path(preset)

    def resolve_element_slots(
        self,
        mode: str = "document",
        active_slot: Optional[str] = None,
        preset: str = "neat",
        custom_font: Optional[Path] = None,
    ) -> Dict[str, ResolvedFont]:
        """Resolve role-based fonts (``body``, ``heading``, ``blockquote``, ``code``)."""
        if custom_font is not None:
            c_path, c_spec = self.resolve_custom_font(custom_font)
            primary = ResolvedFont(path=c_path, spec=c_spec, slot="custom")
            mono_path, mono_spec = self.resolve_mono_path(c_path, c_spec)
            code_rf = ResolvedFont(path=mono_path, spec=mono_spec, slot="mono")
            return {"body": primary, "heading": primary, "blockquote": primary, "callout": primary, "code": code_rf}

        if mode == "element":
            resolved_roles: Dict[str, ResolvedFont] = {}
            for role, mapped_slot in self.config.element_map.items():
                target_slot = active_slot if (role == "body" and active_slot is not None) else mapped_slot
                try:
                    resolved_roles[role] = self.resolve_slot(target_slot)
                except FontUnavailableError:
                    if role == "code":
                        body_rf = resolved_roles.get("body") or self.resolve_slot(self.config.default_slot)
                        mp, ms = self.resolve_mono_path(body_rf.path, body_rf.spec)
                        resolved_roles[role] = ResolvedFont(path=mp, spec=ms, slot="mono", used_fallback=True)
                    else:
                        raise
            return resolved_roles

        # Per-document mode: chosen slot (or legacy preset) governs prose/headings/callouts; code uses mono or playpen fallback.
        if active_slot is not None:
            primary = self.resolve_slot(active_slot)
        else:
            p_path, p_spec, fb = self.resolve_preset_path(preset)
            primary = ResolvedFont(path=p_path, spec=p_spec, slot=None, used_fallback=fb)

        mono_path, mono_spec = self.resolve_mono_path(primary.path, primary.spec)
        code_rf = ResolvedFont(path=mono_path, spec=mono_spec, slot="mono")
        return {"body": primary, "heading": primary, "blockquote": primary, "callout": primary, "code": code_rf}

    def load(
        self,
        font_path: Path,
        size: int,
        variable_weight: Optional[int] = None,
    ) -> ImageFont.FreeTypeFont:
        """Load and cache a FreeTypeFont at the requested pixel size."""
        clamped_size = max(8, int(round(size)))
        key = (str(font_path), clamped_size, variable_weight)
        cached = self._font_cache.get(key)
        if cached is not None:
            self._font_cache.move_to_end(key)
            return cached
        try:
            font = ImageFont.truetype(str(font_path), size=clamped_size)
        except Exception as exc:
            raise FontUnavailableError(f"Unable to open font '{font_path}': {exc}") from exc
        _apply_variable_weight(font, variable_weight)
        self._font_cache[key] = font
        while len(self._font_cache) > self._max_cache_size:
            self._font_cache.popitem(last=False)
        return font

    def resolve_mono_path(
        self,
        fallback_handwriting_path: Path,
        fallback_spec: FontSpec,
    ) -> Tuple[Path, FontSpec]:
        """Resolve a monospace font for code blocks with graceful offline fallbacks."""
        cached_mono = self.cache_dir / MONO_FONT_SPEC.filename
        if _is_valid_font_file(cached_mono):
            return cached_mono, MONO_FONT_SPEC

        if not self.offline:
            ok, _ = _download_font(MONO_FONT_SPEC.urls, cached_mono, timeout=12.0)
            if ok:
                return cached_mono, MONO_FONT_SPEC

        for candidate in SYSTEM_MONO_CANDIDATES:
            cand_path = Path(candidate)
            if _is_valid_font_file(cand_path):
                return cand_path, FontSpec(
                    key="mono_system",
                    display_name=cand_path.stem,
                    filename=cand_path.name,
                    urls=(),
                    size_scale=0.80,
                )

        return fallback_handwriting_path, FontSpec(
            key="mono_fallback",
            display_name=fallback_spec.display_name,
            filename=fallback_spec.filename,
            urls=(),
            size_scale=0.88 * fallback_spec.size_scale,
            variable_weight=fallback_spec.variable_weight,
        )

    def slot_status(self) -> Dict[str, Dict[str, object]]:
        """Return availability info for all 4 slots (used by CLI and preview_app)."""
        out: Dict[str, Dict[str, object]] = {}
        for slot in FONT_SLOTS:
            sc = self.config.slots[slot]
            custom_path = _normalize_rel_path(self.config.fonts_dir, sc.file)
            has_custom = _is_valid_font_file(custom_path)
            out[slot] = {
                "file": sc.file,
                "display_name": sc.display_name,
                "description": sc.description,
                "custom_present": has_custom,
                "fallback_preset": sc.fallback_preset,
            }
        return out

    def _build_offline_error(self, spec: FontSpec, expected_path: Path, errors: List[str]) -> FontUnavailableError:
        error_lines = "\n".join(f"  - {err}" for err in errors) or "  - unknown network error"
        fallback_hint = f" (or fallback '{spec.fallback_filename}')" if spec.fallback_filename else ""
        return FontUnavailableError(
            f"Font '{spec.key}' ({spec.display_name}) is not cached and could not be downloaded.\n"
            f"Expected cache path: {expected_path}{fallback_hint}\n"
            f"Details:\n{error_lines}\n"
            "How to fix:\n"
            "  1. Re-run once online so handwrite_studio can auto-cache the font.\n"
            f"  2. Manually place '{spec.filename}' in: {self.cache_dir}\n"
            "  3. Supply any local TTF/OTF file with: --custom-font /path/to/font.ttf"
        )

    def list_cached_fonts(self) -> Dict[str, bool]:
        """Report cache availability for each built-in preset and monospace font."""
        status: Dict[str, bool] = {}
        for key, spec in FONT_PRESETS.items():
            has_primary = _is_valid_font_file(self.cache_dir / spec.filename)
            has_fallback = bool(spec.fallback_filename and _is_valid_font_file(self.cache_dir / spec.fallback_filename))
            status[key] = has_primary or has_fallback
        status["mono"] = _is_valid_font_file(self.cache_dir / MONO_FONT_SPEC.filename)
        return status

    def download_all(self) -> Dict[str, str]:
        """Download and cache all built-in font presets and monospace font."""
        results: Dict[str, str] = {}
        for key in FONT_PRESETS:
            path, spec, used_fallback = self.resolve_preset_path(key)
            tag = "fallback" if used_fallback else "ok"
            results[key] = f"{tag}: {spec.display_name} -> {path}"
        mono_path = self.cache_dir / MONO_FONT_SPEC.filename
        if _is_valid_font_file(mono_path):
            results["mono"] = f"cached: {MONO_FONT_SPEC.display_name} -> {mono_path}"
        elif not self.offline:
            ok, _ = _download_font(MONO_FONT_SPEC.urls, mono_path)
            results["mono"] = f"ok: {MONO_FONT_SPEC.display_name} -> {mono_path}" if ok else "failed (will use system mono)"
        return results
