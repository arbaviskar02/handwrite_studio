"""Unit and integration tests for v2 reader polish (`feat/v2-reader-polish`)."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import handwrite_studio
from src.fonts import FontManager
from src.paper import (
    PaperLayout,
    RENDER_PROFILES,
    resolve_render_profile,
)
from src.parser import (
    CalloutBlock,
    CodeBlock,
    HeadingBlock,
    NumberedItemBlock,
    ParagraphBlock,
    TableBlock,
    parse_inline,
    parse_markdown,
)
from src.pdf_builder import extract_pdf_text_blocks, normalize_text_line
from src.qa_audit import (
    ORPHAN_FENCE_LABELS,
    audit_pdf_texts,
    audit_rendered_pdf,
)
from src.renderer import HandwritingRenderer, RenderConfig

REPO_ROOT = Path(__file__).resolve().parent.parent

SYNTHETIC_DAY5_MD = """# Spring Data JPA — Day 5 Revision

Date: 2026-12-20

## Entity Mappings & Repositories

Use `JpaRepository<Doctor, Integer>` for CRUD operations on `userId` records.
Annotations like @Entity, @OneToMany(mappedBy = "owner"), and @JoinColumn(name = "dept_id") define relations.
Controllers return ResponseEntity<Doctor> payloads. JSP lifecycle hooks jspInit(), _jspService(), isThreadSafe, and setMaxInactiveInterval() still appear in mixed legacy questions.

```jsp
<%@ page contentType="text/html; charset=UTF-8" isThreadSafe="true" %>
<%= request.getAttribute("userId") %>
```

> Exam Trap: There are 7 relationships to memorize in JPA/Hibernate mappings.

