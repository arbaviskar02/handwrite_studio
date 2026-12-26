#!/usr/bin/env python3
"""Full local studio web UI for handwrite_studio driven dynamically by argparse & config/fonts.json."""

from __future__ import annotations

import argparse
import base64
import io
import json
import sys
import tempfile
import threading
import uuid
from datetime import date
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pyperclip
from PIL import Image

import handwrite_studio as cli
from src.effects import resolve_highlighter_name
from src.fonts import (
    FONT_MODES,
    FONT_SLOTS,
    FontManager,
    FontUnavailableError,
    promote_font_to_slot,
    validate_font_file,
)
from src.paper import PaperLayout, normalize_paper_preset, render_print_calibration_page
from src.parser import parse_markdown
from src.pdf_builder import PageTextSections, assemble_pdf_bytes
from src.renderer import HandwritingRenderer, RenderConfig
from src.watcher import start_folder_watcher

DEFAULT_SAMPLE_MD = """# JSP Beans & Request Lifecycle

Study guide covering ==demand-scoped beans== and [hl:green]clean scriptlet syntax[/hl] with <u>wobbly underlines</u>.

## `service()` and `doGet()`

① Locate or instantiate the bean using `<jsp:useBean property="age" value="35" />`.
② Read attributes safely via `<%= myAge %>` or [circle]EL expressions[/circle].
③ Keep business logic out of view templates for __cleaner maintenance__.

> Note: Always escape user-supplied strings before echoing them back in HTML.

```jsp
<jsp:useBean id="person" class="com.demo.Person" scope="request" />
<jsp:setProperty name="person" property="age" value="35" />
<p>Age: <%= person.getAge() %></p>
```
"""


def _active_python_executable() -> str:
    """Return a clean user-facing executable name matching the current Python runtime."""
    exe = Path(sys.executable).name.lower()
    if exe.startswith("python3"):
        return "python3"
    if exe in ("py", "py.exe"):
        return "py"
    if exe.startswith("python"):
        return "python"
    return exe or "python3"


def extract_cli_schema(font_config: Optional[Path] = None, offline: bool = False) -> Dict[str, Any]:
    """Read dropdown choices and defaults directly from ``handwrite_studio.build_parser()`` and ``config/fonts.json``."""
    parser = cli.build_parser()
    actions: Dict[str, argparse.Action] = {act.dest: act for act in parser._actions}

    def choices_of(dest: str) -> List[str]:
        act = actions.get(dest)
        if act is None or act.choices is None:
            return []
        return [str(c) for c in act.choices]

    def default_of(dest: str) -> Any:
        act = actions.get(dest)
        return None if act is None else act.default

    fm = FontManager(offline=offline, config_path=font_config)
    fcfg = fm.config
    return {
        "cli_executable": _active_python_executable(),
        "cli_prog": parser.prog or "handwrite_studio.py",
        "cli_choices": {
            "font_slot": choices_of("font_slot"),
            "font_mode": choices_of("font_mode"),
            "font": choices_of("font"),
            "ink": choices_of("ink"),
            "highlighter": choices_of("highlighter"),
            "paper": choices_of("paper"),
            "promote_slot": choices_of("promote_slot"),
        },
        "cli_defaults": {
            "font_slot": default_of("font_slot") or fcfg.default_slot,
            "font_mode": default_of("font_mode"),
            "font": default_of("font"),
            "ink": default_of("ink"),
            "highlighter": default_of("highlighter"),
            "paper": default_of("paper"),
            "debounce": default_of("debounce"),
            "no_initial_scan": bool(default_of("no_initial_scan")),
            "first_line_mm": float(default_of("first_line_mm")),
            "line_height_mm": float(default_of("line_height_mm")),
            "margin_line_mm": float(default_of("margin_line_mm")),
            "margin_left_mm": float(default_of("margin_left_mm")),
            "margin_right_mm": float(default_of("margin_right_mm")),
            "margin_bottom_mm": float(default_of("margin_bottom_mm")),
        },
        # Backward-compatible top-level keys retained for existing API clients/tests.
        "font_slots": choices_of("font_slot") or list(FONT_SLOTS),
        "font_modes": choices_of("font_mode") or list(FONT_MODES),
        "font_presets": choices_of("font"),
        "slot_status": fm.slot_status(),
        "element_map": dict(fcfg.element_map),
        "fonts_dir": str(fcfg.fonts_dir),
        "inks": choices_of("ink"),
        "highlighters": choices_of("highlighter"),
        "papers": choices_of("paper"),
        "today": date.today().strftime("%Y-%m-%d"),
        "sample_md": DEFAULT_SAMPLE_MD,
    }


