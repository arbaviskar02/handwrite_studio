#!/usr/bin/env python3
"""Lightweight local page-by-page preview & PDF export UI for handwrite_studio."""

from __future__ import annotations

import argparse
import base64
import io
import json
import threading
import uuid
from datetime import date
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PIL import Image

from src.effects import HIGHLIGHTER_PRESETS, INK_PRESETS, resolve_highlighter_name
from src.fonts import FONT_MODES, FONT_SLOTS, FontManager, FontUnavailableError
from src.paper import PAPER_CHOICES, PaperLayout, normalize_paper_preset
from src.parser import parse_markdown
from src.pdf_builder import assemble_pdf_bytes
from src.renderer import HandwritingRenderer, RenderConfig

DEFAULT_SAMPLE_MD = """# JSP Beans & Request Lifecycle

Study guide covering ==demand-scoped beans== and [hl:green]clean scriptlet syntax[/hl] with <u>wobbly underlines</u>.

## Key Steps

① Instantiate or locate the bean using `<jsp:useBean property="age" value="35" />`.
② Read attributes safely via `<%= myAge %>` or [circle]EL expressions[/circle].
③ Keep business logic out of view templates for __cleaner maintenance__.

> Note: Always escape user-supplied strings before echoing them back in HTML.

```jsp
<jsp:useBean id="person" class="com.demo.Person" scope="request" />
<jsp:setProperty name="person" property="age" value="35" />
<p>Age: <%= person.getAge() %></p>
```

> Important: Test new fonts with [hl:orange]--validate-font[/hl] before promoting into a slot.
"""

