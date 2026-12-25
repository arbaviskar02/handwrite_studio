"""Markdown technical formatter parser producing typed blocks and inline spans."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List, Tuple, Union

HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})\s*([A-Za-z0-9_+#.\-]*)\s*$")
BULLET_RE = re.compile(r"^([ \t]*)([-*+])\s+(.*)$")
NUMBERED_RE = re.compile(r"^([ \t]*)(\d+)[.)]\s+(.*)$")
HR_RE = re.compile(r"^\s*(?:-\s*-\s*-+|\*\s*\*\s*\*+|_\s*_\s*_+)\s*$")
CALLOUT_LABEL_RE = re.compile(
    r"^(?:\*\*|__)?(Note|Important|Tip|Warning|Caution)(?:\*\*|__)?\s*:\s*(?:\*\*|__)?\s*(.*)$",
    re.IGNORECASE,
)
TABLE_SEP_CELL_RE = re.compile(r"^:?-{2,}:?$")
LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")


@dataclass(frozen=True)
class InlineSpan:
    """Styled inline text segment."""

    text: str
    bold: bool = False
    italic: bool = False
    highlight: bool = False
    code: bool = False


@dataclass(frozen=True)
class HeadingBlock:
    """Markdown heading (levels 1..6)."""

    level: int
    spans: List[InlineSpan]


@dataclass(frozen=True)
class ParagraphBlock:
    """Plain paragraph block."""

    spans: List[InlineSpan]


@dataclass(frozen=True)
class BulletItemBlock:
    """Unordered list item with nesting depth and bullet marker preference."""

    spans: List[InlineSpan]
    indent: int = 0
    marker: str = "dot"


@dataclass(frozen=True)
class NumberedItemBlock:
    """Ordered list item with nesting depth."""

    number: int
    spans: List[InlineSpan]
    indent: int = 0


@dataclass(frozen=True)
class CodeBlock:
    """Fenced code block preserving literal lines and indentation."""

    code: str
    language: str = ""


@dataclass(frozen=True)
class CalloutBlock:
    """Blockquote or labeled callout (``> Note:``, ``> Important:``, etc.)."""

    kind: str
    label: str
    paragraphs: List[List[InlineSpan]] = field(default_factory=list)


@dataclass(frozen=True)
class TableBlock:
    """Markdown pipe table with headers, column alignments, and body rows."""

    headers: List[List[InlineSpan]]
    alignments: List[str]
    rows: List[List[List[InlineSpan]]]


@dataclass(frozen=True)
class HorizontalRuleBlock:
    """Hand-drawn horizontal divider rule."""


Block = Union[
    HeadingBlock,
    ParagraphBlock,
    BulletItemBlock,
    NumberedItemBlock,
    CodeBlock,
    CalloutBlock,
    TableBlock,
    HorizontalRuleBlock,
]


def _append_span(out: List[InlineSpan], span: InlineSpan) -> None:
    if not span.text:
        return
    if out:
        prev = out[-1]
        if (
            prev.bold == span.bold
            and prev.italic == span.italic
            and prev.highlight == span.highlight
            and prev.code == span.code
        ):
            out[-1] = InlineSpan(
                text=prev.text + span.text,
                bold=prev.bold,
                italic=prev.italic,
                highlight=prev.highlight,
                code=prev.code,
            )
            return
    out.append(span)


def _parse_inline_recursive(
    text: str,
    bold: bool = False,
    italic: bool = False,
    highlight: bool = False,
) -> List[InlineSpan]:
    """Parse ``code``, ``==highlight==``, ``**bold**``, and ``*italic*`` spans."""
    spans: List[InlineSpan] = []
    i = 0
    n = len(text)
    buf: List[str] = []

    def flush_buf() -> None:
        if buf:
            _append_span(
                spans,
                InlineSpan(text="".join(buf), bold=bold, italic=italic, highlight=highlight),
            )
            buf.clear()

    while i < n:
        # Escaped markdown marker.
        if text[i] == "\\" and i + 1 < n and text[i + 1] in r"\`*_{}[]()#+-.!~=|":
            buf.append(text[i + 1])
            i += 2
            continue

        # Inline code span (highest priority, literal contents).
        if text[i] == "`":
            end = text.find("`", i + 1)
            if end != -1:
                flush_buf()
                code_text = text[i + 1 : end]
                _append_span(
                    spans,
                    InlineSpan(
                        text=code_text,
                        bold=bold,
                        italic=italic,
                        highlight=highlight,
                        code=True,
                    ),
                )
                i = end + 1
                continue

        # Highlight span ==...==.
        if text.startswith("==", i):
            end = text.find("==", i + 2)
            if end != -1 and end > i + 2:
                flush_buf()
                inner = _parse_inline_recursive(
                    text[i + 2 : end],
                    bold=bold,
                    italic=italic,
                    highlight=True,
                )
                for s in inner:
                    _append_span(spans, s)
                i = end + 2
                continue

        # Bold span **...** or __...__.
        if text.startswith("**", i) or text.startswith("__", i):
            delim = text[i : i + 2]
            end = text.find(delim, i + 2)
            if end != -1 and end > i + 2:
                flush_buf()
                inner = _parse_inline_recursive(
                    text[i + 2 : end],
                    bold=True,
                    italic=italic,
                    highlight=highlight,
                )
                for s in inner:
                    _append_span(spans, s)
                i = end + 2
                continue

        # Italic span *...* or _..._.
        if text[i] in ("*", "_"):
            delim = text[i]
            # Avoid turning snake_case identifiers into italics.
            if delim == "_" and i > 0 and text[i - 1].isalnum():
                buf.append(text[i])
                i += 1
                continue
            end = text.find(delim, i + 1)
            if (
                end != -1
                and end > i + 1
                and not text[i + 1].isspace()
                and not text[end - 1].isspace()
                and not (delim == "_" and end + 1 < n and text[end + 1].isalnum())
            ):
                flush_buf()
                inner = _parse_inline_recursive(
                    text[i + 1 : end],
                    bold=bold,
                    italic=True,
                    highlight=highlight,
                )
                for s in inner:
                    _append_span(spans, s)
                i = end + 1
                continue

        buf.append(text[i])
        i += 1

    flush_buf()
    return spans


def parse_inline(text: str) -> List[InlineSpan]:
    """Parse inline Markdown formatting into a list of ``InlineSpan`` objects."""
    cleaned = LINK_RE.sub(r"\1", text)
    return _parse_inline_recursive(cleaned)


def _split_table_row(line: str) -> List[str]:
    """Split a Markdown pipe-table row respecting escaped pipes ``\\|``."""
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|") and not stripped.endswith(r"\|"):
        stripped = stripped[:-1]
    cells: List[str] = []
    cur: List[str] = []
    i = 0
    while i < len(stripped):
        if stripped[i] == "\\" and i + 1 < len(stripped) and stripped[i + 1] == "|":
            cur.append("|")
            i += 2
            continue
        if stripped[i] == "|":
            cells.append("".join(cur).strip())
            cur.clear()
        else:
            cur.append(stripped[i])
        i += 1
    cells.append("".join(cur).strip())
    return cells


def _parse_table_separator(line: str) -> Tuple[bool, List[str]]:
    """Return ``(is_valid_separator, alignments)`` for a Markdown table separator row."""
    if "|" not in line and "-" not in line:
        return False, []
    cells = _split_table_row(line)
    if not cells:
        return False, []
    alignments: List[str] = []
    for cell in cells:
        compact = cell.replace(" ", "")
        if not TABLE_SEP_CELL_RE.match(compact):
            return False, []
        if compact.startswith(":") and compact.endswith(":"):
            alignments.append("center")
        elif compact.endswith(":"):
            alignments.append("right")
        else:
            alignments.append("left")
    return True, alignments


def _indent_level(prefix: str) -> int:
    expanded = prefix.replace("\t", "    ")
    return len(expanded) // 2


def _parse_callout(lines: List[str]) -> CalloutBlock:
    """Group blockquote lines into a typed ``CalloutBlock``."""
    kind = "quote"
    label = ""
    paragraphs: List[List[InlineSpan]] = []
    current_para: List[str] = []

    def flush_para() -> None:
        if current_para:
            joined = " ".join(part.strip() for part in current_para if part.strip())
            if joined:
                paragraphs.append(parse_inline(joined))
            current_para.clear()

    first_nonempty_seen = False
    for raw in lines:
        text = raw.strip()
        if not text:
            flush_para()
            continue
        if not first_nonempty_seen:
            first_nonempty_seen = True
            match = CALLOUT_LABEL_RE.match(text)
            if match:
                raw_kind = match.group(1).lower()
                kind = raw_kind
                label = f"{match.group(1).capitalize()}:"
                remainder = match.group(2).strip()
                if remainder:
                    current_para.append(remainder)
                continue
        current_para.append(text)
    flush_para()

    return CalloutBlock(kind=kind, label=label, paragraphs=paragraphs)


def parse_markdown(text: str) -> List[Block]:
    """Parse Markdown or plain-text notes into structured layout blocks."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks: List[Block] = []
    i = 0
    n = len(lines)
    paragraph_buf: List[str] = []

    def flush_paragraph() -> None:
        if paragraph_buf:
            joined = " ".join(part.strip() for part in paragraph_buf if part.strip())
            if joined:
                blocks.append(ParagraphBlock(spans=parse_inline(joined)))
            paragraph_buf.clear()

    while i < n:
        line = lines[i]

        # Blank line terminates the active paragraph.
        if not line.strip():
            flush_paragraph()
            i += 1
            continue

        # Fenced code block.
        fence_match = FENCE_RE.match(line)
        if fence_match:
            flush_paragraph()
            fence_marker = fence_match.group(1)
            fence_char = fence_marker[0]
            fence_len = len(fence_marker)
            language = fence_match.group(2).strip()
            code_lines: List[str] = []
            i += 1
            while i < n:
                close_line = lines[i].lstrip()
                if close_line.startswith(fence_char * fence_len) and close_line.strip().strip(fence_char) == "":
                    i += 1
                    break
                code_lines.append(lines[i])
                i += 1
            blocks.append(CodeBlock(code="\n".join(code_lines), language=language))
            continue

        # Heading (#..######).
        heading_match = HEADING_RE.match(line)
        if heading_match:
            flush_paragraph()
            level = len(heading_match.group(1))
            blocks.append(HeadingBlock(level=level, spans=parse_inline(heading_match.group(2))))
            i += 1
            continue

        # Horizontal rule.
        if HR_RE.match(line):
            flush_paragraph()
            blocks.append(HorizontalRuleBlock())
            i += 1
            continue

        # Markdown table (requires header line + valid separator row).
        if "|" in line and i + 1 < n:
            is_sep, alignments = _parse_table_separator(lines[i + 1])
            if is_sep:
                flush_paragraph()
                raw_headers = _split_table_row(line)
                col_count = max(len(raw_headers), len(alignments))
                while len(raw_headers) < col_count:
                    raw_headers.append("")
                while len(alignments) < col_count:
                    alignments.append("left")
                headers = [parse_inline(cell) for cell in raw_headers[:col_count]]

                rows: List[List[List[InlineSpan]]] = []
                i += 2
                while i < n and lines[i].strip() and "|" in lines[i]:
                    raw_row = _split_table_row(lines[i])
                    while len(raw_row) < col_count:
                        raw_row.append("")
                    rows.append([parse_inline(cell) for cell in raw_row[:col_count]])
                    i += 1
                blocks.append(TableBlock(headers=headers, alignments=alignments, rows=rows))
                continue

        # Blockquote / callout.
        if line.lstrip().startswith(">"):
            flush_paragraph()
            quote_lines: List[str] = []
            while i < n and lines[i].lstrip().startswith(">"):
                stripped = lines[i].lstrip()[1:]
                if stripped.startswith(" "):
                    stripped = stripped[1:]
                quote_lines.append(stripped)
                i += 1
            blocks.append(_parse_callout(quote_lines))
            continue

        # Unordered bullet list.
        bullet_match = BULLET_RE.match(line)
        if bullet_match:
            flush_paragraph()
            indent = _indent_level(bullet_match.group(1))
            sym = bullet_match.group(2)
            # Distinguish '-' and '*' visually with dots/dashes/open circles.
            if indent >= 2:
                marker = "circle"
            elif sym == "*":
                marker = "dash"
            elif indent == 1:
                marker = "dash"
            else:
                marker = "dot"
            item_lines = [bullet_match.group(3).strip()]
            i += 1
            while i < n and lines[i].strip():
                if (
                    BULLET_RE.match(lines[i])
                    or NUMBERED_RE.match(lines[i])
                    or HEADING_RE.match(lines[i])
                    or FENCE_RE.match(lines[i])
                    or lines[i].lstrip().startswith(">")
                    or HR_RE.match(lines[i])
                ):
                    break
                if lines[i].startswith("  ") or lines[i].startswith("\t"):
                    item_lines.append(lines[i].strip())
                    i += 1
                else:
                    break
            blocks.append(BulletItemBlock(spans=parse_inline(" ".join(item_lines)), indent=indent, marker=marker))
            continue

        # Ordered numbered list.
        num_match = NUMBERED_RE.match(line)
        if num_match:
            flush_paragraph()
            indent = _indent_level(num_match.group(1))
            number = int(num_match.group(2))
            item_lines = [num_match.group(3).strip()]
            i += 1
            while i < n and lines[i].strip():
                if (
                    BULLET_RE.match(lines[i])
                    or NUMBERED_RE.match(lines[i])
                    or HEADING_RE.match(lines[i])
                    or FENCE_RE.match(lines[i])
                    or lines[i].lstrip().startswith(">")
                    or HR_RE.match(lines[i])
                ):
                    break
                if lines[i].startswith("  ") or lines[i].startswith("\t"):
                    item_lines.append(lines[i].strip())
                    i += 1
                else:
                    break
            blocks.append(NumberedItemBlock(number=number, spans=parse_inline(" ".join(item_lines)), indent=indent))
            continue

        paragraph_buf.append(line)
        i += 1

    flush_paragraph()
    return blocks
