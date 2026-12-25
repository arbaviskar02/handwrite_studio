"""Font management, caching, auto-download, and offline validation."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import requests
from PIL import ImageFont

VALID_FONT_MAGICS = (
    b"\x00\x01\x00\x00",
    b"OTTO",
    b"true",
    b"typ1",
    b"ttcf",
)

MIN_FONT_BYTES = 4096
DEFAULT_CACHE_ENV = "HANDWRITE_STUDIO_FONT_DIR"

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
    """Metadata and remote download sources for a handwriting font preset."""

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


def _is_valid_font_file(path: Path) -> bool:
    """Verify that a path points to a readable, non-trivial TTF/OTF/TTC file."""
    if not path.is_file():
        return False
    try:
        size = path.stat().st_size
        if size < MIN_FONT_BYTES:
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


class FontManager:
    """Manages handwriting and monospace fonts with caching and offline errors."""

    def __init__(self, cache_dir: Optional[Path] = None, offline: bool = False) -> None:
        self.cache_dir = Path(cache_dir).expanduser().resolve() if cache_dir else default_cache_dir()
        self.offline = offline
        self._font_cache: Dict[Tuple[str, int, Optional[int]], ImageFont.FreeTypeFont] = {}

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
    ) -> Tuple[Path, FontSpec, bool]:
        """Resolve either a custom font or a preset font."""
        if custom_font is not None:
            path, spec = self.resolve_custom_font(custom_font)
            return path, spec, False
        return self.resolve_preset_path(preset)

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
            return cached
        try:
            font = ImageFont.truetype(str(font_path), size=clamped_size)
        except Exception as exc:
            raise FontUnavailableError(f"Unable to open font '{font_path}': {exc}") from exc
        _apply_variable_weight(font, variable_weight)
        self._font_cache[key] = font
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

        # Final fallback: use the already-loaded handwriting font so offline rendering succeeds.
        return fallback_handwriting_path, FontSpec(
            key="mono_fallback",
            display_name=fallback_spec.display_name,
            filename=fallback_spec.filename,
            urls=(),
            size_scale=0.88 * fallback_spec.size_scale,
            variable_weight=fallback_spec.variable_weight,
        )

    def _build_offline_error(self, spec: FontSpec, expected_path: Path, errors: List[str]) -> FontUnavailableError:
        error_lines = "\n".join(f"  - {err}" for err in errors) or "  - unknown network error"
        fallback_hint = ""
        if spec.fallback_filename:
            fallback_hint = f" (or fallback '{spec.fallback_filename}')"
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