INDEX_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>handwrite_studio — Local Preview Studio</title>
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
    html, body {
      margin: 0;
      height: 100%;
      background: var(--bg);
      color: var(--text);
      font-family: var(--sans);
      -webkit-font-smoothing: antialiased;
    }
    .app {
      display: grid;
      grid-template-columns: 440px minmax(0, 1fr);
      height: 100vh;
    }
    .sidebar {
      background: var(--surface);
      border-right: 1px solid var(--border);
      display: flex;
      flex-direction: column;
      overflow-y: auto;
      padding: 1.15rem 1.25rem;
      gap: 0.95rem;
    }
    .brand {
      display: flex;
      align-items: center;
      justify-content: space-between;
      border-bottom: 1px solid var(--border);
      padding-bottom: 0.75rem;
    }
    .brand h1 {
      margin: 0;
      font-family: var(--mono);
      font-size: 0.96rem;
      font-weight: 600;
      display: flex;
      align-items: center;
      gap: 0.55rem;
    }
    .brand-dot {
      width: 10px;
      height: 10px;
      border-radius: 2px;
      background: var(--accent);
      transform: rotate(12deg);
    }
    .badge {
      font-family: var(--mono);
      font-size: 0.7rem;
      color: var(--muted);
      border: 1px solid var(--border);
      padding: 0.16rem 0.48rem;
      border-radius: 4px;
    }
    label.lbl {
      display: block;
      font-size: 0.72rem;
      letter-spacing: 0.06em;
      text-transform: uppercase;
      color: var(--muted);
      margin-bottom: 0.34rem;
    }
    .row {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 0.72rem;
    }
    select, input[type="text"], input[type="number"], textarea {
      width: 100%;
      background: var(--bg);
      color: var(--text);
      border: 1px solid var(--border-hi);
      border-radius: 6px;
      padding: 0.48rem 0.62rem;
      font-family: var(--mono);
      font-size: 0.8rem;
      outline: none;
    }
    textarea {
      resize: vertical;
      min-height: 220px;
      line-height: 1.48;
    }
    select:focus, input:focus, textarea:focus { border-color: var(--accent); }
    .toggles {
      display: flex;
      flex-wrap: wrap;
      gap: 0.5rem 0.95rem;
      padding-top: 0.15rem;
    }
    .toggles label {
      display: inline-flex;
      align-items: center;
      gap: 0.4rem;
      font-size: 0.8rem;
      color: #d6d5ce;
      cursor: pointer;
    }
    .toggles input { accent-color: var(--accent); }
    .actions {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 0.65rem;
    }
    button.btn {
      border: 1px solid var(--border-hi);
      background: var(--elevated);
      color: var(--text);
      padding: 0.64rem 0.85rem;
      border-radius: 6px;
      font-size: 0.86rem;
      font-weight: 500;
      cursor: pointer;
      transition: background 140ms ease, opacity 140ms ease;
    }
    button.btn-primary {
      background: var(--text);
      color: #0b0b0e;
      border-color: transparent;
    }
    button.btn-primary:hover { background: #ffffff; }
    button.btn:disabled { opacity: 0.5; cursor: wait; }
    .status {
      font-family: var(--mono);
      font-size: 0.74rem;
      color: var(--muted);
      min-height: 1.2rem;
    }
    .status.ok { color: var(--ok); }
    .status.err { color: var(--err); }
    .stage {
      display: flex;
      flex-direction: column;
      height: 100vh;
      overflow: hidden;
    }
    .toolbar {
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 0.72rem 1.25rem;
      border-bottom: 1px solid var(--border);
      background: rgba(15,15,20,0.85);
    }
    .pager {
      display: inline-flex;
      align-items: center;
      gap: 0.6rem;
      font-family: var(--mono);
      font-size: 0.8rem;
    }
    .pager button {
      background: var(--elevated);
      color: var(--text);
      border: 1px solid var(--border-hi);
      border-radius: 5px;
      padding: 0.3rem 0.7rem;
      cursor: pointer;
    }
    .pager button:disabled { opacity: 0.35; cursor: not-allowed; }
    .font-meta {
      font-family: var(--mono);
      font-size: 0.74rem;
      color: var(--muted);
    }
    .viewport {
      flex: 1;
      overflow: auto;
      display: flex;
      align-items: flex-start;
      justify-content: center;
      padding: 1.6rem;
      background: radial-gradient(circle at top, #131319 0%, #08080a 65%);
    }
    .sheet {
      max-width: min(820px, 100%);
      width: auto;
      max-height: calc(100vh - 108px);
      border-radius: 3px;
      box-shadow: 0 28px 80px rgba(0,0,0,0.72), 0 0 0 1px rgba(255,255,255,0.08);
      display: block;
    }
    .empty {
      color: var(--muted);
      font-size: 0.92rem;
      margin-top: 25vh;
    }
    @media (max-width: 960px) {
      .app { grid-template-columns: 1fr; height: auto; }
      .stage { height: 78vh; }
    }
  </style>
</head>
<body>
  <div class="app">
    <aside class="sidebar">
      <div class="brand">
        <h1><span class="brand-dot"></span>handwrite_studio</h1>
        <span class="badge">A4 &middot; 300 DPI</span>
      </div>

      <div class="row">
        <div>
          <label class="lbl" for="font_slot">Font Slot</label>
          <select id="font_slot"></select>
        </div>
        <div>
          <label class="lbl" for="font_mode">Font Mode</label>
          <select id="font_mode">
            <option value="document">document (single)</option>
            <option value="element" selected>element (blend+cursive+playpen)</option>
          </select>
        </div>
      </div>

      <div class="row">
        <div>
          <label class="lbl" for="ink">Ink Preset</label>
          <select id="ink"></select>
        </div>
        <div>
          <label class="lbl" for="highlighter">Highlighter</label>
          <select id="highlighter"></select>
        </div>
      </div>

      <div class="row">
        <div>
          <label class="lbl" for="paper">Paper Style</label>
          <select id="paper"></select>
        </div>
        <div>
          <label class="lbl" for="seed">Seed</label>
          <input id="seed" type="number" value="42" />
        </div>
      </div>

      <div class="row">
        <div>
          <label class="lbl" for="title">Header Title</label>
          <input id="title" type="text" value="JSP Study Notes" />
        </div>
        <div>
          <label class="lbl" for="date_text">Date</label>
          <input id="date_text" type="text" />
        </div>
      </div>

      <div class="toggles">
        <label><input id="scan" type="checkbox" checked /> Scan shader</label>
        <label><input id="page_numbers" type="checkbox" checked /> Page numbers</label>
        <label><input id="red_headings" type="checkbox" checked /> Red headings</label>
        <label><input id="circle_headers" type="checkbox" /> Circle H1</label>
      </div>

      <div>
        <label class="lbl" for="markdown">Markdown Source</label>
        <textarea id="markdown" spellcheck="false"></textarea>
      </div>

      <div class="actions">
        <button id="btn_render" class="btn btn-primary" type="button">Render Preview</button>
        <button id="btn_export" class="btn" type="button">Export PDF</button>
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
        <div id="empty_msg" class="empty">Click &ldquo;Render Preview&rdquo; to inspect pages.</div>
      </div>
    </main>
  </div>

  <script>
    const state = { pages: [], index: 0, sessionId: null };
    const $ = (id) => document.getElementById(id);

    function setStatus(msg, cls = "") {
      const el = $("status");
      el.textContent = msg;
      el.className = "status " + cls;
    }

    function payload() {
      return {
        markdown: $("markdown").value,
        font_slot: $("font_slot").value,
        font_mode: $("font_mode").value,
        ink: $("ink").value,
        highlighter: $("highlighter").value,
        paper: $("paper").value,
        seed: $("seed").value === "" ? null : parseInt($("seed").value, 10),
        title: $("title").value,
        date: $("date_text").value,
        scan: $("scan").checked,
        page_numbers: $("page_numbers").checked,
        red_headings: $("red_headings").checked,
        circle_headers: $("circle_headers").checked,
      };
    }

    function showPage(idx) {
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
    }

    async function renderPreview() {
      $("btn_render").disabled = true;
      setStatus("Rendering A4 pages...");
      try {
        const res = await fetch("/api/render", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload()),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || "Render failed");
        state.pages = data.pages;
        state.sessionId = data.session_id;
        showPage(Math.min(state.index, state.pages.length - 1));
        $("font_meta").textContent = Object.entries(data.fonts_used)
          .map(([k, v]) => `${k}: ${v}`)
          .join("  |  ");
        setStatus(`Rendered ${data.page_count} page(s).`, "ok");
      } catch (err) {
        setStatus(err.message, "err");
      } finally {
        $("btn_render").disabled = false;
      }
    }

    async function exportPdf() {
      $("btn_export").disabled = true;
      setStatus("Building 300 DPI PDF...");
      try {
        const body = Object.assign(payload(), { session_id: state.sessionId });
        const res = await fetch("/api/export", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        });
        if (!res.ok) {
          const data = await res.json().catch(() => ({}));
          throw new Error(data.error || "Export failed");
        }
        const blob = await res.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = ($("title").value.trim().toLowerCase().replace(/[^a-z0-9]+/g, "_") || "handwritten") + ".pdf";
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(url);
        setStatus("Exported A4 PDF.", "ok");
      } catch (err) {
        setStatus(err.message, "err");
      } finally {
        $("btn_export").disabled = false;
      }
    }

    async function init() {
      const res = await fetch("/api/config");
      const cfg = await res.json();
      for (const slot of cfg.font_slots) {
        const info = cfg.slot_status[slot];
        const tag = info.custom_present ? "custom" : `fallback: ${info.fallback_preset}`;
        $("font_slot").add(new Option(`${slot} (${tag})`, slot, false, slot === "blend"));
      }
      for (const ink of cfg.inks) {
        $("ink").add(new Option(ink, ink, false, ink === "dark_gel"));
      }
      for (const hl of cfg.highlighters) {
        $("highlighter").add(new Option(hl, hl, false, hl === "yellow_pastel"));
      }
      for (const p of cfg.papers) {
        $("paper").add(new Option(p, p, false, p === "ruled"));
      }
      $("date_text").value = cfg.today;
      $("markdown").value = cfg.sample_md;
      $("btn_render").addEventListener("click", renderPreview);
      $("btn_export").addEventListener("click", exportPdf);
      $("btn_prev").addEventListener("click", () => showPage(state.index - 1));
      $("btn_next").addEventListener("click", () => showPage(state.index + 1));
      await renderPreview();
    }
    init().catch((err) => setStatus(err.message, "err"));
  </script>