1. One-to-One unidirectional
2. One-to-One bidirectional
3. One-to-Many unidirectional
4. One-to-Many bidirectional
5. Many-to-One
6. Many-to-Many unidirectional
7. Many-to-Many bidirectional
"""


def _make_font_manager() -> FontManager:
    return FontManager(cache_dir=REPO_ROOT / ".cache" / "fonts", offline=True)


def _spans_text(spans) -> str:
    return "".join(s.text for s in spans)


class TestV2ProfilesAndCLI(unittest.TestCase):
    def test_profile_definitions_and_resolution(self) -> None:
        self.assertEqual(set(RENDER_PROFILES.keys()), {"screen", "xerox", "reader"})
        reader = resolve_render_profile("reader")
        assert reader is not None
        self.assertEqual(reader.paper, "margin_only")
        self.assertEqual(reader.ink, "black_fine")
        self.assertEqual(reader.highlighter, "yellow_pastel")
        self.assertTrue(reader.red_headings)
        self.assertTrue(reader.section_dividers)
        self.assertTrue(reader.exam_trap_rails)
        self.assertFalse(reader.scan_effect)
        self.assertEqual(reader.line_height_mm, 7.6)
        self.assertEqual(reader.font_size_px, 48)
        self.assertEqual(reader.left_margin_mm, 24.0)
        self.assertEqual(reader.right_margin_mm, 18.0)

        with self.assertRaises(ValueError):
            resolve_render_profile("unknown_profile")

    def test_cli_profile_defaults_and_explicit_overrides(self) -> None:
        parser = handwrite_studio.build_parser()

        argv_reader = ["--input", "dummy.md", "--profile", "reader"]
        args = parser.parse_args(argv_reader)
        explicit = handwrite_studio._explicit_cli_flags(argv_reader)
        cfg = handwrite_studio._build_render_config(args, explicit_flags=explicit)
        self.assertEqual(cfg.profile, "reader")
        self.assertEqual(cfg.paper_preset, "margin_only")
        self.assertAlmostEqual(cfg.layout.line_height_mm, 7.6, places=2)
        self.assertEqual(cfg.ink_preset, "black_fine")
        self.assertEqual(cfg.font_size_px, 48)
        self.assertTrue(cfg.section_dividers)
        self.assertTrue(cfg.exam_trap_rails)
        self.assertTrue(cfg.red_headings)

        argv_override = [
            "--input",
            "dummy.md",
            "--profile",
            "reader",
            "--ink",
            "dark_gel",
            "--paper",
            "ruled",
            "--no-section-dividers",
            "--no-exam-trap-rails",
            "--font-size",
            "44",
        ]
        args2 = parser.parse_args(argv_override)
        explicit2 = handwrite_studio._explicit_cli_flags(argv_override)
        cfg2 = handwrite_studio._build_render_config(args2, explicit_flags=explicit2)
        self.assertEqual(cfg2.ink_preset, "dark_gel")
        self.assertEqual(cfg2.paper_preset, "ruled")
        self.assertFalse(cfg2.section_dividers)
        self.assertFalse(cfg2.exam_trap_rails)
        self.assertEqual(cfg2.font_size_px, 44)


class TestV2ParserTokenFidelity(unittest.TestCase):
    def test_jsp_java_annotations_generics_and_identifiers_preserved(self) -> None:
        line = (
            'Use <%= user.getName() %>, <%! int c = 0; %>, <%@ page isThreadSafe="true" %>, '
            '<% out.print("$5"); %>, JpaRepository<Doctor, Integer>, ResponseEntity<List<Doctor>>, '
            '@OneToMany(mappedBy = "owner"), @JoinColumn(name = "dept_id"), '
            "\u00ad_jspService(), jspInit(), setMaxInactiveInterval(), and _service()_."
        )
        spans = parse_inline(line)
        joined = _spans_text(spans)

        for expected in (
            "<%= user.getName() %>",
            "<%! int c = 0; %>",
            '<%@ page isThreadSafe="true" %>',
            '<% out.print("$5"); %>',
            "JpaRepository<Doctor, Integer>",
            "ResponseEntity<List<Doctor>>",
            '@OneToMany(mappedBy = "owner")',
            '@JoinColumn(name = "dept_id")',
            "_jspService()",
            "jspInit()",
            "setMaxInactiveInterval()",
            "isThreadSafe",
            "service()",
        ):
            self.assertIn(expected, joined)

        self.assertNotIn("\u00ad", joined)
        self.assertNotIn("\x01HWTOK", joined)
        # Balanced _service()_ remains italic instead of being captured as unclosed _method().
        self.assertTrue(any(s.italic and "service()" in s.text for s in spans))

    def test_escaped_jsp_and_bold_inline_code_survive_token_protection(self) -> None:
        spans = parse_inline(r"*\<%@ page contentType=\"text/html\" %\>* and **call `jspInit()`**")
        joined = _spans_text(spans)
        self.assertIn("<%@ page", joined)
        self.assertIn("%>", joined)
        self.assertTrue(any(s.bold and s.code and s.text == "jspInit()" for s in spans))

    def test_list_markers_fence_stripping_and_exam_trap_metadata(self) -> None:
        md = """jsp
rjsp
java
html
text
diagram
mindmap

1. First item
2. Second item
3. Third item
① Circled one
② Circled two

> Exam Trap: Memorize 7 relationships and default timeout 1800 seconds.

