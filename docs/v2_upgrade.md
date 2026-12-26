# `handwrite_studio` v2 Upgrade (`feat/v2-reader-polish`)

This branch upgrades `handwrite_studio` with deterministic technical-token protection, block-cohesion guards, a revision-oriented `--profile reader` preset, optional visual accents, and a post-render `--qa-report` auditor — while keeping existing CLI flags, font slots, `config/fonts.json`, `requirements.txt`, and low-memory per-page disk spooling unchanged.

## Profiles (`--profile`)

Existing CLI flags remain backward-compatible, and explicit flags always override profile defaults (e.g., `--profile reader --ink dark_gel`).

| Profile | Paper | Ink | Highlighter | Headings | Section Dividers | Exam Trap Rails | Scan | Geometry |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `screen` | `ruled` | `dark_gel` | `yellow_pastel` | Red | Off | On | Off | `34mm` top, `8.0mm` line height |
| `xerox` | `plain` | `black_fine` | `none` | Ink | Off | On | On | `32mm` top, `8.0mm` line height |
| `reader` | `margin_only` | `black_fine` | `yellow_pastel` | Red | On (subtle H2 rule) | On | Off | `32mm` top, `7.6mm` line height, `48px` font, `24/18/18mm` L/R/B margins |

```bash
python3 handwrite_studio.py --input notes.md --profile reader --qa-report out/notes_qa.json --output out/notes.pdf
```

## New v2 CLI Flags

| Flag | Description |
| :--- | :--- |
| `--profile {screen,xerox,reader}` | Apply bundled paper, ink, geometry, and v2 polish defaults. Explicit CLI flags override any profile field. |
| `--section-dividers` / `--no-section-dividers` | Toggle subtle hand-drawn divider rules above H2 sections (enabled by default in `reader`). |
| `--exam-trap-rails` / `--no-exam-trap-rails` | Toggle crimson double-stroke left-rail accent bars and margin `!` diamond badges on `Exam Trap` blocks (enabled in all three profiles). |
| `--qa-report [JSON_PATH]` | Run post-render QA audit against the source Markdown. Prints summary to stdout, and writes JSON when a file path is given. |
| `--qa-strict` | Exit with status code `3` when `--qa-report` reports any `error`-severity finding. Valid PDF output is still written to disk. |

## Architecture Upgrades

### 1. Deterministic Pre-Parse Token Protection (`src/parser.py`)
Before inline Markdown scanning (`LINK_RE`, bold/italic emphasis, highlights), `_protect_inline_tokens()` masks high-risk tokens with private sentinels and restores them after parsing:
- Backtick inline code spans
- Escaped and unescaped JSP tags (`<%= ... %>`, `<%! ... %>`, `<%@ ... %>`, `<% ... %>`)
- Java/Spring/Jakarta annotations (`@Entity`, `@OneToMany(mappedBy = "owner")`, `@JoinColumn(name = "dept_id")`)
- Java generics (`JpaRepository<Doctor, Integer>`, nested `ResponseEntity<List<Doctor>>`)
- Unclosed leading-underscore methods (`_jspService()`) while preserving balanced italics (`_service()_`)
- Known high-risk identifiers (`jspInit()`, `setMaxInactiveInterval()`, `isThreadSafe`, `ResponseEntity`, etc.)

Additional parser guarantees:
- Explicit ordered list markers (`1.`, `2.`, `3.`, ...) remain plain (`circled=False`); circled digits (`①`–`⑧`) are only emitted when present in source.
- Standalone/orphaned fence-language labels (`jsp`, `rjsp`, `java`, `html`, `text`, `diagram`, `mindmap`) are stripped before block emission.
- `Exam Trap` blocks (both `> Exam Trap:` blockquotes and standalone `Exam Trap:` lines) carry `is_exam_trap=True` and extracted numeric metadata for styling and QA checks.

### 2. Block Cohesion & Visual Polish (`src/renderer.py`, `src/paper.py`)
- Short code blocks, JSP directives, and native diagrams stay atomic across page breaks whenever they fit on a single page; split multi-page code boxes display a clean `(cont.)` header without leaking suppressed fence labels.
- Headings use `keep_with_next` space reservation covering following short code blocks, callouts, short paragraphs (≤ 3 lines), and table headers + 2 rows.
- Single-page callouts and `Exam Trap` blocks stay intact across page boundaries.
- Multi-page tables track `rows_on_page` cleanly and repeat their header row on every continuation page.
- Page 1 preserves the document's `Date:` line without conflicting CLI date injection; footers label export time explicitly as `Rendered:`.

### 3. Post-Render QA Auditor (`src/qa_audit.py`)
`audit_rendered_pdf()` compares the source Markdown and renderer placement telemetry (`code_blocks`, `tables`, `callouts`) against the rendered PDF's extracted text layer:
- **Errors** (fail `passed`, trigger exit `3` under `--qa-strict`):
  - `blanked_exam_trap` / `missing_trap_number` (unit-paired proximity check so an unrelated numbered list item like `7.` cannot mask a blanked `7 relationships` trap)
  - `missing_numeric_answer`
  - `orphan_fence_label` (`jsp`, `rjsp`, `java`, `html`, `text`, `diagram`, `mindmap`)
- **Warnings** (informational, do not fail valid PDF generation):
  - `split_code_block`, `split_table`, `split_callout`
  - `identifier_drift` (`userId`, `jspInit`, `isThreadSafe`, `ResponseEntity`, JSP tags, annotations, etc.)

## Known QA Limitations
- `--qa-report` audits the **embedded invisible `3 Tr` search/extraction layer** plus layout placement telemetry. It is **not** lossless visual OCR of rasterized handwriting strokes and cannot detect font-glyph visual defects or ink-contrast issues by itself.
- Standalone words in legitimate single-word table cells matching fence labels (e.g., a cell containing only `Java` or `HTML`) may trigger a false-positive `orphan_fence_label` warning if emitted on its own line in extracted body text; inspect those entries against the rendered PDF before treating them as defects.
- Single-page renders keep peak RSS bounded via per-page disk spooling and direct JPEG stream embedding; run `--low-memory` when rendering long decks on constrained hosts.
