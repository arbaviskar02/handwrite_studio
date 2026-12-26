"""Regression tests for native Pillow diagram/mind-map rendering and ![alt](path.png) embeds."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

from src.diagram_renderer import detect_diagram_kind, parse_ascii_boxes, parse_bracket_flow, parse_mindmap
from src.parser import CodeBlock, ImageBlock, parse_markdown
from src.pdf_builder import assemble_pdf_bytes, extract_pdf_text
from src.renderer import HandwritingRenderer, RenderConfig


class TestDiagramsAndMindMaps(unittest.TestCase):
    def test_detect_diagram_kind_and_code_safety(self) -> None:
        self.assertEqual(detect_diagram_kind("[A] --> [B]", "diagram"), "diagram")
        self.assertEqual(detect_diagram_kind("[A] <--> [B]", "text"), "diagram")
        self.assertEqual(detect_diagram_kind("+---+\n| X |\n+---+", ""), "diagram")
        self.assertEqual(detect_diagram_kind("Root\n  Child A\n  Child B", "mindmap"), "mindmap")

        # Never hijack real code blocks.
        self.assertIsNone(detect_diagram_kind("[A] --> [B]", "java"))
        self.assertIsNone(detect_diagram_kind("+---+\n| X |\n+---+", "jsp"))
        self.assertIsNone(detect_diagram_kind("if (a --> b) { }", "xml"))

        # Unrecognized diagram content triggers monospace fallback (returns None).
        self.assertIsNone(detect_diagram_kind("just random text\nwithout boxes or arrows", "diagram"))

    def test_bare_diagram_and_mindmap_labels_stripped(self) -> None:
        md = (
            "diagram\n"
            "```\n"
            "[Client] --> [Server]\n"
            "```\n\n"
            "- mindmap\n"
            "```\n"
            "Core\n"
            "  Alpha\n"
            "  Beta\n"
            "```\n"
        )
        blocks = parse_markdown(md)
        self.assertEqual(len(blocks), 2)
        self.assertTrue(all(isinstance(b, CodeBlock) for b in blocks))
        self.assertEqual([b.language for b in blocks if isinstance(b, CodeBlock)], ["diagram", "mindmap"])

    def test_bracket_flow_renders_deterministically_and_extracts_labels(self) -> None:
        md = (
            "# Request Flow\n\n"
            "```diagram\n"
            "[Client] --> [Web Server]\n"
            "[Web Server] <--> |HTTP| [Servlet Container]\n"
            "[Servlet Container] --> [Database]\n"
            "```\n"
        )
        blocks = parse_markdown(md)
        cfg = RenderConfig(
            font_slot="blend",
            font_mode="element",
            ink_preset="dark_gel",
            paper_preset="ruled",
            seed=42,
            offline=True,
        )
        r1 = HandwritingRenderer(cfg)
        pages1, sections1 = r1.render_blocks_with_sections(blocks)
        r2 = HandwritingRenderer(cfg)
        pages2, _ = r2.render_blocks_with_sections(blocks)

        self.assertEqual(pages1[0].tobytes(), pages2[0].tobytes())
        self.assertEqual(len(r1._code_block_placements), 1)
        self.assertEqual(r1._code_block_placements[0]["kind"], "diagram")
        self.assertEqual(r1._code_block_placements[0]["chunks"], 1)

        with tempfile.TemporaryDirectory() as tmp:
            pdf_path = Path(tmp) / "flow.pdf"
            pdf_path.write_bytes(assemble_pdf_bytes(pages1, page_sections=sections1))
            text = "\n".join(extract_pdf_text(pdf_path))
        for label in ("Client", "Web Server", "Servlet Container", "Database", "HTTP"):
            self.assertIn(label, text)
        self.assertNotIn("\ndiagram\n", f"\n{text}\n")

    def test_mindmap_renders_with_scan_and_extracts_tree_labels(self) -> None:
        md = (
            "```mindmap\n"
            "Jakarta EE\n"
            "  Web Layer\n"
            "    Servlet\n"
            "    JSP\n"
            "  Business Layer\n"
            "    EJB\n"
            "    CDI\n"
            "  Containers\n"
            "    Web Container\n"
            "    EJB Container\n"
            "  Security\n"
            "    JAAS\n"
            "```\n"
        )
        tree = parse_mindmap(md.splitlines()[1:-1][0] + "\n" + "\n".join(md.splitlines()[2:-1]))
        self.assertIsNotNone(tree)
        cfg = RenderConfig(
            font_slot="blend",
            font_mode="element",
            ink_preset="dark_gel",
            paper_preset="ruled",
            scan_effect=True,
            seed=99,
            offline=True,
        )
        renderer = HandwritingRenderer(cfg)
        pages, sections = renderer.render_blocks_with_sections(parse_markdown(md))
        self.assertEqual(len(pages), 1)
        self.assertEqual(renderer._code_block_placements[0]["kind"], "mindmap")
        self.assertEqual(renderer._code_block_placements[0]["chunks"], 1)

        with tempfile.TemporaryDirectory() as tmp:
            pdf_path = Path(tmp) / "mindmap.pdf"
            pdf_path.write_bytes(assemble_pdf_bytes(pages, page_sections=sections))
            text = "\n".join(extract_pdf_text(pdf_path))
        for label in ("Jakarta EE", "Web Layer", "Servlet", "JSP", "Business Layer", "EJB Container", "JAAS"):
            self.assertIn(label, text)
        self.assertNotIn("\nmindmap\n", f"\n{text}\n")

    def test_unrecognized_diagram_falls_back_to_monospace_box(self) -> None:
        md = "```diagram\nnot a structured diagram\nplain fallback line\n```\n"
        cfg = RenderConfig(font_slot="blend", ink_preset="dark_gel", paper_preset="ruled", seed=5, offline=True)
        renderer = HandwritingRenderer(cfg)
        pages, sections = renderer.render_blocks_with_sections(parse_markdown(md))
        self.assertEqual(len(pages), 1)
        self.assertEqual(len(renderer._code_block_placements), 1)
        self.assertNotIn("kind", renderer._code_block_placements[0])
        joined = sections[0].combined_text()
        self.assertIn("not a structured diagram", joined)
        self.assertIn("plain fallback line", joined)

    def test_tall_vertical_diagram_scales_atomically_on_one_page(self) -> None:
        steps = []
        for idx in range(1, 13):
            steps.append(f"[Step {idx:02d} Processing]")
            if idx < 12:
                steps.append("|")
                steps.append("v")
        md = "```diagram\n" + "\n".join(steps) + "\n```\n"
        cfg = RenderConfig(font_slot="blend", ink_preset="dark_gel", paper_preset="ruled", seed=17, offline=True)
        renderer = HandwritingRenderer(cfg)
        pages, _ = renderer.render_blocks_with_sections(parse_markdown(md))
        self.assertEqual(len(pages), 1)
        self.assertEqual(renderer._code_block_placements[0]["chunks"], 1)
        self.assertEqual(renderer._code_block_placements[0]["pages"], [1])

    def test_image_embed_multiply_drops_white_bg_and_handles_missing_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            img_path = tmp_path / "sketch.png"
            sketch = Image.new("RGB", (600, 260), (255, 255, 255))
            dr = ImageDraw.Draw(sketch)
            dr.rectangle([260, 90, 340, 170], fill=(15, 18, 25))
            sketch.save(img_path)

            md = "![System Sketch](sketch.png)\n\n![Missing Diagram](no_such_file.png)\n"
            blocks = parse_markdown(md)
            self.assertEqual(len(blocks), 2)
            self.assertTrue(all(isinstance(b, ImageBlock) for b in blocks))

            # Render baseline ruled page without image to verify white bg drops cleanly via multiply.
            cfg_plain = RenderConfig(font_slot="blend", ink_preset="dark_gel", paper_preset="ruled", seed=7, offline=True)
            base_page = HandwritingRenderer(cfg_plain).render_blocks([])[0]

            cfg = RenderConfig(
                font_slot="blend",
                ink_preset="dark_gel",
                paper_preset="ruled",
                seed=7,
                offline=True,
                base_dir=tmp_path,
            )
            renderer = HandwritingRenderer(cfg)
            pages, sections = renderer.render_blocks_with_sections(blocks)
            self.assertEqual(len(pages), 1)
            self.assertEqual(len(renderer._image_placements), 2)
            self.assertEqual(renderer._image_placements[0]["status"], "embedded")
            self.assertEqual(renderer._image_placements[1]["status"], "fallback")

            # Verify dark rectangle darkened the page while white corner inside image matched base paper.
            diff = ImageChops.difference(base_page, pages[0])
            self.assertIsNotNone(diff.getbbox())
            page_txt = sections[0].combined_text()
            self.assertIn("System Sketch", page_txt)
            self.assertIn("[Image missing: Missing Diagram]", page_txt)

            # White top-left corner inside the embedded PNG area must equal base_page pixel.
            dx = int(round(renderer.layout.left_px + (renderer.layout.content_width_px - renderer._image_placements[0]["size"][0]) / 2.0))
            dy = int(round(renderer.layout.first_line_px - renderer.layout.line_height_px * 0.25))
            self.assertEqual(pages[0].getpixel((dx + 8, dy + 8)), base_page.getpixel((dx + 8, dy + 8)))

    def test_ascii_box_and_bracket_parsers_handle_nested_and_bidir(self) -> None:
        nested = (
            "+----------------------+\n"
            "| Outer Container      |\n"
            "|  +----------------+  |\n"
            "|  | init()         |  |\n"
            "|  |   |            |  |\n"
            "|  |   v            |  |\n"
            "|  | destroy()      |  |\n"
            "|  +----------------+  |\n"
            "+----------------------+"
        )
        roots = parse_ascii_boxes(nested)
        self.assertIsNotNone(roots)
        assert roots is not None
        self.assertEqual(len(roots), 1)
        self.assertEqual(len(roots[0].children), 1)

        graph = parse_bracket_flow("[Browser] <--> [Tomcat] --> [JSP]")
        self.assertIsNotNone(graph)
        assert graph is not None
        self.assertEqual(len(graph.nodes), 3)
        self.assertEqual(len(graph.edges), 2)
        self.assertTrue(graph.edges[0].bidirectional)
        self.assertFalse(graph.edges[1].bidirectional)


if __name__ == "__main__":
    unittest.main()