Exam Trap: ResponseEntity carries 3 parts (status, headers, body).
"""
        blocks = parse_markdown(md)
        num_items = [b for b in blocks if isinstance(b, NumberedItemBlock)]
        self.assertEqual(len(num_items), 5)
        self.assertEqual([b.number for b in num_items[:3]], [1, 2, 3])
        self.assertTrue(all(not b.circled for b in num_items[:3]))
        self.assertTrue(all(b.circled for b in num_items[3:]))

        # None of the standalone orphaned fence labels appear as paragraphs.
        para_texts = [_spans_text(b.spans).strip().lower() for b in blocks if isinstance(b, ParagraphBlock)]
        for lbl in ORPHAN_FENCE_LABELS:
            self.assertNotIn(lbl, para_texts)

        # No checkbox drift in any block text.
        for b in blocks:
            if isinstance(b, (ParagraphBlock, NumberedItemBlock)):
                txt = _spans_text(b.spans)
                self.assertNotIn("☐", txt)
                self.assertNotIn("☑", txt)

        traps = [b for b in blocks if isinstance(b, CalloutBlock) and b.is_exam_trap]
        self.assertEqual(len(traps), 2)
        self.assertIn("7", traps[0].meta.get("numbers", []))
        self.assertIn("1800", traps[0].meta.get("numbers", []))
        self.assertIn("3", traps[1].meta.get("numbers", []))

    def test_zero_width_chars_stripped_in_normalize_text_line(self) -> None:
        raw = "\u00ad\u200bjspInit()\u200c\u200d\ufeff"
        self.assertEqual(normalize_text_line(raw, strip_leading=True), "jspInit()")


class TestV2RendererCohesionAndVisuals(unittest.TestCase):
    def setUp(self) -> None:
        self.fm = _make_font_manager()

    def _make_renderer(self, profile: str = "reader", **overrides) -> HandwritingRenderer:
        prof = resolve_render_profile(profile)
        assert prof is not None
        layout = PaperLayout(
            preset=prof.paper,
            first_line_mm=prof.first_line_mm,
            line_height_mm=prof.line_height_mm,
            margin_line_mm=prof.margin_line_mm,
            left_margin_mm=prof.left_margin_mm,
            right_margin_mm=prof.right_margin_mm,
            bottom_margin_mm=prof.bottom_margin_mm,
        )
        cfg = RenderConfig(
            layout=layout,
            paper_preset=prof.paper,
            font_slot="blend",
            font_mode="element",
            ink_preset=overrides.get("ink", prof.ink),
            highlighter=prof.highlighter,
            red_headings=prof.red_headings,
            scan_effect=False,
            page_numbers=True,
            footer=True,
            seed=42,
            font_size_px=overrides.get("font_size_px", prof.font_size_px),
            low_memory=True,
            profile=profile,
            section_dividers=overrides.get("section_dividers", prof.section_dividers),
            exam_trap_rails=overrides.get("exam_trap_rails", prof.exam_trap_rails),
        )
        return HandwritingRenderer(cfg, font_manager=self.fm)

    def test_reader_profile_exam_trap_rail_section_divider_and_spooling(self) -> None:
        md = """# Title

## Section One

> Exam Trap: Watch out for 7 relationships!