def _to_data_url(img: Image.Image, max_size: Optional[Tuple[int, int]] = None) -> str:
    work = img.resize(max_size, resample=Image.Resampling.BICUBIC) if max_size else img
    buf = io.BytesIO()
    work.save(buf, format="PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _opt_float(value: Any, fallback: float) -> float:
    if value in (None, ""):
        return fallback
    return float(value)


def _opt_int(value: Any) -> Optional[int]:
    if value in (None, ""):
        return None
    return int(value)


def _opt_str(value: Any) -> Optional[str]:
    if value is None:
        return None
    s = str(value).strip()
    return s or None


def _opt_path(value: Any) -> Optional[Path]:
    s = _opt_str(value)
    return Path(s) if s else None


class StudioState:
    """Thread-safe state managing rendered sessions, PDF exports, and optional folder watcher."""

    def __init__(self, offline: bool = False, font_config: Optional[Path] = None) -> None:
        self.offline = offline
        self.font_config = font_config
        self.lock = threading.Lock()
        self.sessions: Dict[str, Tuple[tempfile.TemporaryDirectory[str], List[Path], str, List[PageTextSections]]] = {}
        self.watcher_observer: Any = None
        self.watcher_handler: Any = None
        self.watcher_info: Dict[str, Any] = {"running": False, "watch_dir": "", "out_dir": "", "events": []}

    def cleanup_sessions(self) -> None:
        """Remove all temporary session spool directories from disk."""
        with self.lock:
            old_sessions = list(self.sessions.values())
            self.sessions.clear()
        for td, _, _, _ in old_sessions:
            try:
                td.cleanup()
            except Exception:
                pass

    def _build_layout(self, data: Dict[str, Any]) -> PaperLayout:
        schema = extract_cli_schema(self.font_config, self.offline)
        d = schema["cli_defaults"]
        paper_raw = str(data.get("paper") or d["paper"])
        return PaperLayout(
            preset=normalize_paper_preset(paper_raw),
            first_line_mm=_opt_float(data.get("first_line_mm"), d["first_line_mm"]),
            line_height_mm=_opt_float(data.get("line_height_mm"), d["line_height_mm"]),
            margin_line_mm=_opt_float(data.get("margin_line_mm"), d["margin_line_mm"]),
            left_margin_mm=_opt_float(data.get("margin_left_mm"), d["margin_left_mm"]),
            right_margin_mm=_opt_float(data.get("margin_right_mm"), d["margin_right_mm"]),
            bottom_margin_mm=_opt_float(data.get("margin_bottom_mm"), d["margin_bottom_mm"]),
        )

    def _build_config(
        self,
        data: Dict[str, Any],
        title_override: Optional[str] = None,
        base_dir: Optional[Path] = None,
    ) -> RenderConfig:
        layout = self._build_layout(data)
        slot_val = _opt_str(data.get("font_slot"))
        mode_val = str(data.get("font_mode") or "document")
        preset_val = str(data.get("font") or "neat")
        custom_font = _opt_path(data.get("custom_font"))
        cache_dir = _opt_path(data.get("cache_dir"))
        offline = bool(data.get("offline", self.offline))
        date_raw = data.get("date")
        date_text = None if date_raw in (None, "") else str(date_raw)

        return RenderConfig(
            font_preset=preset_val,
            font_slot=slot_val if slot_val in FONT_SLOTS else None,
            font_mode=mode_val if mode_val in FONT_MODES else "document",
            font_config=self.font_config,
            custom_font=custom_font,
            ink_preset=str(data.get("ink") or "dark_gel"),
            highlighter=resolve_highlighter_name(str(data.get("highlighter") or "yellow_pastel")),
            paper_preset=layout.preset,
            title=title_override if title_override is not None else _opt_str(data.get("title")),
            date_text=date_text,
            page_numbers=bool(data.get("page_numbers", False)),
            footer=bool(data.get("footer", True)),
            footer_text=_opt_str(data.get("footer_text")),
            red_headings=bool(data.get("red_headings", False)),
            circle_headers=bool(data.get("circle_headers", False)),
            scan_effect=bool(data.get("scan", False)),
            seed=_opt_int(data.get("seed")),
            font_size_px=_opt_int(data.get("font_size")),
            offline=offline,
            cache_dir=cache_dir,
            base_dir=base_dir,
            low_memory=bool(data.get("low_memory", False)),
            layout=layout,
        )

    def _make_font_manager(self, data: Dict[str, Any]) -> FontManager:
        return FontManager(
            cache_dir=_opt_path(data.get("cache_dir")),
            offline=bool(data.get("offline", self.offline)),
            config_path=self.font_config,
        )

    def render(self, data: Dict[str, Any]) -> Dict[str, Any]:
        text = str(data.get("markdown", ""))
        cfg = self._build_config(data)
        blocks = parse_markdown(text)
        fm = self._make_font_manager(data)
        renderer = HandwritingRenderer(cfg, font_manager=fm)
        spool_td = tempfile.TemporaryDirectory(prefix="handwrite_ui_spool_")
        try:
            page_paths, page_sections = renderer.render_blocks_to_spool(blocks, Path(spool_td.name))

            preview_png_path = _opt_path(data.get("preview_png_path"))
            save_preview_png = bool(data.get("preview_png", False))
            saved_png: Optional[str] = None
            if save_preview_png and preview_png_path is not None and page_paths:
                dest = preview_png_path.expanduser().resolve()
                dest.parent.mkdir(parents=True, exist_ok=True)
                with Image.open(page_paths[0]) as first_img:
                    first_img.convert("RGB").save(dest, format="PNG", optimize=True)
                saved_png = str(dest)

            data_urls: List[str] = []
            for p_path in page_paths:
                with Image.open(p_path) as page_img:
                    data_urls.append(_to_data_url(page_img, (1240, 1754)))
        except Exception:
            spool_td.cleanup()
            raise

        session_id = uuid.uuid4().hex[:12]
        evicted: List[tempfile.TemporaryDirectory[str]] = []
        with self.lock:
            while len(self.sessions) >= 3:
                old_key = next(iter(self.sessions))
                old_entry = self.sessions.pop(old_key, None)
                if old_entry is not None:
                    evicted.append(old_entry[0])
            self.sessions[session_id] = (spool_td, page_paths, cfg.title or "handwritten", page_sections)
        for old_td in evicted:
            try:
                old_td.cleanup()
            except Exception:
                pass

        fonts_used = {
            "body": renderer.body_rf.spec.display_name,
            "heading": renderer.heading_rf.spec.display_name,
            "code": renderer.code_rf.spec.display_name,
        }
        return {
            "session_id": session_id,
            "page_count": len(page_paths),
            "pages": data_urls,
            "fonts_used": fonts_used,
            "saved_preview_png": saved_png,
        }

    def export_pdf(self, data: Dict[str, Any]) -> Tuple[bytes, str, Optional[str]]:
        sid = str(data.get("session_id") or "")
        low_memory = bool(data.get("low_memory", False))
        with self.lock:
            cached = self.sessions.get(sid)
        if cached is not None:
            _, page_paths, title, page_sections = cached
            pdf_bytes = assemble_pdf_bytes(
                page_paths,
                title=title,
                page_sections=page_sections,
                delete_source_paths=False,
                low_memory=low_memory,
            )
        else:
            cfg = self._build_config(data)
            blocks = parse_markdown(str(data.get("markdown", "")))
            fm = self._make_font_manager(data)
            with tempfile.TemporaryDirectory(prefix="handwrite_ui_export_") as tmp_dir:
                page_paths, page_sections = HandwritingRenderer(cfg, font_manager=fm).render_blocks_to_spool(
                    blocks, Path(tmp_dir)
                )
                title = cfg.title or "handwritten"
                pdf_bytes = assemble_pdf_bytes(
                    page_paths,
                    title=title,
                    page_sections=page_sections,
                    delete_source_paths=True,
                    low_memory=low_memory,
                )

        saved_to: Optional[str] = None
        output_path = _opt_path(data.get("output"))
        if output_path is not None:
            dest = output_path.expanduser().resolve()
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(pdf_bytes)
            saved_to = str(dest)

        safe_name = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in title.lower()).strip("_") or "handwritten"
        return pdf_bytes, f"{safe_name}.pdf", saved_to

    def run_batch(self, data: Dict[str, Any]) -> Dict[str, Any]:
        batch_dir = _opt_path(data.get("batch_dir"))
        out_dir = _opt_path(data.get("out_dir")) or (batch_dir / "build" if batch_dir else None)
        if batch_dir is None or out_dir is None:
            raise ValueError("Provide a valid batch folder path.")
        if not batch_dir.expanduser().resolve().is_dir():
            raise ValueError(f"Batch directory not found: {batch_dir}")

        src_dir = batch_dir.expanduser().resolve()
        dest_dir = out_dir.expanduser().resolve()
        dest_dir.mkdir(parents=True, exist_ok=True)
        sources = sorted(
            p for p in src_dir.iterdir()
            if p.is_file() and p.suffix.lower() in cli.SUPPORTED_EXTENSIONS and not p.name.startswith(".")
        )
        fm = self._make_font_manager(data)
        rendered: List[str] = []
        for src in sources:
            title = _opt_str(data.get("title")) or src.stem.replace("_", " ").replace("-", " ").title()
            cfg = self._build_config(data, title_override=title, base_dir=src.parent)
            saved = cli.render_text_to_pdf(src.read_text(encoding="utf-8"), dest_dir / f"{src.stem}.pdf", cfg, font_manager=fm)
            rendered.append(str(saved))
        return {"count": len(rendered), "out_dir": str(dest_dir), "files": rendered}

    def start_watch(self, data: Dict[str, Any]) -> Dict[str, Any]:
        self.stop_watch()
        watch_dir = _opt_path(data.get("watch_dir"))
        if watch_dir is None:
            raise ValueError("Provide a watch folder path.")
        out_dir = _opt_path(data.get("out_dir")) or watch_dir
        debounce = _opt_float(data.get("debounce"), 0.8)
        no_initial = bool(data.get("no_initial_scan", False))
        fm = self._make_font_manager(data)
        # Validate fonts eagerly before starting watcher thread.
        cfg_probe = self._build_config(data)
        fm.resolve_element_slots(
            mode=cfg_probe.font_mode,
            active_slot=cfg_probe.font_slot,
            preset=cfg_probe.font_preset,
            custom_font=cfg_probe.custom_font,
        )

        def on_file(src_path: Path, pdf_target: Path) -> Path:
            title = _opt_str(data.get("title")) or src_path.stem.replace("_", " ").replace("-", " ").title()
            cfg = self._build_config(data, title_override=title, base_dir=src_path.parent)
            saved = cli.render_text_to_pdf(src_path.read_text(encoding="utf-8"), pdf_target, cfg, font_manager=fm)
            with self.lock:
                self.watcher_info["events"].append(f"{src_path.name} -> {saved.name}")
                self.watcher_info["events"] = self.watcher_info["events"][-15:]
            return saved

        obs, handler = start_folder_watcher(
            watch_dir=watch_dir,
            render_callback=on_file,
            output_dir=out_dir,
            debounce_seconds=debounce,
            process_existing_files=not no_initial,
        )
        with self.lock:
            self.watcher_observer = obs
            self.watcher_handler = handler
            self.watcher_info = {
                "running": True,
                "watch_dir": str(watch_dir.expanduser().resolve()),
                "out_dir": str(out_dir.expanduser().resolve()),
                "debounce": debounce,
                "no_initial_scan": no_initial,
                "events": [],
            }
        return dict(self.watcher_info)

    def stop_watch(self) -> Dict[str, Any]:
        with self.lock:
            obs = self.watcher_observer
            handler = self.watcher_handler
            self.watcher_observer = None
            self.watcher_handler = None
            self.watcher_info["running"] = False
            info = dict(self.watcher_info)
        if handler is not None:
            handler.cancel_pending()
        if obs is not None:
            obs.stop()
            obs.join(timeout=3)
        return info

    def validate_and_maybe_promote(self, data: Dict[str, Any]) -> Dict[str, Any]:
        font_path = _opt_path(data.get("validate_font"))
        if font_path is None:
            raise ValueError("Provide a .ttf/.otf font path to validate.")
        out_png = _opt_path(data.get("validate_out"))
        promote_slot = _opt_str(data.get("promote_slot"))

        tmp_png = out_png or (Path.cwd() / "out" / f"{font_path.stem}_validation.png")
        report = validate_font_file(font_path, output_image=tmp_png)
        promoted_path: Optional[str] = None
        if report.passed and promote_slot:
            promoted_path = str(promote_font_to_slot(font_path, promote_slot, config_path=self.font_config))
        preview_url = _to_data_url(Image.open(report.preview_image_path)) if report.preview_image_path else None
        return {
            "passed": report.passed,
            "report": report.format_text(),
            "missing_glyphs": report.missing_glyphs,
            "tofu_collisions": report.tofu_collisions,
            "filled_counters": report.filled_counters,
            "promoted_to": promoted_path,
            "preview_url": preview_url,
            "slot_status": self._make_font_manager(data).slot_status(),
        }

    def download_fonts(self, data: Dict[str, Any]) -> Dict[str, Any]:
        fm = self._make_font_manager(data)
        results = fm.download_all()
        return {"cache_dir": str(fm.cache_dir), "results": results, "slot_status": fm.slot_status()}

    def build_calibration_pdf(self, data: Dict[str, Any]) -> Tuple[bytes, str]:
        layout = self._build_layout(data)
        page = render_print_calibration_page(layout)
        try:
            pdf_bytes = assemble_pdf_bytes(
                [page],
                title="handwrite_studio A4 Print Calibration",
                subject="Pre-ruled notebook alignment grid (print at 100% Actual Size)",
                page_texts=["HANDWRITE STUDIO A4 PRINT CALIBRATION 100.0 mm scale check"],
            )
            data_url = _to_data_url(page, (1240, 1754))
            return pdf_bytes, data_url
        finally:
            page.close()


