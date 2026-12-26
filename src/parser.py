"""Markdown parser with JSP/Java tag preservation, inline highlight tags, underlines, and ①–⑧ lists."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple, Union

HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
FENCE_RE = re.compile(r"^[ \t]*(`{3,}|~{3,})[ \t]*([^`\r\n]*?)[ \t]*$")
_BARE_FENCE_LABEL_RE = re.compile(
    r"^[ \t]*(?:[-*][ \t]+)?(text|txt|plain|diagram|mindmap|flow|flowchart|ascii|java|jsp|rjsp|xml|html|css|js|javascript|ts|typescript|python|py|sql|json|bash|sh|yaml|yml|c|cpp)[ \t]*$",
    re.IGNORECASE,
)
IMAGE_LINE_RE = re.compile(
    r"^[ \t]*!\[([^\]]*)\]\((?:<([^>]+)>|([^)\"\s]+))(?:[ \t]+\"([^\"]*)\")?\)[ \t]*$"
)


def _normalize_fence_language(raw_info: str) -> str:
    """Strip bullet prefixes/extra whitespace from fence info strings like '- java' or 'text'."""
    cleaned = raw_info.strip()
    cleaned = re.sub(r"^[-*•]+[ \t]*", "", cleaned).strip()
    if not cleaned:
        return ""
    token = cleaned.split()[0].strip().lower()
    return token


BULLET_RE = re.compile(r"^([ \t]*)([-*+])\s+(.*)$")
NUMBERED_RE = re.compile(r"^([ \t]*)(\d+)[.)]\s+(.*)$")
CIRCLED_LIST_RE = re.compile(r"^([ \t]*)([①②③④⑤⑥⑦⑧])\s*(.*)$")
HR_RE = re.compile(r"^\s*(?:-\s*-\s*-+|\*\s*\*\s*\*+|_\s*_\s*_+)\s*$")
CALLOUT_LABEL_RE = re.compile(
    r"^(?:\*\*|__)?(Exam[\s-]+Trap|Gotcha|Note|Important|Tip|Warning|Caution|Trap)(?:\*\*|__)?\s*:\s*(?:\*\*|__)?\s*(.*)$",
    re.IGNORECASE,
)
EXAM_TRAP_LINE_RE = re.compile(
    r"^[ \t]*(?:\*\*|__)?(Exam[\s-]+Trap|Trap)(?:\*\*|__)?\s*:\s*(?:\*\*|__)?\s*(.*)$",
    re.IGNORECASE,
)
TABLE_SEP_CELL_RE = re.compile(r"^:?-{2,}:?$")
LINK_RE = re.compile(r"\[([^\[\]]+)\]\(([^)\s]+)\)")
HL_OPEN_RE = re.compile(r"\[hl:([a-zA-Z_]+)\]")
CIRCLE_OPEN_TAG = "[circle]"
CIRCLE_CLOSE_TAG = "[/circle]"
UNDERLINE_OPEN_RE = re.compile(r"<u>", re.IGNORECASE)
UNDERLINE_CLOSE_RE = re.compile(r"</u>", re.IGNORECASE)
_UNDERSCORE_METHOD_RE = re.compile(r"_[A-Za-z][A-Za-z0-9_]*\(\)")
# Annotation pattern (e.g. @Entity, @OneToMany(mappedBy = "owner"), @JoinColumn(name = "id")).
_JAVA_ANNOTATION_RE = re.compile(r"@[A-Za-z_][A-Za-z0-9_]*(?:\([^\n)]{0,120}\))?")
# Java generic type (supports 1 level of nested generics such as ResponseEntity<List<User>>).
_JAVA_GENERIC_RE = re.compile(
    r"\b[A-Z][A-Za-z0-9_]*<(?:[A-Za-z0-9_?., \[\]]+|<[A-Za-z0-9_?., \[\]]+>)+>"
)
_KNOWN_PROTECTED_IDENTS = (
    "setMaxInactiveInterval()",
    "setMaxInactiveInterval",
    "jspInit()",
    "jspInit",
    "jspDestroy()",
    "jspDestroy",
    "isThreadSafe",
    "ResponseEntity",
    "JpaRepository",
)
_PROTECTED_IDENT_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:"
    + "|".join(re.escape(tok) for tok in sorted(_KNOWN_PROTECTED_IDENTS, key=len, reverse=True))
    + r")(?![A-Za-z0-9_])"
)
_TOKEN_SENTINEL_RE = re.compile(r"\x01HWTOK(\d+)\x01")

CIRCLED_DIGIT_MAP = {
    "①": 1,
    "②": 2,
    "③": 3,
    "④": 4,
    "⑤": 5,
    "⑥": 6,
    "⑦": 7,
    "⑧": 8,
}


@dataclass(frozen=True)
class InlineSpan:
    """Styled inline text segment."""

    text: str
    bold: bool = False
    italic: bool = False
    highlight: bool = False
    highlight_color: Optional[str] = None
    underline: bool = False
    circled: bool = False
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
    """Ordered list item (supports standard digits and native ①–⑧ circled items)."""

    number: int
    spans: List[InlineSpan]
    indent: int = 0
    circled: bool = False


@dataclass(frozen=True)
class CodeBlock:
    """Fenced code block preserving literal brackets, quotes, JSP tags, and indentation."""

    code: str
    language: str = ""


@dataclass(frozen=True)
class CalloutBlock:
    """Blockquote or labeled callout (``> Note:``, ``> Important:``, ``> Exam Trap:``, etc.)."""

    kind: str
    label: str
    paragraphs: List[List[InlineSpan]] = field(default_factory=list)
    is_exam_trap: bool = False
    meta: dict = field(default_factory=dict)


@dataclass(frozen=True)
class TableBlock:
    """Markdown pipe table with headers, column alignments, and body rows."""

    headers: List[List[InlineSpan]]
    alignments: List[str]
    rows: List[List[List[InlineSpan]]]


@dataclass(frozen=True)
class ImageBlock:
    """Standalone embedded image block (``![alt](path.png)``)."""

    alt: str
    path: str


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
    ImageBlock,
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
            and prev.highlight_color == span.highlight_color
            and prev.underline == span.underline
            and prev.circled == span.circled
            and prev.code == span.code
        ):
            out[-1] = InlineSpan(
                text=prev.text + span.text,
                bold=prev.bold,
                italic=prev.italic,
                highlight=prev.highlight,
                highlight_color=prev.highlight_color,
                underline=prev.underline,
                circled=prev.circled,
                code=prev.code,
            )
            return
    out.append(span)


def _find_matching_tag_close(text: str, start_idx: int, close_token: str, case_insensitive: bool = False) -> int:
    if not case_insensitive:
        return text.find(close_token, start_idx)
    return text.lower().find(close_token.lower(), start_idx)


def _parse_inline_recursive(
    text: str,
    bold: bool = False,
    italic: bool = False,
    highlight: bool = False,
    highlight_color: Optional[str] = None,
    underline: bool = False,
    circled: bool = False,
) -> List[InlineSpan]:
    """Parse inline formatting while preserving JSP/Java angle-bracket tags literally."""
    spans: List[InlineSpan] = []
    i = 0
    n = len(text)
    buf: List[str] = []

    def flush_buf() -> None:
        if buf:
            _append_span(
                spans,
                InlineSpan(
                    text="".join(buf),
                    bold=bold,
                    italic=italic,
                    highlight=highlight,
                    highlight_color=highlight_color,
                    underline=underline,
                    circled=circled,
                ),
            )
            buf.clear()

    while i < n:
        # Strip invisible soft hyphens (e.g., before *\_jspService()* in exported notes).
        if text[i] == "\u00ad":
            i += 1
            continue

        # Preserve escaped JSP scriptlets/expressions (\<%@ ... %\>, \<%= ... %>, etc.) verbatim.
        if text.startswith(r"\<%", i):
            end_jsp = text.find("%>", i + 3)
            esc_end = text.find(r"%\>", i + 3)
            if esc_end != -1 and (end_jsp == -1 or esc_end < end_jsp):
                raw_tag = text[i : esc_end + 3]
                next_i = esc_end + 3
            elif end_jsp != -1:
                raw_tag = text[i : end_jsp + 2]
                next_i = end_jsp + 2
            else:
                raw_tag = ""
                next_i = i
            if raw_tag:
                clean_tag = (
                    raw_tag.replace(r"\<", "<")
                    .replace(r"\>", ">")
                    .replace(r"\%", "%")
                    .replace(r"\=", "=")
                    .replace(r"\_", "_")
                )
                buf.append(clean_tag)
                i = next_i
                continue

        # Escaped punctuation marker (never strip backslashes inside code spans).
        if text[i] == "\\" and i + 1 < n and text[i + 1] in r"\`*_{}[]()#+-.!~=|<>%":
            buf.append(text[i + 1])
            i += 2
            continue

        # Inline code span (highest priority — literal contents including JSP tags).
        if text[i] == "`":
            end = text.find("`", i + 1)
            if end != -1:
                flush_buf()
                _append_span(
                    spans,
                    InlineSpan(
                        text=text[i + 1 : end],
                        bold=bold,
                        italic=italic,
                        highlight=highlight,
                        highlight_color=highlight_color,
                        underline=underline,
                        circled=circled,
                        code=True,
                    ),
                )
                i = end + 1
                continue

        # Explicit inline highlighter tag: [hl:green]text[/hl]
        hl_match = HL_OPEN_RE.match(text, i)
        if hl_match:
            end = _find_matching_tag_close(text, hl_match.end(), "[/hl]", case_insensitive=True)
            if end != -1:
                flush_buf()
                inner_color = hl_match.group(1).lower()
                inner = _parse_inline_recursive(
                    text[hl_match.end() : end],
                    bold=bold,
                    italic=italic,
                    highlight=True,
                    highlight_color=inner_color,
                    underline=underline,
                    circled=circled,
                )
                for s in inner:
                    _append_span(spans, s)
                i = end + len("[/hl]")
                continue

        # Explicit circled term annotation: [circle]key term[/circle]
        if text.lower().startswith(CIRCLE_OPEN_TAG, i):
            start_inner = i + len(CIRCLE_OPEN_TAG)
            end = _find_matching_tag_close(text, start_inner, CIRCLE_CLOSE_TAG, case_insensitive=True)
            if end != -1:
                flush_buf()
                inner = _parse_inline_recursive(
                    text[start_inner:end],
                    bold=bold,
                    italic=italic,
                    highlight=highlight,
                    highlight_color=highlight_color,
                    underline=underline,
                    circled=True,
                )
                for s in inner:
                    _append_span(spans, s)
                i = end + len(CIRCLE_CLOSE_TAG)
                continue

        # Wobbly underline HTML tag <u>...</u> — strictly only matches <u>, leaving JSP/Java tags intact!
        u_match = UNDERLINE_OPEN_RE.match(text, i)
        if u_match:
            close_match = UNDERLINE_CLOSE_RE.search(text, u_match.end())
            if close_match:
                flush_buf()
                inner = _parse_inline_recursive(
                    text[u_match.end() : close_match.start()],
                    bold=bold,
                    italic=italic,
                    highlight=highlight,
                    highlight_color=highlight_color,
                    underline=True,
                    circled=circled,
                )
                for s in inner:
                    _append_span(spans, s)
                i = close_match.end()
                continue

        # Preserve JSP scriptlets/expressions/declarations/directives (<%= ... %>, <%! ... %>, <%@ ... %>, <% ... %>) literally!
        if text.startswith("<%", i):
            end_jsp = text.find("%>", i + 2)
            esc_end = text.find(r"%\>", i + 2)
            if end_jsp != -1 and (esc_end == -1 or end_jsp < esc_end):
                buf.append(text[i : end_jsp + 2])
                i = end_jsp + 2
                continue
            if esc_end != -1:
                clean_tag = (
                    text[i : esc_end + 3]
                    .replace(r"\<", "<")
                    .replace(r"\>", ">")
                    .replace(r"\%", "%")
                    .replace(r"\=", "=")
                    .replace(r"\_", "_")
                )
                buf.append(clean_tag)
                i = esc_end + 3
                continue
        if text[i] == "<" and i + 1 < n and (text[i + 1].isalpha() or text[i + 1] in "/!?:"):
            # Do not swallow unmatched '<' comparisons; only preserve balanced tag tokens.
            gt = text.find(">", i + 1)
            if gt != -1:
                candidate = text[i : gt + 1]
                # Ensure quotes inside JSP attributes are preserved cleanly without stripping.
                if "\n" not in candidate and "==" not in candidate:
                    buf.append(candidate)
                    i = gt + 1
                    continue

        # Default highlight span ==...==.
        if text.startswith("==", i):
            end = text.find("==", i + 2)
            if end != -1 and end > i + 2:
                flush_buf()
                inner = _parse_inline_recursive(
                    text[i + 2 : end],
                    bold=bold,
                    italic=italic,
                    highlight=True,
                    highlight_color=highlight_color,
                    underline=underline,
                    circled=circled,
                )
                for s in inner:
                    _append_span(spans, s)
                i = end + 2
                continue

        # Bold span **...**.
        if text.startswith("**", i):
            end = text.find("**", i + 2)
            if end != -1 and end > i + 2:
                flush_buf()
                inner = _parse_inline_recursive(
                    text[i + 2 : end],
                    bold=True,
                    italic=italic,
                    highlight=highlight,
                    highlight_color=highlight_color,
                    underline=underline,
                    circled=circled,
                )
                for s in inner:
                    _append_span(spans, s)
                i = end + 2
                continue

        # Wobbly underline span __...__.
        if text.startswith("__", i):
            end = text.find("__", i + 2)
            if end != -1 and end > i + 2:
                flush_buf()
                inner = _parse_inline_recursive(
                    text[i + 2 : end],
                    bold=bold,
                    italic=italic,
                    highlight=highlight,
                    highlight_color=highlight_color,
                    underline=True,
                    circled=circled,
                )
                for s in inner:
                    _append_span(spans, s)
                i = end + 2
                continue

        # Protect leading-underscore Java/JSP method tokens like _jspService() from italic pairing,
        # while still allowing balanced Markdown italics such as _service()_ / _init()_.
        if text[i] == "_" and (i == 0 or not text[i - 1].isalnum()):
            m_method = _UNDERSCORE_METHOD_RE.match(text, i)
            if m_method and not (m_method.end() < n and text[m_method.end()] == "_"):
                buf.append(m_method.group(0))
                i = m_method.end()
                continue

        # Italic span *...* or _..._.
        if text[i] in ("*", "_"):
            delim = text[i]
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
                    highlight_color=highlight_color,
                    underline=underline,
                    circled=circled,
                )
                for s in inner:
                    _append_span(spans, s)
                i = end + 1
                continue

        buf.append(text[i])
        i += 1

    flush_buf()
    return spans


def _protect_inline_tokens(text: str) -> Tuple[str, List[Tuple[str, bool]]]:
    """Deterministic pre-parse pass shielding code, JSP tags, Java generics/annotations, and identifiers.

    Each protected span is replaced with a private sentinel ``\\x01HWTOK{idx}\\x01`` so Markdown
    emphasis, link, and math-like scanners cannot mangle or split it. Returns ``(masked_text, tokens)``
    where each entry is ``(literal_text, is_inline_code)``.
    """
    # Remove null/sentinel control bytes and invisible soft hyphens before scanning.
    src = text.replace("\x01", "").replace("\u00ad", "")
    tokens: List[Tuple[str, bool]] = []
    out: List[str] = []
    i = 0
    n = len(src)

    def stash(raw: str, is_code: bool = False) -> str:
        idx = len(tokens)
        tokens.append((raw, is_code))
        return f"\x01HWTOK{idx}\x01"

    while i < n:
        # 1) Backtick inline code spans (highest priority — verbatim literal contents).
        if src[i] == "`":
            end = src.find("`", i + 1)
            if end != -1:
                out.append(stash(src[i + 1 : end], is_code=True))
                i = end + 1
                continue

        # 2) Escaped JSP directives/scriptlets (\<%@ ... %\>, \<%= ... %>, etc.).
        if src.startswith(r"\<%", i):
            end_jsp = src.find("%>", i + 3)
            esc_end = src.find(r"%\>", i + 3)
            if esc_end != -1 and (end_jsp == -1 or esc_end < end_jsp):
                raw_tag, next_i = src[i : esc_end + 3], esc_end + 3
            elif end_jsp != -1:
                raw_tag, next_i = src[i : end_jsp + 2], end_jsp + 2
            else:
                raw_tag, next_i = "", i
            if raw_tag:
                clean_tag = (
                    raw_tag.replace(r"\<", "<")
                    .replace(r"\>", ">")
                    .replace(r"\%", "%")
                    .replace(r"\=", "=")
                    .replace(r"\_", "_")
                )
                out.append(stash(clean_tag, is_code=False))
                i = next_i
                continue

        # 3) Unescaped JSP tags (<%= ... %>, <%! ... %>, <%@ ... %>, <% ... %>).
        if src.startswith("<%", i):
            end_jsp = src.find("%>", i + 2)
            esc_end = src.find(r"%\>", i + 2)
            if end_jsp != -1 and (esc_end == -1 or end_jsp < esc_end):
                out.append(stash(src[i : end_jsp + 2], is_code=False))
                i = end_jsp + 2
                continue
            if esc_end != -1:
                clean_tag = (
                    src[i : esc_end + 3]
                    .replace(r"\<", "<")
                    .replace(r"\>", ">")
                    .replace(r"\%", "%")
                    .replace(r"\=", "=")
                    .replace(r"\_", "_")
                )
                out.append(stash(clean_tag, is_code=False))
                i = esc_end + 3
                continue

        # 4) Java/Spring/Jakarta annotations (@Entity, @OneToMany(mappedBy = "owner"), @JoinColumn(...)).
        if src[i] == "@" and (i == 0 or not src[i - 1].isalnum()):
            m_ann = _JAVA_ANNOTATION_RE.match(src, i)
            if m_ann:
                out.append(stash(m_ann.group(0), is_code=False))
                i = m_ann.end()
                continue

        # 5) Java generic types (e.g. JpaRepository<Doctor, Integer>, ResponseEntity<List<User>>).
        if src[i].isupper() and (i == 0 or not src[i - 1].isalnum()):
            m_gen = _JAVA_GENERIC_RE.match(src, i)
            if m_gen:
                out.append(stash(m_gen.group(0), is_code=False))
                i = m_gen.end()
                continue

        # 6) Unclosed leading-underscore methods (e.g. _jspService()) — skip balanced _service()_ italics.
        if src[i] == "_" and (i == 0 or not src[i - 1].isalnum()):
            m_method = _UNDERSCORE_METHOD_RE.match(src, i)
            if m_method and not (m_method.end() < n and src[m_method.end()] == "_"):
                out.append(stash(m_method.group(0), is_code=False))
                i = m_method.end()
                continue

        # 7) Known high-risk identifiers (jspInit(), setMaxInactiveInterval(), isThreadSafe, ResponseEntity).
        if src[i].isalpha() and (i == 0 or not src[i - 1].isalnum()):
            m_ident = _PROTECTED_IDENT_RE.match(src, i)
            if m_ident:
                out.append(stash(m_ident.group(0), is_code=False))
                i = m_ident.end()
                continue

        # 8) Skip escaped punctuation pair so e.g. \_jspService() keeps its escape for the inline parser.
        if src[i] == "\\" and i + 1 < n:
            out.append(src[i : i + 2])
            i += 2
            continue

        out.append(src[i])
        i += 1

    return "".join(out), tokens


def _restore_inline_tokens(spans: Sequence[InlineSpan], tokens: Sequence[Tuple[str, bool]]) -> List[InlineSpan]:
    """Expand sentinel placeholders back into literal ``InlineSpan`` segments."""
    if not tokens:
        return list(spans)
    restored: List[InlineSpan] = []
    for sp in spans:
        if "\x01HWTOK" not in sp.text:
            _append_span(restored, sp)
            continue
        pos = 0
        for m in _TOKEN_SENTINEL_RE.finditer(sp.text):
            if m.start() > pos:
                _append_span(
                    restored,
                    InlineSpan(
                        text=sp.text[pos : m.start()],
                        bold=sp.bold,
                        italic=sp.italic,
                        highlight=sp.highlight,
                        highlight_color=sp.highlight_color,
                        underline=sp.underline,
                        circled=sp.circled,
                        code=sp.code,
                    ),
                )
            tok_idx = int(m.group(1))
            if 0 <= tok_idx < len(tokens):
                tok_text, tok_is_code = tokens[tok_idx]
                _append_span(
                    restored,
                    InlineSpan(
                        text=tok_text,
                        bold=sp.bold,
                        italic=sp.italic,
                        highlight=sp.highlight,
                        highlight_color=sp.highlight_color,
                        underline=sp.underline,
                        circled=sp.circled,
                        code=sp.code or tok_is_code,
                    ),
                )
            pos = m.end()
        if pos < len(sp.text):
            _append_span(
                restored,
                InlineSpan(
                    text=sp.text[pos:],
                    bold=sp.bold,
                    italic=sp.italic,
                    highlight=sp.highlight,
                    highlight_color=sp.highlight_color,
                    underline=sp.underline,
                    circled=sp.circled,
                    code=sp.code,
                ),
            )
    return restored


def parse_inline(text: str) -> List[InlineSpan]:
    """Parse inline Markdown formatting while preserving literal JSP/HTML/Java tags and generics."""
    masked, tokens = _protect_inline_tokens(text)
    cleaned = LINK_RE.sub(r"\1", masked)
    spans = _parse_inline_recursive(cleaned)
    return _restore_inline_tokens(spans, tokens)


def _split_table_row(line: str) -> List[str]:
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
    return len(prefix.replace("\t", "    ")) // 2


def _extract_callout_meta(raw_kind: str, paragraphs: Sequence[Sequence[InlineSpan]]) -> dict:
    plain = " ".join("".join(s.text for s in p).strip() for p in paragraphs).strip()
    nums = re.findall(r"(?<![A-Za-z0-9_])\d+(?![A-Za-z0-9_])", plain)
    meta: dict = {"raw_kind": raw_kind}
    if nums:
        meta["numbers"] = nums
    return meta


def _parse_callout(lines: List[str], force_exam_trap: bool = False) -> CalloutBlock:
    kind = "exam_trap" if force_exam_trap else "quote"
    label = "Exam Trap:" if force_exam_trap else ""
    raw_kind = "exam_trap" if force_exam_trap else "quote"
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
                raw_lbl = re.sub(r"[\s-]+", " ", match.group(1).strip()).lower()
                raw_kind = raw_lbl
                if raw_lbl in ("exam trap", "trap", "gotcha"):
                    kind = "exam_trap"
                    label = "Exam Trap:" if raw_lbl != "gotcha" else "Gotcha:"
                else:
                    kind = raw_lbl
                    label = f"{raw_lbl.capitalize()}:"
                remainder = match.group(2).strip()
                if remainder:
                    current_para.append(remainder)
                continue
        current_para.append(text)
    flush_para()

    is_trap = force_exam_trap or kind == "exam_trap"
    return CalloutBlock(
        kind=kind,
        label=label,
        paragraphs=paragraphs,
        is_exam_trap=is_trap,
        meta=_extract_callout_meta(raw_kind, paragraphs),
    )


def _starts_structural_block(line: str) -> bool:
    return bool(
        BULLET_RE.match(line)
        or NUMBERED_RE.match(line)
        or CIRCLED_LIST_RE.match(line)
        or HEADING_RE.match(line)
        or FENCE_RE.match(line)
        or IMAGE_LINE_RE.match(line)
        or EXAM_TRAP_LINE_RE.match(line)
        or line.lstrip().startswith(">")
        or HR_RE.match(line)
    )


def _is_bare_fence_label_before_fence(lines: List[str], idx: int) -> bool:
    """Return True if ``lines[idx]`` is a standalone fence label right before a fence."""
    if not _BARE_FENCE_LABEL_RE.match(lines[idx]):
        return False
    look_idx = idx + 1
    n = len(lines)
    while look_idx < n and not lines[look_idx].strip():
        look_idx += 1
    if look_idx >= n:
        return False
    return bool(FENCE_RE.match(lines[look_idx]))


def _dedent_fence_lines(code_lines: List[str], fence_line: str) -> List[str]:
    """Strip common indentation matching an indented opening fence while preserving inner indentation."""
    expanded_fence = fence_line.expandtabs(4)
    fence_indent = len(expanded_fence) - len(expanded_fence.lstrip(" "))
    if fence_indent <= 0:
        return code_lines
    out: List[str] = []
    for raw in code_lines:
        if not raw.strip():
            out.append("")
            continue
        expanded = raw.expandtabs(4)
        lead = len(expanded) - len(expanded.lstrip(" "))
        strip_n = min(fence_indent, lead)
        out.append(expanded[strip_n:])
    return out


def parse_markdown(text: str) -> List[Block]:
    """Parse Markdown or plain-text notes into structured layout blocks."""
    lines = text.replace("\u00ad", "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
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

        if not line.strip():
            flush_paragraph()
            i += 1
            continue

        # Standalone image embed: ![alt](path.png)
        img_match = IMAGE_LINE_RE.match(line)
        if img_match:
            flush_paragraph()
            alt_text = img_match.group(1).strip()
            img_path = (img_match.group(2) or img_match.group(3) or "").strip()
            blocks.append(ImageBlock(alt=alt_text, path=img_path))
            i += 1
            continue

        # Consume standalone fence label lines (e.g. 'text', 'java', '- java', 'jsp', 'rjsp', 'html', 'xml', 'diagram', 'mindmap')
        # immediately preceding an opening fence so they never render as body text.
        bare_label_match = _BARE_FENCE_LABEL_RE.match(line)
        if bare_label_match:
            look_idx = i + 1
            while look_idx < n and not lines[look_idx].strip():
                look_idx += 1
            if look_idx < n:
                next_fence = FENCE_RE.match(lines[look_idx])
                if next_fence:
                    flush_paragraph()
                    fence_line = lines[look_idx]
                    fence_marker = next_fence.group(1)
                    fence_char = fence_marker[0]
                    fence_len = len(fence_marker)
                    fence_lang = _normalize_fence_language(next_fence.group(2))
                    language = fence_lang or bare_label_match.group(1).lower()
                    code_lines: List[str] = []
                    i = look_idx + 1
                    while i < n:
                        close_line = lines[i].lstrip()
                        if close_line.startswith(fence_char * fence_len) and close_line.strip().strip(fence_char) == "":
                            i += 1
                            break
                        code_lines.append(lines[i])
                        i += 1
                    dedented = _dedent_fence_lines(code_lines, fence_line)
                    blocks.append(CodeBlock(code="\n".join(dedented), language=language))
                    continue

        # Fenced code block — verbatim preservation of brackets, quotes, JSP tags, and relative indentation.
        fence_match = FENCE_RE.match(line)
        if fence_match:
            flush_paragraph()
            fence_line = line
            fence_marker = fence_match.group(1)
            fence_char = fence_marker[0]
            fence_len = len(fence_marker)
            language = _normalize_fence_language(fence_match.group(2))
            code_lines = []
            i += 1
            while i < n:
                close_line = lines[i].lstrip()
                if close_line.startswith(fence_char * fence_len) and close_line.strip().strip(fence_char) == "":
                    i += 1
                    break
                code_lines.append(lines[i])
                i += 1
            dedented = _dedent_fence_lines(code_lines, fence_line)
            blocks.append(CodeBlock(code="\n".join(dedented), language=language))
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

        # Markdown pipe table.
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

        # Standalone Exam Trap line (e.g. '**Exam Trap:** 7 relationships exist' or 'Exam Trap: ...').
        trap_match = EXAM_TRAP_LINE_RE.match(line)
        if trap_match:
            flush_paragraph()
            trap_lines = [line.strip()]
            i += 1
            while i < n and lines[i].strip() and not _starts_structural_block(lines[i]) and not _is_bare_fence_label_before_fence(lines, i):
                trap_lines.append(lines[i].strip())
                i += 1
            blocks.append(_parse_callout(trap_lines, force_exam_trap=True))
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

        # Native circled-number list item (①–⑧).
        circled_match = CIRCLED_LIST_RE.match(line)
        if circled_match:
            flush_paragraph()
            indent = _indent_level(circled_match.group(1))
            number = CIRCLED_DIGIT_MAP[circled_match.group(2)]
            item_lines = [circled_match.group(3).strip()]
            i += 1
            while i < n and lines[i].strip() and not _starts_structural_block(lines[i]) and not _is_bare_fence_label_before_fence(lines, i):
                if lines[i].startswith("  ") or lines[i].startswith("\t"):
                    item_lines.append(lines[i].strip())
                    i += 1
                else:
                    break
            blocks.append(NumberedItemBlock(number=number, spans=parse_inline(" ".join(item_lines)), indent=indent, circled=True))
            continue

        # Unordered bullet list.
        bullet_match = BULLET_RE.match(line)
        if bullet_match:
            flush_paragraph()
            indent = _indent_level(bullet_match.group(1))
            sym = bullet_match.group(2)
            if indent >= 2:
                marker = "circle"
            elif sym == "*" or indent == 1:
                marker = "dash"
            else:
                marker = "dot"
            item_lines = [bullet_match.group(3).strip()]
            i += 1
            while i < n and lines[i].strip() and not _starts_structural_block(lines[i]) and not _is_bare_fence_label_before_fence(lines, i):
                if lines[i].startswith("  ") or lines[i].startswith("\t"):
                    item_lines.append(lines[i].strip())
                    i += 1
                else:
                    break
            blocks.append(BulletItemBlock(spans=parse_inline(" ".join(item_lines)), indent=indent, marker=marker))
            continue

        # Ordered numbered list (1., 2., ..., N.) — keep explicit digits (never mutate into circled glyphs).
        num_match = NUMBERED_RE.match(line)
        if num_match:
            flush_paragraph()
            indent = _indent_level(num_match.group(1))
            number = int(num_match.group(2))
            item_lines = [num_match.group(3).strip()]
            i += 1
            while i < n and lines[i].strip() and not _starts_structural_block(lines[i]) and not _is_bare_fence_label_before_fence(lines, i):
                if lines[i].startswith("  ") or lines[i].startswith("\t"):
                    item_lines.append(lines[i].strip())
                    i += 1
                else:
                    break
            blocks.append(
                NumberedItemBlock(
                    number=number,
                    spans=parse_inline(" ".join(item_lines)),
                    indent=indent,
                    circled=False,
                )
            )
            continue

        paragraph_buf.append(line)
        i += 1

    flush_paragraph()
    return blocks
