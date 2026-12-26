# handwrite_studio

Offline-capable A4 handwritten PDF studio (`handwrite_studio.py`) with 4-slot font configuration, JSP/Java-safe Markdown parsing, multiply-blended mildliner highlighters, scan shader, searchable invisible PDF text layer, batch/watch modes, print calibration, and a local page-by-page preview UI (`preview_app.py`).

## Install

```bash
python3 -m pip install -r requirements.txt
python3 handwrite_studio.py --download-fonts   # Optional: pre-cache fallback fonts for offline use
```

## Quick Start

```bash
# Single file (element mode routes body→blend, heading/quote→cursive, code→playpen)
py handwrite_studio.py --input tests/sample_jsp_notes.md \
  --font-slot blend --font-mode element --ink dark_gel --paper ruled \
  --title "C-DAC JSP Notes" --page-numbers --footer --scan \
  --output out/sample_jsp_notes.pdf --preview-png out/sample_jsp_page1.png

# Batch render a folder (leaves source files untouched)
py handwrite_studio.py --batch .\notes --out-dir .\build --ink dark_gel --paper ruled --footer

# Watch a folder (auto-renders new/modified .md/.txt files, moves sources to processed/)
py handwrite_studio.py --watch .\inbox --output-dir .\out --ink dark_gel --paper ruled

# Local live page-by-page preview UI (http://127.0.0.1:8787)
py preview_app.py --port 8787

# Validate a custom font before promoting it into config/fonts.json
py handwrite_studio.py --validate-font .\fonts\custom\anant_neat_blend.ttf --promote-slot blend
```

## CLI Flags

| Flag | Description |
| :--- | :--- |
| `--input <file>` / `--clipboard` | Render a `.md`/`.txt` file or clipboard text. |
| `--batch <dir>` | Batch-render all `.md`/`.markdown`/`.txt` files in `<dir>` to `--out-dir`. |
| `--watch <dir>` | Watch `<dir>` for new/modified files and archive processed sources to `<dir>/processed/`. |
| `--output <file.pdf>` | Output PDF path (auto-timestamped if omitted). |
| `--out-dir`, `--output-dir <dir>` | Output directory for `--batch` or `--watch`. |
| `--preview-png <file.png>` | Also export page 1 as PNG. |
| `--font-slot {blend,playpen,cursive,wildcard}` | Active slot from `config/fonts.json`. |
| `--font-mode {document,element}` | Single slot globally (`document`) or role-based routing (`element`). |
| `--font {neat,playpen,casual,cursive,fast_notes}` | Legacy preset selector; `--custom-font <ttf>` overrides directly. |
| `--ink {dark_gel,blue_ballpoint,black_fine,red_margin,...}` | Ink instrument preset (also keeps `fountain_blue`, `pencil_graphite`). |
| `--highlighter <preset>` | Default `==...==` marker (`yellow_pastel`, `green_mint`, `pink_soft`, `blue_sky`, `orange_warn`, `none`). |
| `--paper {ruled,unruled,plain,margin_only,grid,dotted}` | A4 300 DPI sheet preset (`unruled` aliases `plain`). |
| `--title <text>` / `--date <text>` | Header & footer metadata (`--date ""` hides date). |
| `--page-numbers` / `--footer` / `--footer-text <text>` | Top-right `Pg X/Y` box and/or bottom footer (`Page X of Y`). |
| `--red-headings` / `--circle-headers` | Crimson `#`/`##` headings and hand-circled H1 headers. |
| `--scan`, `--scan-effect` | Fine grain, vignette, `0.2°–0.5°` skew, light contrast compression. |
| `--seed <int>` / `--offline` | Reproducible jitter seed; disable network font downloads. |
| `--print-calibration` | Generate 1-page A4 millimeter alignment grid (print at 100% scale). |
| `--validate-font <ttf>` / `--validate-out <png>` / `--promote-slot <slot>` | Run cmap + `.notdef` + counter validation gate and optionally promote to slot. |

**Inline Markdown annotations**: `==highlight==`, `[hl:green]text[/hl]` (`yellow`/`green`/`pink`/`blue`/`orange`), `<u>underline</u>`, `__underline__`, `[circle]term[/circle]`, `①`–`⑧` lists, `>` callouts, pipe tables, and verbatim JSP/Java tags (`<jsp:useBean property="age" value="35" />`, `<%= myAge %>`).

## `config/fonts.json`

Maps 4 local slots under `./fonts/custom/` (with cached preset fallbacks when a custom `.ttf` is absent) plus `element_map` routing:

```json
{
  "fonts_dir": "./fonts/custom",
  "default_mode": "document",
  "default_slot": "blend",
  "slots": {
    "blend": { "file": "anant_neat_blend.ttf", "fallback_preset": "neat" },
    "playpen": { "file": "PlaypenSans-Regular.ttf", "fallback_preset": "playpen" },
    "cursive": { "file": "user_cursive.ttf", "fallback_preset": "cursive" },
    "wildcard": { "file": "wildcard.ttf", "fallback_preset": "casual" }
  },
  "element_map": {
    "body": "blend",
    "heading": "cursive",
    "blockquote": "cursive",
    "callout": "cursive",
    "code": "playpen"
  }
}
```

## Tests & Static Demo

```bash
python3 -m unittest discover -s tests -v
```

`tests/test_pdf_extraction_and_glyphs.py` verifies invisible PDF text extraction (`C-DAC`, JSP tags, header/footer `Page X of Y`), flags missing/corrupted glyphs on `tests/sample_cdac_jsp.md`, and tests `--batch --out-dir`. A zero-backend GitHub Pages demo lives in [`docs/`](docs/index.html).

## v2 Reader Polish (`feat/v2-reader-polish`)

This branch adds `--profile {screen,xerox,reader}`, deterministic JSP/Java/annotation token protection, block-cohesion guards (`keep_with_next`, atomic short code/directive/callout/diagram blocks, repeated table headers), toggleable `--section-dividers` / `--exam-trap-rails`, and `--qa-report [JSON_PATH]` (`--qa-strict` exits `3` on QA errors while keeping the PDF). See [`docs/v2_upgrade.md`](docs/v2_upgrade.md) for details and `3 Tr` QA limitations.