Body text below trap.
"""
        blocks = parse_markdown(md)
        renderer = self._make_renderer("reader")
        with tempfile.TemporaryDirectory(prefix="hw_v2_vis_") as tmp:
            paths, sections = renderer.render_blocks_to_spool(blocks, Path(tmp))
            self.assertEqual(renderer._max_concurrent_active_pages, 1)
            self.assertEqual(renderer._exam_trap_rails_drawn, 1)
            self.assertGreaterEqual(len(paths), 1)
            summary = renderer.placement_summary()
            self.assertEqual(len(summary["callouts"]), 1)
            self.assertTrue(summary["callouts"][0]["is_exam_trap"])
            self.assertEqual(summary["callouts"][0]["chunks"], 1)

            # Confirm crimson pixels from the Exam Trap left-rail accent exist on page 1.
            with Image.open(paths[0]) as img:
                rgb = img.convert("RGB")
                strip = rgb.crop((int(renderer.layout.left_px), 0, int(renderer.layout.left_px + 55), rgb.height))
                crimson = sum(
                    1 for r, g, b in strip.get_flattened_data() if r > 140 and r - g > 60 and r - b > 60
                )
                self.assertGreater(crimson, 200)

        # Confirm H2 section divider (when page.line_index > 0) draws a subtle horizontal rule.
        md_h2 = "# Top\n\nIntro line.\n\n## Divider Heading\n\nSome text.\n"
        r_on = self._make_renderer("reader", section_dividers=True)
        r_off = self._make_renderer("reader", section_dividers=False)
        with tempfile.TemporaryDirectory(prefix="hw_v2_div_") as tmp:
            p_on, _ = r_on.render_blocks_to_spool(parse_markdown(md_h2), Path(tmp) / "on")
            p_off, _ = r_off.render_blocks_to_spool(parse_markdown(md_h2), Path(tmp) / "off")
            with Image.open(p_on[0]) as im_on, Image.open(p_off[0]) as im_off:
                d_on = sum(
                    1 for r, g, b in im_on.convert("RGB").get_flattened_data() if r < 235 and g < 235 and b < 235
                )
                d_off = sum(
                    1 for r, g, b in im_off.convert("RGB").get_flattened_data() if r < 235 and g < 235 and b < 235
                )
                self.assertGreater(d_on, d_off + 200)

    def test_block_cohesion_keeps_heading_with_short_directive_callout_and_diagram(self) -> None:
        # Filler lines push cursor close to the bottom of page 1.
        filler = "\n\n".join(f"Line {i}: concise filler sentence for layout pagination." for i in range(1, 29))
        md = (
            filler
            + "\n\n## JSP Directive\n\n"
            + '```jsp\n<%@ page language="java" isThreadSafe="true" %>\n<%= request.getParameter("id") %>\n```\n\n'
            + "> Exam Trap: Short trap must stay intact on a single page with 2 lines.\n"
            + "\n```diagram\n[Client] --> [Servlet]\n```\n"
        )
        renderer = self._make_renderer("reader")
        with tempfile.TemporaryDirectory(prefix="hw_v2_coh_") as tmp:
            paths, sections = renderer.render_blocks_to_spool(parse_markdown(md), Path(tmp))
            self.assertGreaterEqual(len(paths), 2)
            summary = renderer.placement_summary()
            for cp in summary["code_blocks"]:
                self.assertEqual(cp["chunks"], 1, f"Short code/diagram split unexpectedly: {cp}")
            for kp in summary["callouts"]:
                self.assertEqual(kp["chunks"], 1, f"Short Exam Trap split unexpectedly: {kp}")
            # Heading "JSP Directive" should sit on the same page as the directive block.
            heading_page = next(
                (i + 1 for i, sec in enumerate(sections) if any("JSP Directive" in ln for ln in sec.body)),
                None,
            )
            self.assertIsNotNone(heading_page)
            self.assertEqual(summary["code_blocks"][0]["pages"], [heading_page])

    def test_multipage_table_splits_cleanly_and_repeats_header(self) -> None:
        rows = "\n".join(f"| ColA_{i} | ColB_{i} |" for i in range(1, 46))
        md = "# Tables\n\n| HeaderKey | HeaderVal |\n| :--- | :--- |\n" + rows + "\n"
        renderer = self._make_renderer("reader")
        with tempfile.TemporaryDirectory(prefix="hw_v2_tbl_") as tmp:
            paths, sections = renderer.render_blocks_to_spool(parse_markdown(md), Path(tmp))
            self.assertGreaterEqual(len(paths), 2)
            summary = renderer.placement_summary()
            self.assertEqual(len(summary["tables"]), 1)
            self.assertGreater(summary["tables"][0]["chunks"], 1)
            # Header text should appear on every page the table spans.
            for pg_num in summary["tables"][0]["pages"]:
                body_joined = " ".join(sections[pg_num - 1].body)
                self.assertIn("HeaderKey", body_joined)


class TestV2QAAudit(unittest.TestCase):
    def test_qa_audit_catches_blanked_trap_even_when_list_has_same_digit(self) -> None:
        page_blocks_clean = [
            [
                "Spring Data JPA — Day 5 Revision",
                "\n".join(
                    [
                        "JpaRepository<Doctor, Integer> userId ResponseEntity<Doctor>",
                        "@Entity @OneToMany(mappedBy = \"owner\") @JoinColumn(name = \"dept_id\")",
                        "jspInit() _jspService() isThreadSafe setMaxInactiveInterval()",
                        '<%@ page contentType="text/html; charset=UTF-8" isThreadSafe="true" %>',
                        '<%= request.getAttribute("userId") %>',
                        "Exam Trap: There are 7 relationships to memorize in JPA/Hibernate mappings.",
                        "7. Many-to-Many bidirectional",
                    ]
                ),
                "Rendered: 2026-12-26 Page 1 of 1",
            ]
        ]
        rep_clean = audit_pdf_texts(SYNTHETIC_DAY5_MD, page_blocks_clean)
        self.assertTrue(rep_clean.passed, rep_clean.format_text())
        self.assertEqual(rep_clean.error_count, 0)

        # Deliberately blank out "7" inside the Exam Trap while keeping "7." in the numbered list.
        page_blocks_blanked = [
            [
                page_blocks_clean[0][0],
                page_blocks_clean[0][1].replace("7 relationships", "___ relationships"),
                page_blocks_clean[0][2],
            ]
        ]
        rep_blanked = audit_pdf_texts(SYNTHETIC_DAY5_MD, page_blocks_blanked)
        self.assertFalse(rep_blanked.passed)
        self.assertTrue(any(f.code == "missing_trap_number" and f.details.get("number") == "7" for f in rep_blanked.findings))

    def test_qa_audit_flags_orphan_fence_split_blocks_and_identifier_drift(self) -> None:
        md = "Check `userId`, `jspInit()`, `isThreadSafe`, and `ResponseEntity`.\n"
        page_blocks = [["Header", "Check user_id, jsp_init, is_thread_safe, and resp.\njsp\n", "Footer"]]
        placements = {
            "code_blocks": [{"language": "jsp", "line_count": 20, "pages": [1, 2], "chunks": 2}],
            "tables": [{"headers": ["A"], "row_count": 40, "pages": [1, 2], "chunks": 2}],
            "callouts": [{"kind": "exam_trap", "label": "Exam Trap:", "pages": [1, 2], "chunks": 2}],
        }
        rep = audit_pdf_texts(md, page_blocks, renderer_placements=placements)
        codes = {f.code for f in rep.findings}
        self.assertIn("orphan_fence_label", codes)
        self.assertIn("split_code_block", codes)
        self.assertIn("split_table", codes)
        self.assertIn("split_callout", codes)
        self.assertIn("identifier_drift", codes)
        drifted = {f.details.get("identifier") for f in rep.findings if f.code == "identifier_drift"}
        self.assertTrue({"userId", "jspInit()", "isThreadSafe", "ResponseEntity"}.issubset(drifted))

    def test_cli_qa_report_json_and_qa_strict_exit_code(self) -> None:
        with tempfile.TemporaryDirectory(prefix="hw_v2_cli_") as tmp:
            md_path = Path(tmp) / "day5.md"
            pdf_path = Path(tmp) / "day5.pdf"
            qa_json = Path(tmp) / "day5_qa.json"
            md_path.write_text(SYNTHETIC_DAY5_MD, encoding="utf-8")

            stdout_buf = io.StringIO()
            with redirect_stdout(stdout_buf):
                rc = handwrite_studio.main(
                    [
                        "--input",
                        str(md_path),
                        "--profile",
                        "reader",
                        "--offline",
                        "--seed",
                        "42",
                        "--output",
                        str(pdf_path),
                        "--qa-report",
                        str(qa_json),
                        "--qa-strict",
                    ]
                )
            self.assertEqual(rc, 0, stdout_buf.getvalue())
            self.assertTrue(pdf_path.is_file())
            self.assertTrue(qa_json.is_file())
            data = json.loads(qa_json.read_text(encoding="utf-8"))
            self.assertTrue(data["passed"])
            self.assertEqual(data["error_count"], 0)
            self.assertIn("3 Tr", data["note"])

            # Verify --qa-strict returns exit code 3 while keeping the rendered PDF on disk.
            fake_blocks = [["Header", "Completely blank body without trap or numbers", "Footer"]]
            pdf_strict = Path(tmp) / "day5_strict.pdf"
            qa_strict_json = Path(tmp) / "day5_strict_qa.json"
            with patch("src.qa_audit.extract_pdf_text_blocks", return_value=fake_blocks):
                stdout_buf2 = io.StringIO()
                with redirect_stdout(stdout_buf2):
                    rc2 = handwrite_studio.main(
                        [
                            "--input",
                            str(md_path),
                            "--profile",
                            "reader",
                            "--offline",
                            "--seed",
                            "42",
                            "--output",
                            str(pdf_strict),
                            "--qa-report",
                            str(qa_strict_json),
                            "--qa-strict",
                        ]
                    )
            self.assertEqual(rc2, 3, stdout_buf2.getvalue())
            self.assertTrue(pdf_strict.is_file())
            data2 = json.loads(qa_strict_json.read_text(encoding="utf-8"))
            self.assertFalse(data2["passed"])
            self.assertGreaterEqual(data2["error_count"], 1)


if __name__ == "__main__":
    unittest.main()
