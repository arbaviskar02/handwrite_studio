# handwrite_studio

Offline-capable Python CLI agent that converts Markdown notes, clipboard text, or watched folders into realistic **300 DPI A4 handwritten PDFs** with glyph-level physics, ink presets, technical Markdown formatting, highlighter strokes, print calibration for pre-ruled notebooks, and optional flatbed scan realism.

Includes a zero-backend static demo & interactive CLI builder in [`docs/`](docs/index.html) ready for GitHub Pages.

---

## Features

- **Flexible inputs**: `--input <file.md|txt>`, `--clipboard` (`pyperclip`), or `--watch <folder>` (debounced `watchdog` observer that renders incoming notes and moves processed source files to `<folder>/processed/`).
- **Deterministic realism**: `--seed <int>` guarantees identical baseline jitter (±1.5 px), glyph rotation (±1.2°), variable word spacing, subtle line drift, left-margin wave, and scan texture.
- **Auto-cached fonts & custom TTF support**: Downloads and atomically caches fonts on first run into `~/.cache/handwrite_studio/fonts` (`HANDWRITE_STUDIO_FONT_DIR` override) for:
  - `neat` — **Patrick Hand**
  - `casual` — **Caveat**
  - `cursive` — **Dancing Script** (with automatic **Kalam** fallback)
  - `fast_notes` — **Indie Flower**
  - `mono` — **Courier Prime** (falls back to system monospace or the active handwriting font offline)
  - `--custom-font <path.ttf>` — any local `.ttf` / `.otf` file
- **Ink presets & highlighter**:
  - `blue_ballpoint`, `dark_gel`, `fountain_blue`, `pencil_graphite` with pressure/opacity variation and subtle grain/bleed.
  - `==highlighted==` spans rendered behind ink using translucent hand-drawn `yellow` or `pink` marker strokes (`--highlighter`).
- **Technical Markdown formatting**:
  - `#` / `##` / `###` headings (scaled, optional `--red-headings` contrast, double/wavy/single hand-drawn underlines).
  - `-` / `*` unordered bullets (hand-drawn dots, dashes, open circles, nested indentation) and numbered lists (hand-drawn circled numbers).
  - Fenced code blocks (indented hand-sketched dashed box + monospace/neat fallback + language tab) and inline `` `code` ``.
  - `> Note:` and `> Important:` callouts (left-margin hand-drawn bracket and margin star).
  - Markdown pipe tables with alignments and slightly imperfect hand-drawn grid lines.
- **A4 @ 300 DPI paper & calibration**:
  - Presets: `ruled`, `margin_only`, `grid`, `dotted`, `plain`.
  - Metadata header/footer: `--title`, `--date` (defaults to today), `--page-numbers` in a hand-drawn top-right box.
  - `--print-calibration` — 1-page millimeter alignment sheet for printing onto pre-ruled notebooks.
  - `--scan-effect` — subtle paper grain texture, warm lighting gradient, and slight flatbed skew (off by default).

---

## Installation

Requires Python 3.10+.

```bash
git clone https://github.com/arbaviskar02/handwrite_studio.git
cd handwrite_studio
python3 -m pip install -r requirements.txt
```

Optional — pre-cache all built-in fonts once for completely offline usage:

```bash
python3 handwrite_studio.py --download-fonts
```

If a font is not cached and you are offline (or pass `--offline`), `handwrite_studio.py` exits with an actionable error listing the cache path and how to supply `--custom-font`.

---

## CLI Examples

### Render a Markdown file

```bash
python3 handwrite_studio.py \
  --input tests/sample_notes.md \
  --output out/os_notes.pdf \
  --font neat \
  --ink blue_ballpoint \
  --highlighter yellow \
  --paper ruled \
  --title "OS Study Notes" \
  --page-numbers \
  --red-headings \
  --seed 42
```

### Render from the clipboard

```bash
python3 handwrite_studio.py --clipboard --font casual --ink dark_gel --paper dotted --highlighter pink
```

*(On Linux, install `xclip` or `xsel` if clipboard access is unavailable in a headless session.)*

### Watch a folder for incoming notes

```bash
python3 handwrite_studio.py --watch ./inbox --output ./pdfs --font fast_notes --ink fountain_blue --page-numbers
```

Dropping `.md`, `.markdown`, or `.txt` files into `./inbox` triggers a debounced render (default `0.8s`), saves PDFs to `./pdfs`, and archives the source files into `./inbox/processed/`.