INDEX_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>handwrite_studio — Studio UI</title>
  <style>
    :root {
      --bg: #08080a;
      --surface: #0f0f14;
      --elevated: #17171f;
      --border: rgba(255,255,255,0.09);
      --border-hi: rgba(255,255,255,0.18);
      --text: #f2f1ed;
      --muted: #9898a6;
      --accent: #5b8def;
      --ok: #3ea86b;
      --err: #d9534f;
      --mono: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      --sans: -apple-system, BlinkMacSystemFont, "Segoe UI", Inter, sans-serif;
    }
    * { box-sizing: border-box; }
    html, body { margin: 0; height: 100%; background: var(--bg); color: var(--text); font-family: var(--sans); -webkit-font-smoothing: antialiased; }
    .app { display: grid; grid-template-columns: 490px minmax(0, 1fr); height: 100vh; }
    .sidebar { background: var(--surface); border-right: 1px solid var(--border); display: flex; flex-direction: column; overflow-y: auto; padding: 1rem 1.2rem; gap: 0.85rem; }
    .brand { display: flex; align-items: center; justify-content: space-between; border-bottom: 1px solid var(--border); padding-bottom: 0.7rem; }
    .brand h1 { margin: 0; font-family: var(--mono); font-size: 0.96rem; font-weight: 600; display: flex; align-items: center; gap: 0.55rem; }
    .brand-dot { width: 10px; height: 10px; border-radius: 2px; background: var(--accent); transform: rotate(12deg); }
    .badge { font-family: var(--mono); font-size: 0.7rem; color: var(--muted); border: 1px solid var(--border); padding: 0.16rem 0.48rem; border-radius: 4px; }
    .tabs { display: flex; gap: 0.3rem; background: var(--bg); border: 1px solid var(--border); padding: 3px; border-radius: 7px; }
    .tab-btn { flex: 1; background: transparent; border: none; color: var(--muted); font-size: 0.78rem; font-weight: 500; padding: 0.42rem 0.4rem; border-radius: 5px; cursor: pointer; }
    .tab-btn.active { background: var(--elevated); color: var(--text); }
    .tab-panel { display: none; flex-direction: column; gap: 0.78rem; }
    .tab-panel.active { display: flex; }
    .sec-title { font-size: 0.68rem; font-weight: 600; text-transform: uppercase; letter-spacing: 0.08em; color: var(--accent); margin: 0.15rem 0 -0.25rem; }
    label.lbl { display: block; font-size: 0.7rem; letter-spacing: 0.05em; text-transform: uppercase; color: var(--muted); margin-bottom: 0.28rem; }
    .row { display: grid; grid-template-columns: 1fr 1fr; gap: 0.65rem; }
    .row3 { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 0.55rem; }
    select, input[type="text"], input[type="number"], textarea {
      width: 100%; background: var(--bg); color: var(--text); border: 1px solid var(--border-hi);
      border-radius: 6px; padding: 0.44rem 0.58rem; font-family: var(--mono); font-size: 0.78rem; outline: none;
    }
    input[type="file"] { width: 100%; font-size: 0.76rem; color: var(--muted); }
    input[type="range"] { width: 100%; accent-color: var(--accent); }
    textarea { resize: vertical; min-height: 145px; line-height: 1.45; }
    select:focus, input:focus, textarea:focus { border-color: var(--accent); }
    .seg { display: flex; gap: 2px; background: var(--bg); border: 1px solid var(--border-hi); padding: 2px; border-radius: 6px; }
    .seg button { flex: 1; border: none; background: transparent; color: var(--muted); font-size: 0.76rem; padding: 0.36rem; border-radius: 4px; cursor: pointer; }
    .seg button.active { background: var(--elevated); color: var(--text); }
    .toggles { display: flex; flex-wrap: wrap; gap: 0.45rem 0.85rem; }
    .toggles label { display: inline-flex; align-items: center; gap: 0.36rem; font-size: 0.76rem; color: #d6d5ce; cursor: pointer; }
    .toggles input { accent-color: var(--accent); margin: 0; }
    details.accordion { background: var(--bg); border: 1px solid var(--border); border-radius: 7px; padding: 0.55rem 0.72rem; }
    details.accordion summary { cursor: pointer; font-size: 0.75rem; font-weight: 600; color: var(--muted); text-transform: uppercase; letter-spacing: 0.06em; }
    .geo-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 0.65rem 0.85rem; margin-top: 0.65rem; }
    .geo-head { display: flex; justify-content: space-between; font-family: var(--mono); font-size: 0.72rem; color: var(--muted); }
    .actions { display: grid; grid-template-columns: 1fr 1fr; gap: 0.55rem; }
    button.btn { border: 1px solid var(--border-hi); background: var(--elevated); color: var(--text); padding: 0.56rem 0.75rem; border-radius: 6px; font-size: 0.82rem; font-weight: 500; cursor: pointer; }
    button.btn-primary { background: var(--text); color: #0b0b0e; border-color: transparent; }
    button.btn-primary:hover { background: #ffffff; }
    button.btn:disabled { opacity: 0.45; cursor: wait; }
    .cmd-box { background: var(--bg); border: 1px solid var(--border); border-radius: 6px; padding: 0.6rem 0.72rem; font-family: var(--mono); font-size: 0.72rem; line-height: 1.55; color: #cfd1da; white-space: pre-wrap; overflow-wrap: break-word; word-break: normal; overflow-x: auto; margin: 0; }
    .status { font-family: var(--mono); font-size: 0.74rem; color: var(--muted); min-height: 1.1rem; }
    .status.ok { color: var(--ok); }
    .status.err { color: var(--err); }
    .slot-list { display: flex; flex-direction: column; gap: 0.35rem; font-family: var(--mono); font-size: 0.73rem; }
    .slot-row { display: flex; justify-content: space-between; padding: 0.38rem 0.55rem; background: var(--bg); border: 1px solid var(--border); border-radius: 5px; }
    .hidden { display: none !important; }
    .stage { display: flex; flex-direction: column; height: 100vh; overflow: hidden; }
    .toolbar { display: flex; align-items: center; justify-content: space-between; padding: 0.7rem 1.2rem; border-bottom: 1px solid var(--border); background: rgba(15,15,20,0.88); gap: 0.75rem; }
    .pager { display: inline-flex; align-items: center; gap: 0.55rem; font-family: var(--mono); font-size: 0.78rem; }
    .pager button { background: var(--elevated); color: var(--text); border: 1px solid var(--border-hi); border-radius: 5px; padding: 0.28rem 0.68rem; cursor: pointer; }
    .pager button:disabled { opacity: 0.35; cursor: not-allowed; }
    .font-meta { font-family: var(--mono); font-size: 0.72rem; color: var(--muted); }
    .viewport { flex: 1; overflow: auto; display: flex; flex-direction: column; align-items: center; gap: 1rem; padding: 1.4rem; background: radial-gradient(circle at top, #131319 0%, #08080a 65%); }
    .sheet { max-width: min(820px, 100%); width: auto; max-height: calc(100vh - 108px); border-radius: 3px; box-shadow: 0 28px 80px rgba(0,0,0,0.72), 0 0 0 1px rgba(255,255,255,0.08); display: block; }
    .val-card { max-width: 760px; width: 100%; border-radius: 6px; border: 1px solid var(--border-hi); }
    .empty { color: var(--muted); font-size: 0.9rem; margin-top: 22vh; }
    @media (max-width: 980px) { .app { grid-template-columns: 1fr; height: auto; } .stage { height: 78vh; } }
  </style>
</head>
<body>
  <div class="app">
    <aside class="sidebar">
      <div class="brand">
        <h1><span class="brand-dot"></span>handwrite_studio</h1>
        <span class="badge">CLI Wrapper</span>
      </div>

      <div class="tabs" role="tablist">
        <button type="button" class="tab-btn active" data-tab="render" id="tab_render">Main Render</button>
        <button type="button" class="tab-btn" data-tab="automation" id="tab_automation">Automation</button>
        <button type="button" class="tab-btn" data-tab="fonts" id="tab_fonts">Fonts &amp; Calibration</button>
      </div>

      <!-- TAB 1: MAIN RENDER -->
      <div class="tab-panel active" id="panel_render">
        <div class="sec-title">Input Source</div>
        <div class="seg" role="group">
          <button type="button" class="active" data-src="paste" id="src_paste">Paste</button>
          <button type="button" data-src="upload" id="src_upload">Upload</button>
          <button type="button" data-src="batch" id="src_batch">Batch (-b)</button>
        </div>
        <div id="box_upload" class="hidden">
          <label class="lbl" for="file_upload">Upload .md / .txt File</label>
          <input id="file_upload" type="file" accept=".md,.markdown,.txt" />
        </div>
        <div id="box_batch" class="hidden" >
          <div class="row">
            <div><label class="lbl" for="batch_dir">Batch Folder (-b)</label><input id="batch_dir" type="text" placeholder="./notes" /></div>
            <div><label class="lbl" for="batch_out_dir">Output Dir (--out-dir)</label><input id="batch_out_dir" type="text" placeholder="./build" /></div>
          </div>
        </div>
        <div id="box_markdown">
          <label class="lbl" for="markdown">Markdown Source</label>
          <textarea id="markdown" spellcheck="false"></textarea>
        </div>

        <div class="sec-title">Typography</div>
        <div class="row">
          <div><label class="lbl" for="font_mode">Font Mode</label><select id="font_mode"></select></div>
          <div><label class="lbl" for="font_slot">Font Slot</label><select id="font_slot"></select></div>
        </div>
        <div class="row3">
          <div><label class="lbl" for="font">Legacy --font</label><select id="font"></select></div>
          <div><label class="lbl" for="font_size">Size (px)</label><input id="font_size" type="number" placeholder="auto" /></div>
          <div><label class="lbl" for="seed">Seed</label><input id="seed" type="number" value="42" /></div>
        </div>
        <div><label class="lbl" for="custom_font">Custom Font Override (--custom-font)</label><input id="custom_font" type="text" placeholder="optional path to .ttf/.otf" /></div>

        <div class="sec-title">Ink &amp; Annotations</div>
        <div class="row">
          <div><label class="lbl" for="ink">Ink Preset</label><select id="ink"></select></div>
          <div><label class="lbl" for="highlighter">Highlighter</label><select id="highlighter"></select></div>
        </div>
        <div class="toggles">
          <label><input id="red_headings" type="checkbox" checked /> --red-headings</label>
          <label><input id="circle_headers" type="checkbox" /> --circle-headers</label>
          <label><input id="scan" type="checkbox" /> --scan</label>
        </div>

        <div class="sec-title">Paper &amp; Metadata</div>
        <div class="row">
          <div><label class="lbl" for="paper">Paper Preset</label><select id="paper"></select></div>
          <div><label class="lbl" for="date_text">Date (--date)</label><input id="date_text" type="text" /></div>
        </div>
        <div class="row">
          <div><label class="lbl" for="title">Title (--title)</label><input id="title" type="text" value="Web Java Day 1" /></div>
          <div><label class="lbl" for="footer_text">Footer Text</label><input id="footer_text" type="text" placeholder="defaults to title" /></div>
        </div>
        <div class="toggles">
          <label><input id="page_numbers" type="checkbox" checked /> --page-numbers</label>
          <label><input id="footer" type="checkbox" checked /> --footer</label>
          <label><input id="preview_png" type="checkbox" /> --preview-png</label>
        </div>

        <div class="row">
          <div><label class="lbl" for="output_path">Output PDF Path (-o)</label><input id="output_path" type="text" placeholder="optional server path" /></div>
          <div><label class="lbl" for="preview_png_path">Preview PNG Path</label><input id="preview_png_path" type="text" placeholder="out/page1.png" /></div>
        </div>

        <details class="accordion" id="geo_accordion">
          <summary>Page Geometry (mm)</summary>
          <div class="geo-grid" id="geo_grid"></div>
          <button type="button" class="btn" id="btn_reset_geo" style="margin-top:0.65rem;width:100%;">Reset Geometry Defaults</button>
        </details>

        <div class="actions">
          <button id="btn_render" class="btn btn-primary" type="button">Render Preview</button>
          <button id="btn_export" class="btn" type="button">Download PDF</button>
        </div>
        <div class="actions">
          <button id="btn_batch" class="btn hidden" type="button" style="grid-column:1 / -1;">Run Batch Folder Render</button>
          <button id="btn_dl_png" class="btn hidden" type="button" style="grid-column:1 / -1;">Download Page 1 PNG</button>
        </div>
        <pre class="cmd-box" id="cli_cmd"></pre>
      </div>

      <!-- TAB 2: AUTOMATION -->
      <div class="tab-panel" id="panel_automation">
        <div class="sec-title">Clipboard (--clipboard)</div>
        <button id="btn_clipboard" class="btn" type="button">Load System Clipboard into Editor</button>

        <div class="sec-title">Folder Watcher (--watch)</div>
        <div class="row">
          <div><label class="lbl" for="watch_dir">Watch Folder (-w)</label><input id="watch_dir" type="text" placeholder="./inbox" /></div>
          <div><label class="lbl" for="watch_out_dir">Output Dir (--out-dir)</label><input id="watch_out_dir" type="text" placeholder="./out" /></div>
        </div>
        <div class="row">
          <div><label class="lbl" for="debounce">Debounce (s)</label><input id="debounce" type="number" step="0.1" min="0.1" value="0.8" /></div>
          <div style="display:flex;align-items:flex-end;padding-bottom:0.4rem;">
            <label style="display:inline-flex;align-items:center;gap:0.4rem;font-size:0.78rem;"><input id="no_initial_scan" type="checkbox" /> --no-initial-scan</label>
          </div>
        </div>
        <div class="actions">
          <button id="btn_watch_start" class="btn btn-primary" type="button">Start Watcher</button>
          <button id="btn_watch_stop" class="btn" type="button">Stop Watcher</button>
        </div>
        <pre class="cmd-box" id="watch_status">Watcher stopped.</pre>
      </div>

      <!-- TAB 3: FONTS & CALIBRATION -->
      <div class="tab-panel" id="panel_fonts">
        <div class="sec-title">4-Slot Status (config/fonts.json)</div>
        <div class="slot-list" id="slot_list"></div>

        <div class="sec-title">Offline &amp; Cache</div>
        <div class="row">
          <div><label class="lbl" for="cache_dir">Cache Dir (--cache-dir)</label><input id="cache_dir" type="text" placeholder="default ~/.cache/..." /></div>
          <div style="display:flex;align-items:flex-end;padding-bottom:0.4rem;">
            <label style="display:inline-flex;align-items:center;gap:0.4rem;font-size:0.78rem;"><input id="offline" type="checkbox" /> --offline</label>
          </div>
        </div>
        <div class="actions">
          <button id="btn_download_fonts" class="btn" type="button">--download-fonts</button>
          <button id="btn_calibration" class="btn btn-primary" type="button">--print-calibration</button>
        </div>

        <div class="sec-title">Font Validation Gate</div>
        <div><label class="lbl" for="validate_font">Font Path (--validate-font)</label><input id="validate_font" type="text" placeholder="fonts/custom/myfont.ttf" /></div>
        <div class="row">
          <div><label class="lbl" for="validate_out">Card PNG (--validate-out)</label><input id="validate_out" type="text" placeholder="out/font_check.png" /></div>
          <div><label class="lbl" for="promote_slot">Promote Slot (optional)</label><select id="promote_slot"><option value="">-- none --</option></select></div>
        </div>
        <button id="btn_validate" class="btn btn-primary" type="button">Run Validation Gate</button>
        <pre class="cmd-box" id="val_report">No validation run yet.</pre>
      </div>

      <div id="status" class="status">Ready.</div>
    </aside>

    <main class="stage">
      <div class="toolbar">
        <div class="pager">
          <button id="btn_prev" type="button" disabled>&larr; Prev</button>
          <span id="page_label">Page 0 / 0</span>
          <button id="btn_next" type="button" disabled>Next &rarr;</button>
        </div>
        <div id="font_meta" class="font-meta"></div>
      </div>
      <div class="viewport">
        <img id="preview_img" class="sheet" alt="Rendered handwritten page preview" style="display:none" />
        <img id="val_img" class="val-card hidden" alt="Font validation gate card" />
        <div id="empty_msg" class="empty">Click &ldquo;Render Preview&rdquo; to inspect pages.</div>
      </div>
    </main>
  </div>

  <script>
    const state = {
      pages: [],
      index: 0,
      sessionId: null,
      srcMode: "paste",
      defaults: {},
      cliExecutable: "python3",
      cliProg: "handwrite_studio.py",
      uploadedName: "",
      activeTab: "render",
    };
    const $ = (id) => document.getElementById(id);

    const GEO_SPECS = [
      ["first_line_mm", "First line", 18, 60, 0.5],
      ["line_height_mm", "Line height", 5, 14, 0.5],
      ["margin_line_mm", "Margin rule", 8, 45, 0.5],
      ["margin_left_mm", "Left margin", 10, 50, 0.5],
      ["margin_right_mm", "Right margin", 8, 40, 0.5],
      ["margin_bottom_mm", "Bottom margin", 10, 40, 0.5],
    ];

    function setStatus(msg, cls = "") {
      const el = $("status");
      el.textContent = msg;
      el.className = "status " + cls;
    }

    function fillSelect(id, values, selected) {
      const sel = $(id);
      sel.innerHTML = "";
      for (const v of values) sel.add(new Option(v, v, false, v === selected));
    }

    function renderSlotStatus(slotStatus) {
      const box = $("slot_list");
      box.innerHTML = "";
      for (const [slot, info] of Object.entries(slotStatus || {})) {
        const div = document.createElement("div");
        div.className = "slot-row";
        div.innerHTML = `<span><strong>${slot}</strong>: ${info.file}</span><span>${info.custom_present ? "local" : "fallback:" + info.fallback_preset}</span>`;
        box.appendChild(div);
      }
    }

    function buildGeoSliders(defaults) {
      const grid = $("geo_grid");
      grid.innerHTML = "";
      for (const [key, label, min, max, step] of GEO_SPECS) {
        const val = defaults[key];
        const wrap = document.createElement("div");
        wrap.innerHTML = `
          <div class="geo-head"><span>${label}</span><span id="lbl_${key}">${val} mm</span></div>
          <input type="range" id="geo_${key}" min="${min}" max="${max}" step="${step}" value="${val}" />
        `;
        grid.appendChild(wrap);
        wrap.querySelector("input").addEventListener("input", (e) => {
          $("lbl_" + key).textContent = `${e.target.value} mm`;
          updateCliCommand();
        });
      }
    }

    function payload() {
      const out = {
        markdown: $("markdown").value,
        font_mode: $("font_mode").value,
        font_slot: $("font_slot").value,
        font: $("font").value,
        custom_font: $("custom_font").value,
        font_size: $("font_size").value === "" ? null : parseInt($("font_size").value, 10),
        ink: $("ink").value,
        highlighter: $("highlighter").value,
        red_headings: $("red_headings").checked,
        circle_headers: $("circle_headers").checked,
        paper: $("paper").value,
        title: $("title").value,
        date: $("date_text").value,
        footer: $("footer").checked,
        footer_text: $("footer_text").value,
        page_numbers: $("page_numbers").checked,
        scan: $("scan").checked,
        seed: $("seed").value === "" ? null : parseInt($("seed").value, 10),
        output: $("output_path").value,
        preview_png: $("preview_png").checked,
        preview_png_path: $("preview_png_path").value,
        batch_dir: $("batch_dir").value,
        out_dir: state.srcMode === "batch" ? $("batch_out_dir").value : $("watch_out_dir").value,
        watch_dir: $("watch_dir").value,
        debounce: parseFloat($("debounce").value || "0.8"),
        no_initial_scan: $("no_initial_scan").checked,
        offline: $("offline").checked,
        cache_dir: $("cache_dir").value,
        validate_font: $("validate_font").value,
        validate_out: $("validate_out").value,
        promote_slot: $("promote_slot").value,
      };
      for (const [key] of GEO_SPECS) out[key] = parseFloat($("geo_" + key).value);
      return out;
    }

    function quoteArg(val) {
      return `"${String(val).replace(/\\/g, "\\\\").replace(/"/g, '\\"')}"`;
    }

    function updateCliCommand() {
      const p = payload();
      const head = `${state.cliExecutable || "python3"} ${state.cliProg || "handwrite_studio.py"}`;
      const parts = [head];
      const watchDir = (p.watch_dir || "").trim();
      const valFont = (p.validate_font || "").trim();
      const cacheDir = (p.cache_dir || "").trim();

      if (state.activeTab === "automation" && watchDir) {
        parts.push(`--watch ${quoteArg(watchDir)}`);
        const watchOut = ($("watch_out_dir").value || "").trim();
        if (watchOut) parts.push(`--out-dir ${quoteArg(watchOut)}`);
        const defDebounce = state.defaults.debounce;
        if (!Number.isNaN(p.debounce) && defDebounce !== undefined && Math.abs(p.debounce - defDebounce) > 1e-6) {
          parts.push(`--debounce ${p.debounce}`);
        }
        if (p.no_initial_scan) parts.push("--no-initial-scan");
        if (p.offline) parts.push("--offline");
        if (cacheDir) parts.push(`--cache-dir ${quoteArg(cacheDir)}`);
      } else if (state.activeTab === "fonts" && valFont) {
        parts.push(`--validate-font ${quoteArg(valFont)}`);
        if ((p.validate_out || "").trim()) parts.push(`--validate-out ${quoteArg(p.validate_out.trim())}`);
        if (p.promote_slot) parts.push(`--promote-slot ${p.promote_slot}`);
        if (p.offline) parts.push("--offline");
        if (cacheDir) parts.push(`--cache-dir ${quoteArg(cacheDir)}`);
      } else {
        if (state.srcMode === "batch") {
          parts.push(`--batch ${quoteArg((p.batch_dir || "").trim() || "./notes")}`);
          const batchOut = ($("batch_out_dir").value || "").trim();
          if (batchOut) parts.push(`--out-dir ${quoteArg(batchOut)}`);
        } else if (state.srcMode === "upload") {
          parts.push(`--input ${quoteArg(state.uploadedName || "notes.md")}`);
        } else {
          parts.push('--input "notes.md"');
        }
        if ((p.output || "").trim()) parts.push(`--output ${quoteArg(p.output.trim())}`);
        parts.push(`--font-mode ${p.font_mode}`);
        if ((p.custom_font || "").trim()) parts.push(`--custom-font ${quoteArg(p.custom_font.trim())}`);
        else if (p.font_slot) parts.push(`--font-slot ${p.font_slot}`);
        if (p.font_size !== null && !Number.isNaN(p.font_size)) parts.push(`--font-size ${p.font_size}`);
        parts.push(`--ink ${p.ink}`);
        parts.push(`--highlighter ${p.highlighter}`);
        parts.push(`--paper ${p.paper}`);
        if ((p.title || "").trim()) parts.push(`--title ${quoteArg(p.title.trim())}`);
        const cleanDate = (p.date || "").trim();
        parts.push(`--date ${quoteArg(cleanDate)}`);
        if (p.page_numbers) parts.push("--page-numbers");
        if (p.footer) parts.push("--footer");
        if ((p.footer_text || "").trim()) parts.push(`--footer-text ${quoteArg(p.footer_text.trim())}`);
        if (p.red_headings) parts.push("--red-headings");
        if (p.circle_headers) parts.push("--circle-headers");
        if (p.scan) parts.push("--scan");
        if (p.offline) parts.push("--offline");
        if (cacheDir) parts.push(`--cache-dir ${quoteArg(cacheDir)}`);
        if (p.preview_png && (p.preview_png_path || "").trim()) {
          parts.push(`--preview-png ${quoteArg(p.preview_png_path.trim())}`);
        }
        if (p.seed !== null && !Number.isNaN(p.seed)) parts.push(`--seed ${p.seed}`);
        for (const [key] of GEO_SPECS) {
          const defVal = state.defaults[key];
          if (defVal !== undefined && Math.abs(p[key] - defVal) > 1e-6) {
            parts.push(`--${key.replace(/_/g, "-")} ${p[key]}`);
          }
        }
      }
      $("cli_cmd").textContent = parts.join(" \\\n  ");
    }

    function showPage(idx) {
      $("val_img").classList.add("hidden");
      if (!state.pages.length) {
        $("preview_img").style.display = "none";
        $("empty_msg").style.display = "block";
        $("page_label").textContent = "Page 0 / 0";
        $("btn_prev").disabled = true;
        $("btn_next").disabled = true;
        return;
      }
      state.index = Math.max(0, Math.min(state.pages.length - 1, idx));
      $("preview_img").src = state.pages[state.index];
      $("preview_img").style.display = "block";
      $("empty_msg").style.display = "none";
      $("page_label").textContent = `Page ${state.index + 1} / ${state.pages.length}`;
      $("btn_prev").disabled = state.index === 0;
      $("btn_next").disabled = state.index === state.pages.length - 1;
      $("btn_dl_png").classList.toggle("hidden", !$("preview_png").checked);
    }

    async function postJson(url, body) {
      const res = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      const ct = res.headers.get("Content-Type") || "";
      if (ct.includes("application/pdf")) {
        if (!res.ok) throw new Error("PDF request failed");
        return { pdfBlob: await res.blob(), res };
      }
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Request failed");
      return data;
    }

    async function renderPreview() {
      $("btn_render").disabled = true;
      setStatus("Rendering A4 pages...");
      try {
        const data = await postJson("/api/render", payload());
        state.pages = data.pages;
        state.sessionId = data.session_id;
        showPage(Math.min(state.index, state.pages.length - 1));
        $("font_meta").textContent = Object.entries(data.fonts_used).map(([k, v]) => `${k}: ${v}`).join("  |  ");
        setStatus(`Rendered ${data.page_count} page(s).` + (data.saved_preview_png ? ` Saved ${data.saved_preview_png}` : ""), "ok");
      } catch (e) { setStatus(e.message, "err"); }
      finally { $("btn_render").disabled = false; }
    }

    async function exportPdf() {
      $("btn_export").disabled = true;
      setStatus("Exporting 300 DPI PDF...");
      try {
        const body = Object.assign(payload(), { session_id: state.sessionId });
        const { pdfBlob } = await postJson("/api/export", body);
        const url = URL.createObjectURL(pdfBlob);
        const a = document.createElement("a");
        a.href = url;
        a.download = ($("title").value.trim().toLowerCase().replace(/[^a-z0-9]+/g, "_") || "handwritten") + ".pdf";
        document.body.appendChild(a); a.click(); a.remove();
        URL.revokeObjectURL(url);
        setStatus("Exported A4 PDF.", "ok");
      } catch (e) { setStatus(e.message, "err"); }
      finally { $("btn_export").disabled = false; }
    }

    async function init() {
      const cfg = await (await fetch("/api/config")).json();
      state.defaults = cfg.cli_defaults;
      state.cliExecutable = cfg.cli_executable || "python3";
      state.cliProg = cfg.cli_prog || "handwrite_studio.py";
      fillSelect("font_mode", cfg.cli_choices.font_mode, cfg.cli_defaults.font_mode);
      fillSelect("font_slot", cfg.cli_choices.font_slot, cfg.cli_defaults.font_slot);
      fillSelect("font", cfg.cli_choices.font, cfg.cli_defaults.font);
      fillSelect("ink", cfg.cli_choices.ink, cfg.cli_defaults.ink);
      fillSelect("highlighter", cfg.cli_choices.highlighter, cfg.cli_defaults.highlighter);
      fillSelect("paper", cfg.cli_choices.paper, cfg.cli_defaults.paper);
      const prom = $("promote_slot");
      for (const s of cfg.cli_choices.promote_slot) prom.add(new Option(s, s));
      $("date_text").value = cfg.today;
      $("markdown").value = cfg.sample_md;
      buildGeoSliders(cfg.cli_defaults);
      renderSlotStatus(cfg.slot_status);
      updateCliCommand();

      document.querySelectorAll(".tab-btn").forEach((btn) => btn.addEventListener("click", () => {
        document.querySelectorAll(".tab-btn, .tab-panel").forEach((el) => el.classList.remove("active"));
        btn.classList.add("active");
        state.activeTab = btn.dataset.tab;
        $("panel_" + btn.dataset.tab).classList.add("active");
        updateCliCommand();
      }));

      document.querySelectorAll("[data-src]").forEach((btn) => btn.addEventListener("click", () => {
        document.querySelectorAll("[data-src]").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.srcMode = btn.dataset.src;
        $("box_upload").classList.toggle("hidden", state.srcMode !== "upload");
        $("box_batch").classList.toggle("hidden", state.srcMode !== "batch");
        $("box_markdown").classList.toggle("hidden", state.srcMode === "batch");
        $("btn_batch").classList.toggle("hidden", state.srcMode !== "batch");
        updateCliCommand();
      }));

      $("file_upload").addEventListener("change", async (e) => {
        const f = e.target.files[0];
        if (!f) return;
        state.uploadedName = f.name;
        $("markdown").value = await f.text();
        updateCliCommand();
        setStatus(`Loaded ${f.name}`, "ok");
      });

      $("btn_reset_geo").addEventListener("click", () => { buildGeoSliders(state.defaults); updateCliCommand(); });
      $("btn_render").addEventListener("click", renderPreview);
      $("btn_export").addEventListener("click", exportPdf);
      $("btn_dl_png").addEventListener("click", () => {
        if (!state.pages.length) return;
        const a = document.createElement("a");
        a.href = state.pages[0]; a.download = "page_1.png"; a.click();
      });
      $("btn_prev").addEventListener("click", () => showPage(state.index - 1));
      $("btn_next").addEventListener("click", () => showPage(state.index + 1));

      $("btn_batch").addEventListener("click", async () => {
        try {
          setStatus("Running batch render...");
          const data = await postJson("/api/batch", payload());
          setStatus(`Batch rendered ${data.count} PDF(s) -> ${data.out_dir}`, "ok");
        } catch (e) { setStatus(e.message, "err"); }
      });

      $("btn_clipboard").addEventListener("click", async () => {
        try {
          const data = await postJson("/api/clipboard", {});
          $("markdown").value = data.text;
          setStatus("Loaded clipboard text.", "ok");
        } catch (e) { setStatus(e.message, "err"); }
      });

      $("btn_watch_start").addEventListener("click", async () => {
        try {
          const data = await postJson("/api/watch/start", payload());
          $("watch_status").textContent = JSON.stringify(data, null, 2);
          setStatus("Folder watcher running.", "ok");
        } catch (e) { setStatus(e.message, "err"); }
      });

      $("btn_watch_stop").addEventListener("click", async () => {
        try {
          const data = await postJson("/api/watch/stop", {});
          $("watch_status").textContent = JSON.stringify(data, null, 2);
          setStatus("Folder watcher stopped.");
        } catch (e) { setStatus(e.message, "err"); }
      });

      $("btn_download_fonts").addEventListener("click", async () => {
        try {
          setStatus("Caching fallback fonts...");
          const data = await postJson("/api/download-fonts", payload());
          renderSlotStatus(data.slot_status);
          $("val_report").textContent = Object.entries(data.results).map(([k, v]) => `${k}: ${v}`).join("\n");
          setStatus("Fonts cached.", "ok");
        } catch (e) { setStatus(e.message, "err"); }
      });

      $("btn_validate").addEventListener("click", async () => {
        try {
          setStatus("Running validation gate...");
          const data = await postJson("/api/validate-font", payload());
          $("val_report").textContent = data.report + (data.promoted_to ? `\nPromoted -> ${data.promoted_to}` : "");
          renderSlotStatus(data.slot_status);
          if (data.preview_url) {
            $("preview_img").style.display = "none";
            $("empty_msg").style.display = "none";
            $("val_img").src = data.preview_url;
            $("val_img").classList.remove("hidden");
          }
          setStatus(data.passed ? "Font passed validation gate." : "Font failed validation gate.", data.passed ? "ok" : "err");
        } catch (e) { setStatus(e.message, "err"); }
      });

      $("btn_calibration").addEventListener("click", async () => {
        try {
          setStatus("Generating calibration PDF...");
          const data = await postJson("/api/calibration", payload());
          if (data.preview_url) { state.pages = [data.preview_url]; showPage(0); }
          const a = document.createElement("a");
          a.href = "data:application/pdf;base64," + data.pdf_b64;
          a.download = "calibration_a4.pdf"; a.click();
          setStatus("Calibration sheet generated.", "ok");
        } catch (e) { setStatus(e.message, "err"); }
      });

      document.querySelectorAll(
        "#panel_render input, #panel_render select, #panel_render textarea, " +
        "#panel_automation input, #panel_automation select, " +
        "#panel_fonts input, #panel_fonts select"
      ).forEach((el) => { el.addEventListener("input", updateCliCommand); el.addEventListener("change", updateCliCommand); });
      $("preview_png").addEventListener("change", () => $("btn_dl_png").classList.toggle("hidden", !$("preview_png").checked || !state.pages.length));
      await renderPreview();
    }
    init().catch((e) => setStatus(e.message, "err"));
  </script>
</body>
</html>
"""


def create_server(
    host: str = "127.0.0.1",
    port: int = 8787,
    offline: bool = False,
    font_config: Optional[Path] = None,
) -> ThreadingHTTPServer:
    """Create a ThreadingHTTPServer wired to ``StudioState``."""
    state = StudioState(offline=offline, font_config=font_config)

    class Handler(BaseHTTPRequestHandler):
        def _send_json(self, code: int, payload: Dict[str, Any]) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            if self.path in ("/", "/index.html"):
                body = INDEX_HTML.encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path == "/api/config":
                self._send_json(HTTPStatus.OK, extract_cli_schema(font_config=font_config, offline=offline))
                return
            if self.path == "/api/watch/status":
                with state.lock:
                    self._send_json(HTTPStatus.OK, dict(state.watcher_info))
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            try:
                data = json.loads(raw.decode("utf-8"))
            except json.JSONDecodeError:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid JSON body"})
                return

            try:
                if self.path == "/api/render":
                    self._send_json(HTTPStatus.OK, state.render(data))
                    return
                if self.path == "/api/export":
                    pdf_bytes, filename, _ = state.export_pdf(data)
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "application/pdf")
                    self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
                    self.send_header("Content-Length", str(len(pdf_bytes)))
                    self.end_headers()
                    self.wfile.write(pdf_bytes)
                    return
                if self.path == "/api/batch":
                    self._send_json(HTTPStatus.OK, state.run_batch(data))
                    return
                if self.path == "/api/clipboard":
                    try:
                        text = pyperclip.paste()
                    except pyperclip.PyperclipException as exc:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Clipboard unavailable: {exc}"})
                        return
                    self._send_json(HTTPStatus.OK, {"text": text or ""})
                    return
                if self.path == "/api/watch/start":
                    self._send_json(HTTPStatus.OK, state.start_watch(data))
                    return
                if self.path == "/api/watch/stop":
                    self._send_json(HTTPStatus.OK, state.stop_watch())
                    return
                if self.path == "/api/download-fonts":
                    self._send_json(HTTPStatus.OK, state.download_fonts(data))
                    return
                if self.path == "/api/validate-font":
                    self._send_json(HTTPStatus.OK, state.validate_and_maybe_promote(data))
                    return
                if self.path == "/api/calibration":
                    pdf_bytes, preview_url = state.build_calibration_pdf(data)
                    self._send_json(
                        HTTPStatus.OK,
                        {"pdf_b64": base64.b64encode(pdf_bytes).decode("ascii"), "preview_url": preview_url},
                    )
                    return
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            except (FontUnavailableError, ValueError) as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            except Exception as exc:
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})

        def log_message(self, format: str, *args: object) -> None:
            return

    server = ThreadingHTTPServer((host, port), Handler)
    server._studio_state = state  # type: ignore[attr-defined]
    return server


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Start the local interactive studio UI for handwrite_studio.")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host address.")
    parser.add_argument("--port", type=int, default=8787, help="Bind TCP port.")
    parser.add_argument("--offline", action="store_true", help="Disable font downloads (use cached/local fonts only).")
    parser.add_argument("--font-config", type=Path, default=None, help="Path to fonts.json config.")
    args = parser.parse_args(argv)

    server = create_server(host=args.host, port=args.port, offline=args.offline, font_config=args.font_config)
    print(f"handwrite_studio UI running at http://{args.host}:{args.port} (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down studio server...")
    finally:
        server._studio_state.stop_watch()  # type: ignore[attr-defined]
        server._studio_state.cleanup_sessions()  # type: ignore[attr-defined]
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