</body>
</html>
"""


class StudioState:
    """Thread-safe in-memory cache of the most recent rendered preview pages."""

    def __init__(self, offline: bool = False, font_config: Optional[Path] = None) -> None:
        self.offline = offline
        self.font_config = font_config
        self.lock = threading.Lock()
        self.sessions: Dict[str, Tuple[List[Image.Image], str]] = {}

    def _build_config(self, data: Dict[str, object]) -> RenderConfig:
        paper_raw = str(data.get("paper", "ruled"))
        hl_raw = str(data.get("highlighter", "yellow_pastel"))
        ink_raw = str(data.get("ink", "dark_gel"))
        slot_raw = str(data.get("font_slot", "blend"))
        mode_raw = str(data.get("font_mode", "element"))
        seed_val = data.get("seed")
        seed = int(seed_val) if seed_val not in (None, "") else None
        title = str(data.get("title", "")).strip() or None
        date_text = str(data.get("date", "")).strip() or None
        return RenderConfig(
            font_slot=slot_raw if slot_raw in FONT_SLOTS else "blend",
            font_mode=mode_raw if mode_raw in FONT_MODES else "document",
            font_config=self.font_config,
            ink_preset=ink_raw,
            highlighter=resolve_highlighter_name(hl_raw),
            paper_preset=normalize_paper_preset(paper_raw),
            title=title,
            date_text=date_text,
            page_numbers=bool(data.get("page_numbers", False)),
            footer=bool(data.get("footer", True)),
            red_headings=bool(data.get("red_headings", False)),
            circle_headers=bool(data.get("circle_headers", False)),
            scan_effect=bool(data.get("scan", False)),
            seed=seed,
            offline=self.offline,
            layout=PaperLayout(preset=normalize_paper_preset(paper_raw)),
        )

    def render(self, data: Dict[str, object]) -> Dict[str, object]:
        text = str(data.get("markdown", ""))
        cfg = self._build_config(data)
        blocks = parse_markdown(text)
        fm = FontManager(offline=self.offline, config_path=self.font_config)
        renderer = HandwritingRenderer(cfg, font_manager=fm)
        pages, page_sections = renderer.render_blocks_with_sections(blocks)

        session_id = uuid.uuid4().hex[:12]
        with self.lock:
            # Keep only the 3 most recent sessions in memory.
            if len(self.sessions) >= 3:
                oldest = next(iter(self.sessions))
                self.sessions.pop(oldest, None)
            self.sessions[session_id] = (pages, cfg.title or "handwritten", page_sections)

        data_urls: List[str] = []
        for page in pages:
            thumb = page.resize((1240, 1754), resample=Image.Resampling.BICUBIC)
            buf = io.BytesIO()
            thumb.save(buf, format="PNG", optimize=True)
            encoded = base64.b64encode(buf.getvalue()).decode("ascii")
            data_urls.append(f"data:image/png;base64,{encoded}")

        fonts_used = {
            "body": renderer.body_rf.spec.display_name,
            "heading": renderer.heading_rf.spec.display_name,
            "code": renderer.code_rf.spec.display_name,
        }
        return {
            "session_id": session_id,
            "page_count": len(pages),
            "pages": data_urls,
            "fonts_used": fonts_used,
        }

    def export_pdf(self, data: Dict[str, object]) -> Tuple[bytes, str]:
        sid = str(data.get("session_id") or "")
        with self.lock:
            cached = self.sessions.get(sid)
        if cached is not None:
            pages, title, page_sections = cached
        else:
            cfg = self._build_config(data)
            blocks = parse_markdown(str(data.get("markdown", "")))
            fm = FontManager(offline=self.offline, config_path=self.font_config)
            pages, page_sections = HandwritingRenderer(cfg, font_manager=fm).render_blocks_with_sections(blocks)
            title = cfg.title or "handwritten"
        pdf_bytes = assemble_pdf_bytes(pages, title=title, page_sections=page_sections)
        safe_name = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in title.lower()).strip("_") or "handwritten"
        return pdf_bytes, f"{safe_name}.pdf"


def create_server(
    host: str = "127.0.0.1",
    port: int = 8787,
    offline: bool = False,
    font_config: Optional[Path] = None,
) -> ThreadingHTTPServer:
    """Create a ThreadingHTTPServer wired to ``StudioState``."""
    state = StudioState(offline=offline, font_config=font_config)

    class Handler(BaseHTTPRequestHandler):
        def _send_json(self, code: int, payload: Dict[str, object]) -> None:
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
                fm = FontManager(offline=offline, config_path=font_config)
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "font_slots": list(FONT_SLOTS),
                        "slot_status": fm.slot_status(),
                        "inks": list(INK_PRESETS.keys()),
                        "highlighters": list(HIGHLIGHTER_PRESETS.keys()),
                        "papers": list(PAPER_CHOICES),
                        "today": date.today().strftime("%Y-%m-%d"),
                        "sample_md": DEFAULT_SAMPLE_MD,
                    },
                )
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
                    pdf_bytes, filename = state.export_pdf(data)
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "application/pdf")
                    self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
                    self.send_header("Content-Length", str(len(pdf_bytes)))
                    self.end_headers()
                    self.wfile.write(pdf_bytes)
                    return
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            except (FontUnavailableError, ValueError) as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            except Exception as exc:
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})

        def log_message(self, format: str, *args: object) -> None:
            return

    return ThreadingHTTPServer((host, port), Handler)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Start the local interactive page-by-page preview UI for handwrite_studio.")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host address.")
    parser.add_argument("--port", type=int, default=8787, help="Bind TCP port.")
    parser.add_argument("--offline", action="store_true", help="Disable font downloads (use cached/local fonts only).")
    parser.add_argument("--font-config", type=Path, default=None, help="Path to fonts.json config.")
    args = parser.parse_args(argv)

    server = create_server(host=args.host, port=args.port, offline=args.offline, font_config=args.font_config)
    print(f"handwrite_studio preview studio running at http://{args.host}:{args.port} (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down preview server...")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