### Scanned-page effect

```bash
python3 handwrite_studio.py --input tests/sample_notes.md --paper ruled --ink pencil_graphite --scan-effect --seed 7
```

### Custom local font (fully offline)

```bash
python3 handwrite_studio.py --input notes.md --custom-font /path/to/MyHandwriting.ttf --offline
```

### Generate the print calibration sheet

```bash
python3 handwrite_studio.py --print-calibration --output calibration_a4.pdf
```

---

## Pre-Ruled Notebook Printing Workflow

1. **Generate and print the calibration page**:
   ```bash
   python3 handwrite_studio.py --print-calibration --output calibration.pdf
   ```
   Print `calibration.pdf` at **100% / Actual Size** (disable *Fit to Page* / *Shrink to Fit*). Verify with a ruler that the crimson horizontal check bar measures **exactly 100.0 mm**.
2. **Measure your notebook sheet**:
   Hold the calibration print behind one blank pre-ruled sheet against a window or lamp. Note:
   - `Y` (mm): distance from the top edge of the paper to the first body rule (`--first-line-mm`).
   - `PITCH` (mm): spacing between consecutive lines — typically `7.0` (College), `8.0` (Medium / A4 notebook), or `9.0` (Wide) (`--line-height-mm`).
   - `X` (mm): distance from the left edge to where text should begin (`--margin-left-mm`).
3. **Render ink-only output matched to your sheet**:
   ```bash
   python3 handwrite_studio.py \
     --input notes.md \
     --paper plain \
     --ink blue_ballpoint \
     --first-line-mm 34.0 \
     --line-height-mm 8.0 \
     --margin-left-mm 28.0 \
     --output ready_for_notebook.pdf
   ```
   *(Use `--paper margin_only` if your pre-ruled sheets do not already have a left margin rule.)*
4. **Load & print at 100% Actual Size**:
   Feed a test sheet top-edge first into the manual bypass tray, print page 1 to verify baseline alignment, then print the remaining pages.

---

## Shell Aliases

### Bash / Zsh (`~/.bashrc` or `~/.zshrc`)

```bash
alias hw='python3 /path/to/handwrite_studio/handwrite_studio.py'
alias hwclip='python3 /path/to/handwrite_studio/handwrite_studio.py --clipboard --paper ruled --ink blue_ballpoint --page-numbers'
alias hwwatch='python3 /path/to/handwrite_studio/handwrite_studio.py --watch ~/Notes/inbox --output ~/Notes/handwritten_pdfs'
alias hwcal='python3 /path/to/handwrite_studio/handwrite_studio.py --print-calibration --output calibration_a4.pdf'
```

### PowerShell (`$PROFILE`)

```powershell
function hw { python "C:\path\to\handwrite_studio\handwrite_studio.py" @args }
function hwclip { python "C:\path\to\handwrite_studio\handwrite_studio.py" --clipboard --paper ruled --ink blue_ballpoint --page-numbers @args }
function hwwatch { python "C:\path\to\handwrite_studio\handwrite_studio.py" --watch "$HOME\Notes\inbox" --output "$HOME\Notes\handwritten_pdfs" @args }
function hwcal { python "C:\path\to\handwrite_studio\handwrite_studio.py" --print-calibration --output calibration_a4.pdf }
```

---

## Project Structure

```text
handwrite_studio/
├── handwrite_studio.py        # Main CLI entrypoint
├── requirements.txt           # Exact runtime dependencies
├── src/
│   ├── fonts.py               # Auto-download, caching, variable weights, offline errors
│   ├── md_parser.py           # Markdown technical block & inline span parser
│   ├── paper.py               # A4 300 DPI presets, scan effect, calibration sheet
│   ├── pdf_builder.py         # ReportLab A4 PDF assembler
│   ├── physics.py             # Glyph jitter, rotation, drift, margin wave, ink & highlighter
│   ├── renderer.py            # Multi-page layout and layered RGBA compositor
│   └── watcher.py             # Debounced watchdog folder observer
├── tests/
│   ├── sample_notes.md        # Sample technical notes exercising all formatters
│   └── test_handwrite_studio.py
└── docs/                      # Zero-backend GitHub Pages demo & interactive CLI builder
    ├── index.html
    ├── styles.css
    ├── app.js
    └── assets/                # Authentic rendered previews from handwrite_studio.py
```

---

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```
