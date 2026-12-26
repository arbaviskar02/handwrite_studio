"""Lightweight tests verifying PDF text extraction, batch rendering, footers, and glyph integrity."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import handwrite_studio as cli
from src.fonts import FontManager, read_font_cmap, validate_font_file
from src.parser import CodeBlock, parse_markdown
from src.pdf_builder import PageTextSections, assemble_pdf_bytes, extract_pdf_text, extract_pdf_text_blocks, normalize_text_line
from src.renderer import HandwritingRenderer, RenderConfig

REPO_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_CDAC_JSP = REPO_ROOT / "tests" / "sample_cdac_jsp.md"
DAY1_ADVJAVA = REPO_ROOT / "tests" / "Day_1_AdvJAVA.md"
ANANT_BLEND = REPO_ROOT / "fonts" / "custom" / "anant_blend.ttf"


class TestPdfExtractionAndGlyphs(unittest.TestCase):
    def test_normalize_text_line_markers_and_leading_spaces(self) -> None:
        self.assertEqual(normalize_text_line("  ①Persistency"), "(1) Persistency")
        self.assertEqual(normalize_text_line(" ③   Concurrency"), "(3) Concurrency")
        self.assertEqual(normalize_text_line("  (2)   Service"), "(2) Service")
        self.assertEqual(normalize_text_line("  (3)Destroy"), "(3) Destroy")
        self.assertEqual(normalize_text_line("  ②  service()"), "(2) service()")
        self.assertEqual(normalize_text_line("   destroy()"), "destroy()")
        self.assertEqual(normalize_text_line("  ①/②"), "(1)/(2)")
        # Preserve intentional code indentation when strip_leading=False.
        self.assertEqual(normalize_text_line("    <jsp:setProperty />", strip_leading=False), "    <jsp:setProperty />")

    def test_day1_advjava_list_markers_lifecycle_methods_and_running_headers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_pdf = Path(tmp) / "day1.pdf"
            font_args = ["--custom-font", str(ANANT_BLEND)] if ANANT_BLEND.is_file() else ["--font-slot", "blend", "--offline"]
            rc = cli.main(
                [
                    "--input",
                    str(DAY1_ADVJAVA),
                    *font_args,
                    "--ink",
                    "dark_gel",
                    "--paper",
                    "ruled",
                    "--title",
                    "Web Java Day 1",
                    "--date",
                    "2026-12-26",
                    "--page-numbers",
                    "--footer",
                    "--seed",
                    "42",
                    "--output",
                    str(out_pdf),
                ]
            )
            self.assertEqual(rc, 0)

            page_blocks = extract_pdf_text_blocks(out_pdf)
            self.assertGreaterEqual(len(page_blocks), 3)

            all_body_lines = []
            for page_idx, blocks in enumerate(page_blocks, start=1):
                # Expect 3 distinct BT...ET bands: header, body, footer.
                self.assertEqual(len(blocks), 3, f"Page {page_idx} should isolate header/body/footer BT blocks")
                header_block, body_block, footer_block = blocks
                header_lines = header_block.splitlines()
                body_lines = body_block.splitlines()
                footer_lines = footer_block.splitlines()

                # Running header stays cleanly isolated in the header band with Pg X/Y.
                self.assertIn("Web Java Day 1", header_lines)
                self.assertIn(f"Pg {page_idx}/{len(page_blocks)}", header_lines)
                self.assertFalse(any("Application Server" in ln for ln in header_lines))
                self.assertFalse(any("Web Java Day 1" in ln for ln in body_lines))
                self.assertIn(f"Page {page_idx} of {len(page_blocks)}", footer_lines)

                # No accidental leading spaces on any extracted prose/list/header/footer line.
                for ln in header_lines + body_lines + footer_lines:
                    self.assertEqual(ln, ln.lstrip(" \t"), f"Unexpected leading whitespace on page {page_idx}: {ln!r}")

                all_body_lines.extend(body_lines)

            # Explicit numbered list items and lifecycle methods retain literal N. markers on the same line.
            for expected in (
                "3. Persistency",
                "5. Concurrency",
                "2. Service",
                "3. Destroy",
                "2. service()",
                "3. destroy()",
            ):
                self.assertIn(expected, all_body_lines, f"Missing normalized list item: {expected!r}")

    def test_cdac_jsp_pdf_text_extraction_and_footer_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_pdf = Path(tmp) / "cdac_jsp.pdf"
            rc = cli.main(
                [
                    "--input",
                    str(SAMPLE_CDAC_JSP),
                    "--font-slot",
                    "blend",
                    "--font-mode",
                    "element",
                    "--ink",
                    "dark_gel",
                    "--paper",
                    "ruled",
                    "--title",
                    "C-DAC JSP Module",
                    "--date",
                    "2026-12-25",
                    "--page-numbers",
                    "--footer",
                    "--seed",
                    "42",
                    "--offline",
                    "--output",
                    str(out_pdf),
                ]
            )
            self.assertEqual(rc, 0)
            self.assertTrue(out_pdf.is_file())

            extracted_pages = extract_pdf_text(out_pdf)
            self.assertGreaterEqual(len(extracted_pages), 1)
            full_text = "\n".join(extracted_pages)

            # Verify header/footer metadata extraction.
            self.assertIn("C-DAC JSP Module", full_text)
            self.assertIn("2026-12-25", full_text)
            self.assertIn(f"Page 1 of {len(extracted_pages)}", full_text)

            # Verify JSP/C-DAC technical tokens survive parsing + PDF roundtrip intact.
            self.assertIn("C-DAC", full_text)
            self.assertIn('(1) Declare a bean: <jsp:useBean property="age" value="35" />', full_text)
            self.assertIn("(2) Evaluate expressions safely: <%= myAge %>", full_text)
            self.assertIn('property="age" value="35"', full_text)

            # Flag replacement or null bytes (corrupted text encoding).
            self.assertNotIn("\ufffd", full_text)
            self.assertNotIn("\x00", full_text)

    def test_glyph_integrity_on_cdac_jsp_sample(self) -> None:
        fm = FontManager(offline=True)
        roles = fm.resolve_element_slots(mode="element", active_slot="blend")
        body_font_path = roles["body"].path
        code_font_path = roles["code"].path

        sample_text = SAMPLE_CDAC_JSP.read_text(encoding="utf-8")
        ascii_chars = sorted({ch for ch in sample_text if 33 <= ord(ch) <= 126})

        for label, fpath in (("body", body_font_path), ("code", code_font_path)):
            cmap = read_font_cmap(fpath)
            self.assertTrue(cmap, f"Empty or unreadable cmap for {label} font: {fpath}")
            missing_ascii = [ch for ch in ascii_chars if ord(ch) not in cmap]
            self.assertEqual(
                missing_ascii,
                [],
                f"{label} font '{fpath.name}' is missing required C-DAC/JSP ASCII glyphs: {missing_ascii}",
            )

        # Ensure validation gate explicitly flags fonts lacking native ①/② (never silent tofu).
        patrick_path = fm.cache_dir / "PatrickHand-Regular.ttf"
        if patrick_path.is_file():
            report = validate_font_file(patrick_path)
            self.assertFalse(report.passed)
            self.assertIn("①", report.missing_glyphs)
            self.assertIn("②", report.missing_glyphs)

    def test_batch_folder_rendering_preserves_sources(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            notes_dir = Path(tmp) / "notes"
            build_dir = Path(tmp) / "build"
            notes_dir.mkdir()
            (notes_dir / "01_cdac.md").write_text("# C-DAC Unit 1\n\n==Servlet lifecycle==", encoding="utf-8")
            (notes_dir / "02_jsp.txt").write_text('# JSP Tags\n\n`<jsp:useBean property="age" value="35" />`', encoding="utf-8")

            rc = cli.main(
                [
                    "--batch",
                    str(notes_dir),
                    "--out-dir",
                    str(build_dir),
                    "--font-slot",
                    "blend",
                    "--ink",
                    "dark_gel",
                    "--paper",
                    "ruled",
                    "--footer",
                    "--offline",
                    "--seed",
                    "7",
                ]
            )
            self.assertEqual(rc, 0)
            self.assertTrue((build_dir / "01_cdac.pdf").is_file())
            self.assertTrue((build_dir / "02_jsp.pdf").is_file())
            self.assertTrue((notes_dir / "01_cdac.md").is_file())
            self.assertTrue((notes_dir / "02_jsp.txt").is_file())

            jsp_text = "\n".join(extract_pdf_text(build_dir / "02_jsp.pdf"))
            self.assertIn('<jsp:useBean property="age" value="35" />', jsp_text)
            self.assertIn("Page 1 of 1", jsp_text)

    def test_fence_info_strings_stripped_from_body_and_text_layer(self) -> None:
        md = (
            "```text\n"
            "+-------+\n"
            "|  Box  |\n"
            "+-------+\n"
            "```\n\n"
            "```java\n"
            "public class DemoOne {}\n"
            "```\n\n"
            "```- java\n"
            "public class DemoTwo {}\n"
            "```\n\n"
            "```jsp\n"
            "<%= request.getMethod() %>\n"
            "```\n\n"
            "```xml\n"
            "<web-app></web-app>\n"
            "```\n\n"
            "text\n"
            "```\n"
            "ASCII_BARELY_LABELED\n"
            "```\n\n"
            "- java\n"
            "```\n"
            "public class DemoThree {}\n"
            "```\n\n"
            "java\n\n"
            "```\n"
            "public class DemoFour {}\n"
            "```\n"
        )
        blocks = parse_markdown(md)
        self.assertEqual(len(blocks), 8, f"Expected 8 pure CodeBlocks, got: {blocks}")
        self.assertTrue(all(isinstance(b, CodeBlock) for b in blocks))
        self.assertEqual(
            [b.language for b in blocks if isinstance(b, CodeBlock)],
            ["text", "java", "java", "jsp", "xml", "text", "java", "java"],
        )

        cfg = RenderConfig(
            font_slot="blend",
            font_mode="element",
            ink_preset="dark_gel",
            paper_preset="ruled",
            seed=11,
            offline=True,
        )
        renderer = HandwritingRenderer(cfg)
        pages, sections = renderer.render_blocks_with_sections(blocks)
        pdf_bytes = assemble_pdf_bytes(pages, page_sections=sections)
        with tempfile.TemporaryDirectory() as tmp:
            pdf_path = Path(tmp) / "fences.pdf"
            pdf_path.write_bytes(pdf_bytes)
            body_lines: list[str] = []
            for p_blocks in extract_pdf_text_blocks(pdf_path):
                for ln in p_blocks[0].splitlines():
                    body_lines.append(ln.strip())

        for noise in ("text", "java", "- java", "jsp", "xml", "```", "```text", "```java", "```- java"):
            self.assertNotIn(noise, body_lines, f"Fence info string leaked into PDF text layer: {noise!r}")
        for expected in ("public class DemoOne {}", "public class DemoTwo {}", "<web-app></web-app>", "ASCII_BARELY_LABELED"):
            self.assertIn(expected, body_lines)

    def test_atomic_ascii_diagram_stays_intact_across_page_break(self) -> None:
        filler = "\n\n".join(f"Line {i:02d}: Servlet container overview note." for i in range(1, 21))
        diagram_lines = [
            "+---------------------------+",
            "|   Jakarta EE Container    |",
            "|  +---------------------+  |",
            "|  | init()              |  |",
            "|  |   |                 |  |",
            "|  |   v                 |  |",
            "|  | service() / doGet() |  |",
            "|  |   |                 |  |",
            "|  |   v                 |  |",
            "|  | destroy()           |  |",
            "|  +---------------------+  |",
            "+---------------------------+",
        ]
        md = f"{filler}\n\n```text\n" + "\n".join(diagram_lines) + "\n```\n"
        blocks = parse_markdown(md)
        cfg = RenderConfig(
            font_slot="blend",
            font_mode="element",
            ink_preset="dark_gel",
            paper_preset="ruled",
            title="Web Java Day 1",
            date_text="2026-12-26",
            page_numbers=True,
            footer=True,
            seed=42,
            offline=True,
        )
        renderer = HandwritingRenderer(cfg)
        pages, sections = renderer.render_blocks_with_sections(blocks)
        self.assertEqual(len(renderer._code_block_placements), 1)
        placement = renderer._code_block_placements[0]
        self.assertEqual(placement["chunks"], 1, f"Diagram split across pages: {placement}")
        self.assertEqual(placement["pages"], [2], f"Expected diagram to move intact to page 2, got {placement}")

        pdf_bytes = assemble_pdf_bytes(pages, page_sections=sections)
        with tempfile.TemporaryDirectory() as tmp:
            pdf_path = Path(tmp) / "atomic_diagram.pdf"
            pdf_path.write_bytes(pdf_bytes)
            page_blocks = extract_pdf_text_blocks(pdf_path)
            self.assertEqual(len(page_blocks), 2)
            p2_body = page_blocks[1][1]
            self.assertIn("Jakarta EE Container", p2_body)
            self.assertIn("init()", p2_body)
            self.assertIn("service() / doGet()", p2_body)
            self.assertIn("destroy()", p2_body)
            self.assertNotIn("Jakarta EE Container", page_blocks[0][1])

        # Also verify oversized (>1 full page) blocks split cleanly across pages instead of clipping.
        huge_lines = "\n".join(f"step_{i:02d}();" for i in range(1, 56))
        huge_renderer = HandwritingRenderer(cfg)
        huge_renderer.render_blocks_with_sections(parse_markdown(f"```java\n{huge_lines}\n```\n"))
        self.assertEqual(len(huge_renderer._code_block_placements), 1)
        self.assertGreaterEqual(huge_renderer._code_block_placements[0]["chunks"], 2)

    def test_page1_all_eight_enterprise_services_circled_extraction(self) -> None:
        expected_services = [
            "(1) Scalability",
            "(2) Availability",
            "(3) Persistency",
            "(4) Transaction Management",
            "(5) Concurrency",
            "(6) Security",
            "(7) Asynchronous Messaging",
            "(8) Task Scheduling",
        ]

        # 1) Verify real Day_1_AdvJAVA.md Page 1 body block preserves explicit 1.–8. markers cleanly.
        with tempfile.TemporaryDirectory() as tmp:
            out_pdf = Path(tmp) / "day1_p1.pdf"
            font_args = ["--custom-font", str(ANANT_BLEND)] if ANANT_BLEND.is_file() else ["--font-slot", "blend", "--offline"]
            rc = cli.main(
                [
                    "--input",
                    str(DAY1_ADVJAVA),
                    *font_args,
                    "--ink",
                    "dark_gel",
                    "--paper",
                    "ruled",
                    "--title",
                    "Web Java Day 1",
                    "--date",
                    "2026-12-26",
                    "--page-numbers",
                    "--footer",
                    "--seed",
                    "42",
                    "--output",
                    str(out_pdf),
                ]
            )
            self.assertEqual(rc, 0)
            p1_body_lines = extract_pdf_text_blocks(out_pdf)[0][1].splitlines()
            expected_numbered = [
                "1. Scalability",
                "2. Availability",
                "3. Persistency",
                "4. Transaction Management",
                "5. Concurrency",
                "6. Security",
                "7. Asynchronous Messaging",
                "8. Task Scheduling",
            ]
            for svc in expected_numbered:
                self.assertIn(svc, p1_body_lines)
            for ln in p1_body_lines:
                self.assertEqual(ln, ln.lstrip(" \t"))

        # 2) Verify literal Unicode ①–⑧ items with erratic leading/inner whitespace.
        unicode_md = "\n".join(
            [
                "# Enterprise Services",
                "",
                "  ①Scalability",
                "②  Availability",
                "  ③   Persistency",
                "④Transaction Management",
                "  ⑤ Concurrency",
                "⑥Security",
                "  ⑦  Asynchronous Messaging",
                "⑧   Task Scheduling",
            ]
        )
        cfg = RenderConfig(font_slot="blend", ink_preset="dark_gel", paper_preset="ruled", seed=3, offline=True)
        renderer = HandwritingRenderer(cfg)
        pages, sections = renderer.render_blocks_with_sections(parse_markdown(unicode_md))
        pdf_bytes = assemble_pdf_bytes(pages, page_sections=sections)
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "unicode_circled.pdf"
            p.write_bytes(pdf_bytes)
            body_lines = extract_pdf_text_blocks(p)[0][0].splitlines()
            for svc in expected_services:
                self.assertIn(svc, body_lines)
            for ln in body_lines:
                self.assertEqual(ln, ln.lstrip(" \t"))

        # 3) Direct PageTextSections guard (strip_leading=False inside _write_text_block).
        raw_sections = [
            PageTextSections(
                body=[
                    "  ①Scalability",
                    "   ②  Availability",
                    "    ③Persistency",
                    " ④ Transaction Management",
                    "  ⑤  Concurrency",
                    "   ⑥Security",
                    "  ⑦ Asynchronous Messaging",
                    " ⑧   Task Scheduling",
                    "    indentedCode();",
                ]
            )
        ]
        direct_bytes = assemble_pdf_bytes(pages[:1], page_sections=raw_sections)
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "direct_circled.pdf"
            p.write_bytes(direct_bytes)
            direct_lines = extract_pdf_text_blocks(p)[0][0].splitlines()
            for svc in expected_services:
                self.assertIn(svc, direct_lines)
            self.assertIn("    indentedCode();", direct_lines)

    def test_day3_indented_jsp_fences_numbered_lists_and_literal_tokens(self) -> None:
        self.assertEqual(normalize_text_line("☑ Checked ☐ Open ✓ Done"), "[x] Checked [ ] Open [x] Done")
        self.assertEqual(normalize_text_line("  10.  Tenth item"), "10. Tenth item")
        self.assertEqual(normalize_text_line("  func(10)"), "func(10)")

        md = (
            "# Day 3 JPA & JSP\n\n"
            "Date: 2026-12-20\n\n"
            "1. Entity Mapping\n"
            "   ```jsp\n"
            "   @Entity\n"
            "   @Id\n"
            '   @Column(name = "user_id")\n'
            '   @OneToMany(mappedBy = "owner")\n'
            "   public class User { <%= user.getName() %> }\n"
            "   ```\n"
            "2. Rjsp snippet\n"
            "   rjsp\n"
            "   ```\n"
            '   <%= request.getParameter("id") %>\n'
            "   ```\n"
            "3. Java label\n"
            "   java\n"
            "   ```\n"
            "   int x = 1;\n"
            "   ```\n"
            "4. Plain text label\n"
            "   text\n"
            "   ```\n"
            "   plain_note_line\n"
            "   ```\n"
            "5. Diagram label\n"
            "   diagram\n"
            "   ```\n"
            "   [A] --> [B]\n"
            "   ```\n"
            "6. Mindmap label\n"
            "   mindmap\n"
            "   ```\n"
            "   Root\n"
            "     LeafOne\n"
            "   ```\n"
            "7. Seventh item\n"
            "8. Eighth item\n"
            "9. Ninth item\n"
            "10. Tenth item\n"
            "11. Eleventh item\n"
            "12. Twelfth item\n"
        )
        cfg = RenderConfig(
            font_slot="blend",
            font_mode="element",
            ink_preset="dark_gel",
            paper_preset="ruled",
            title="Day 3 Notes",
            date_text="2026-12-26",
            page_numbers=True,
            footer=True,
            seed=42,
            offline=True,
        )
        with tempfile.TemporaryDirectory() as tmp:
            renderer = HandwritingRenderer(cfg)
            page_paths, sections = renderer.render_blocks_to_spool(parse_markdown(md), Path(tmp))
            out_pdf = Path(tmp) / "day3.pdf"
            from src.pdf_builder import save_spooled_pages_as_pdf

            save_spooled_pages_as_pdf(page_paths, out_pdf, page_sections=sections, delete_source_paths=True)
            blocks = extract_pdf_text_blocks(out_pdf)

        # Page 1 and subsequent CLI header Date: suppressed because Markdown declares Date: 2026-12-20.
        for page_idx, pb in enumerate(blocks, start=1):
            self.assertFalse(any("Date:" in ln for ln in pb[0].splitlines()), f"Header Date leaked on page {page_idx}")
            self.assertIn("Rendered: 2026-12-26", pb[2].splitlines())

        all_body_lines = []
        for pb in blocks:
            all_body_lines.extend(pb[1].splitlines())
        body_text = "\n".join(all_body_lines)

        # Fence labels must never appear in body text lines (standalone or trailing on list items).
        for fence_lbl in ("java", "jsp", "rjsp", "html", "text", "diagram", "mindmap"):
            self.assertNotIn(fence_lbl, [ln.strip() for ln in all_body_lines])
        self.assertIn("2. Rjsp snippet", all_body_lines)
        self.assertNotIn("rjsp", [ln.strip().lower() for ln in all_body_lines])

        # Explicit numbered list markers 1..12 stay literal (never mutated into circled digits or checkboxes).
        self.assertNotIn("☑", body_text)
        self.assertNotIn("☒", body_text)
        self.assertNotIn("☐", body_text)
        for expected in (
            "1. Entity Mapping",
            "2. Rjsp snippet",
            "7. Seventh item",
            "8. Eighth item",
            "9. Ninth item",
            "10. Tenth item",
            "11. Eleventh item",
            "12. Twelfth item",
        ):
            self.assertIn(expected, all_body_lines, f"Missing marker line: {expected!r}")

        # Literal @Id, @Column, <%= ... %>, mappedBy, =, and braces survive verbatim (and dedented cleanly).
        for literal in (
            "@Entity",
            "@Id",
            '@Column(name = "user_id")',
            '@OneToMany(mappedBy = "owner")',
            '<%= request.getParameter("id") %>',
        ):
            self.assertIn(literal, all_body_lines, f"Missing literal token in PDF 3 Tr text: {literal!r}")
        unwrapped_body = " ".join(ln.strip() for ln in all_body_lines)
        self.assertIn("public class User { <%= user.getName() %> }", unwrapped_body)

    def test_fence_badges_suppressed_keep_together_and_jsp_tags_protected(self) -> None:
        # 1) Explicit numbered items keep circled=False; literal ①–③ stay circled=True.
        parsed_lists = parse_markdown("1. One\n2. Two\n3. Three\n\n① First\n② Second\n")
        num_items = [b for b in parsed_lists if hasattr(b, "number")]
        self.assertEqual([(b.number, b.circled) for b in num_items], [(1, False), (2, False), (3, False), (1, True), (2, True)])

        # 2) Escaped/unescaped JSP tags and underscore methods stay intact without soft hyphens or mangling.
        jsp_line = (
            "Directives use *\\<%@ page isThreadSafe=\"true\" %\\>* while "
            "\u00ad*\\_jspService()* calls _jspService() alongside jspInit(), "
            "setMaxInactiveInterval(), <%= myAge %>, <%! int c = 0; %>, and <% out.print(c); %>."
        )
        blocks = parse_markdown(jsp_line)
        joined = "".join(s.text for s in blocks[0].spans)
        self.assertNotIn("\u00ad", joined)
        self.assertNotIn(r"\<", joined)
        self.assertNotIn(r"\>", joined)
        for token in (
            '<%@ page isThreadSafe="true" %>',
            "_jspService()",
            "jspInit()",
            "setMaxInactiveInterval()",
            "<%= myAge %>",
            "<%! int c = 0; %>",
            "<% out.print(c); %>",
        ):
            self.assertIn(token, joined, f"JSP token mangled: {token!r} not in {joined!r}")
        # Two _jspService() occurrences on the same line must not turn the text between them italic.
        self.assertFalse(any("calls" in s.text and s.italic for s in blocks[0].spans))

        # 3) Atomic JSP tag wrapping never splits <%= myAge %> or <%! int c = 0; %> across lines.
        cfg = RenderConfig(font_slot="blend", font_mode="element", ink_preset="dark_gel", paper_preset="ruled", seed=9, offline=True)
        r = HandwritingRenderer(cfg)
        wrap_spans = parse_markdown("A long prefix phrase pushing tags near margin <%= myAge %> and <%! int c = 0; %>.")[0].spans
        wrapped_lines = ["".join(s.text for s in ln) for ln in r._wrap_spans(wrap_spans, max_width=760.0, base_font=r.body_font)]
        for atomic_tag in ("<%= myAge %>", "<%! int c = 0; %>"):
            self.assertTrue(any(atomic_tag in ln for ln in wrapped_lines), f"Tag broke across lines: {wrapped_lines}")

        # 4) Fence-language labels (jsp, rjsp, java, html, text, diagram, mindmap) never render badge pills.
        from src.renderer import _SUPPRESSED_FENCE_LABELS
        for lang in ("jsp", "rjsp", "java", "html", "text", "diagram", "mindmap"):
            self.assertIn(lang, _SUPPRESSED_FENCE_LABELS)

        # 5) Short JSP directive heading + code block and short callout stay together across page breaks.
        filler = "\n\n".join(f"Filler paragraph {i:02d} explaining servlet dispatch." for i in range(1, 21))
        cohesion_md = (
            f"{filler}\n\n"
            "## JSP Directives\n\n"
            "```jsp\n"
            '<%@ page session="true" isThreadSafe="true" %>\n'
            '<%@ include file="header.jsp" %>\n'
            '<%@ taglib prefix="c" uri="jakarta.tags.core" %>\n'
            "```\n\n"
            "> Note: Line 1 of directive callout.\n"
            "> Line 2 of directive callout.\n"
            "> Line 3 of directive callout.\n"
            "> Line 4 of directive callout.\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            r2 = HandwritingRenderer(cfg)
            _, secs = r2.render_blocks_to_spool(parse_markdown(cohesion_md), Path(tmp))
        self.assertGreaterEqual(len(r2._code_block_placements), 1)
        code_place = r2._code_block_placements[0]
        self.assertEqual(code_place["chunks"], 1, f"Short JSP directive block split across pages: {code_place}")
        # Heading "JSP Directives" must sit on the same page as the code block (never stranded on page 1).
        target_pg = code_place["pages"][0]
        self.assertTrue(any("JSP Directives" in ln for ln in secs[target_pg - 1].body))
        # Multi-line callout must not split mid-callout when it fits on one page.
        callout_pages = [
            idx for idx, s in enumerate(secs, start=1) if any("Line 1 of directive callout." in ln for ln in s.body)
        ]
        self.assertEqual(len(callout_pages), 1)
        c_body = " ".join(ln.strip() for ln in secs[callout_pages[0] - 1].body)
        self.assertIn("Line 4 of directive callout.", c_body)


if __name__ == "__main__":
    unittest.main()
