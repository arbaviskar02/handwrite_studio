"""Native offline Pillow diagram & mind-map renderer with jittered double-stroke ink."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from PIL import Image, ImageDraw, ImageFont

from .effects import HIGHLIGHTER_PRESETS, InkPreset, RGBA, RGB
from .physics import HandwritingPhysics

DIAGRAM_LANGUAGES = frozenset({"diagram", "flow", "flowchart", "ascii"})
MINDMAP_LANGUAGES = frozenset({"mindmap", "mind-map"})
PLAIN_FENCE_LANGUAGES = frozenset({"", "text", "txt", "plain"})

MAX_DIAGRAM_DIM_PX = 3600
MAX_DIAGRAM_PIXELS = 8_000_000
MAX_DIAGRAM_ITEMS = 80


def _check_diagram_buffer(width: int, height: int) -> None:
    """Reject non-positive or oversized Pillow diagram buffers before allocation."""
    if width <= 0 or height <= 0:
        raise ValueError(f"Diagram renderer received invalid buffer dimensions: {width}x{height}")
    if width > MAX_DIAGRAM_DIM_PX or height > MAX_DIAGRAM_DIM_PX or (width * height) > MAX_DIAGRAM_PIXELS:
        raise ValueError(
            f"Diagram buffer {width}x{height} ({width * height:,} px) exceeds safety limit "
            f"({MAX_DIAGRAM_DIM_PX}px / {MAX_DIAGRAM_PIXELS:,} px)."
        )

_PASTEL_CYCLE: Tuple[RGB, ...] = (
    (255, 243, 176),  # soft cream-yellow
    (194, 240, 208),  # mint green
    (196, 228, 255),  # sky blue
    (255, 210, 228),  # soft pink
    (255, 224, 188),  # warm peach
)

_NEUTRAL_BOX_FILL: RGBA = (242, 244, 248, 132)

# Regexes for flow & ASCII parsing.
_BRACKET_EDGE_RE = re.compile(
    r"\[([^\[\]]+)\]"
    r"(?:[ \t]*((?:<--+|<-->|<->|<--+>|--+>|->|==+>|<==+>|\|\s*v))\s*(?:\|([^|]+)\|)?[ \t]*\[([^\[\]]+)\])"
)
_BRACKET_ONLY_RE = re.compile(r"^[ \t]*\[([^\[\]]+)\][ \t]*$")
_VERT_ARROW_RE = re.compile(r"^[ \t]*(\||│|v|V|↓|\^|↑|\|\s*v)[ \t]*$")
_HORIZ_BORDER_SPAN_RE = re.compile(r"\+[-=]{2,}\+")
_EDGE_ARROW_TOKEN_RE = re.compile(r"<--+>|<-->|<->|<-+|--+>|->|==+>")
_TREE_PREFIX_RE = re.compile(r"^(?:[│|]?\s*(?:├──|└──|\+--|\|--|[-*+])\s+)")


@dataclass(frozen=True)
class FlowNode:
    """Logical node in a flow diagram."""

    node_id: str
    label: str


@dataclass(frozen=True)
class FlowEdge:
    """Directed or bidirectional edge between two flow nodes."""

    src: str
    dst: str
    label: str = ""
    bidirectional: bool = False


@dataclass(frozen=True)
class FlowGraph:
    """Parsed flow graph (bracket-arrow syntax or linear vertical flow)."""

    nodes: List[FlowNode]
    edges: List[FlowEdge]
    prefer_vertical: bool = False


@dataclass
class MindMapNode:
    """Hierarchical node in a mind-map tree."""

    label: str
    children: List["MindMapNode"] = field(default_factory=list)


@dataclass
class AsciiBox:
    """Detected rectangular ``+---+`` ASCII container box."""

    x0: int
    y0: int
    x1: int
    y1: int
    children: List["AsciiBox"] = field(default_factory=list)
    content_lines: List[Tuple[int, str]] = field(default_factory=list)


@dataclass(frozen=True)
class DiagramRenderResult:
    """Tight transparent RGBA layers plus extracted searchable text lines."""

    kind: str  # "diagram" | "mindmap"
    tint_layer: Image.Image
    ink_layer: Image.Image
    width: int
    height: int
    text_lines: List[str]


def _text_size(text: str, font: ImageFont.FreeTypeFont) -> Tuple[float, float]:
    if not text:
        return 0.0, float(font.size)
    bbox = font.getbbox(text)
    return float(max(0, bbox[2] - bbox[0])), float(max(font.size, bbox[3] - bbox[1]))


def _wrap_label(text: str, font: ImageFont.FreeTypeFont, max_width: float) -> List[str]:
    clean = " ".join(text.strip().split())
    if not clean:
        return [""]
    w, _ = _text_size(clean, font)
    if w <= max_width:
        return [clean]
    words = clean.split(" ")
    lines: List[str] = []
    cur = words[0]
    for word in words[1:]:
        trial = f"{cur} {word}"
        if _text_size(trial, font)[0] <= max_width:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def _pastel_fill(index: int, highlighter_name: str, alpha: int = 128) -> RGBA:
    if (highlighter_name or "").lower() == "none":
        return _NEUTRAL_BOX_FILL
    rgb = _PASTEL_CYCLE[index % len(_PASTEL_CYCLE)]
    # Gently bias primary node toward active highlighter if it exists.
    if index == 0:
        hl = HIGHLIGHTER_PRESETS.get(highlighter_name)
        if hl is not None:
            rgb = (
                int(rgb[0] * 0.45 + hl[0] * 0.55),
                int(rgb[1] * 0.45 + hl[1] * 0.55),
                int(rgb[2] * 0.45 + hl[2] * 0.55),
            )
    return (rgb[0], rgb[1], rgb[2], alpha)


# ---------------------------------------------------------------------------
# Jittered double-stroke ink drawing primitives
# ---------------------------------------------------------------------------


def _double_hand_line(
    physics: HandwritingPhysics,
    draw: ImageDraw.ImageDraw,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    ink: InkPreset,
    width: int = 3,
    amplitude: float = 0.9,
    alpha_scale: float = 0.94,
) -> None:
    dx, dy = x1 - x0, y1 - y0
    length = math.hypot(dx, dy)
    if length < 0.8:
        return
    nx, ny = -dy / length, dx / length
    primary: RGBA = (*ink.rgb, int(max(90, min(255, round(ink.base_alpha * alpha_scale)))))
    secondary: RGBA = (*ink.rgb, int(max(45, min(140, round(ink.base_alpha * alpha_scale * 0.36)))))
    physics.draw_hand_line(draw, x0, y0, x1, y1, color=primary, width=width, amplitude=amplitude)
    shift = physics.rng.uniform(0.8, 1.7) * (1 if physics.rng.random() > 0.5 else -1)
    physics.draw_hand_line(
        draw,
        x0 + nx * shift,
        y0 + ny * shift,
        x1 + nx * shift * 0.7,
        y1 + ny * shift * 0.7,
        color=secondary,
        width=max(1, width - 1),
        amplitude=amplitude * 1.15,
    )


def _double_hand_box(
    physics: HandwritingPhysics,
    tint_draw: ImageDraw.ImageDraw,
    ink_draw: ImageDraw.ImageDraw,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    ink: InkPreset,
    fill: Optional[RGBA] = None,
    width: int = 3,
    radius: float = 12.0,
) -> None:
    if fill is not None:
        # Soft light paper backing keeps ink legible even over dark ruling lines.
        tint_draw.rounded_rectangle([x0, y0, x1, y1], radius=radius, fill=(252, 250, 245, 195))
        tint_draw.rounded_rectangle([x0, y0, x1, y1], radius=radius, fill=fill)
    primary: RGBA = (*ink.rgb, int(max(110, min(255, round(ink.base_alpha * 0.94)))))
    secondary: RGBA = (*ink.rgb, int(max(48, min(140, round(ink.base_alpha * 0.34)))))
    physics.draw_hand_box(ink_draw, x0, y0, x1, y1, color=primary, width=width, amplitude=1.0)
    off = physics.rng.uniform(1.0, 2.0)
    physics.draw_hand_box(
        ink_draw,
        x0 + off,
        y0 + off * 0.6,
        x1 - off * 0.5,
        y1 + off * 0.5,
        color=secondary,
        width=max(1, width - 1),
        amplitude=1.25,
    )


def _double_hand_circle(
    physics: HandwritingPhysics,
    tint_draw: ImageDraw.ImageDraw,
    ink_draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    rx: float,
    ry: float,
    ink: InkPreset,
    fill: Optional[RGBA] = None,
    width: int = 4,
) -> None:
    if fill is not None:
        tint_draw.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=(252, 250, 245, 210))
        tint_draw.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=fill)
    primary: RGBA = (*ink.rgb, int(max(120, min(255, round(ink.base_alpha * 0.95)))))
    secondary: RGBA = (*ink.rgb, int(max(50, min(145, round(ink.base_alpha * 0.35)))))
    physics.draw_hand_circle(ink_draw, cx, cy, rx, ry, color=primary, width=width)
    physics.draw_hand_circle(
        ink_draw,
        cx + physics.rng.uniform(-1.5, 1.5),
        cy + physics.rng.uniform(-1.2, 1.2),
        rx + physics.rng.uniform(-2.0, 2.5),
        ry + physics.rng.uniform(-1.6, 2.0),
        color=secondary,
        width=max(1, width - 1),
    )


def _bezier_points(
    p0: Tuple[float, float],
    p1: Tuple[float, float],
    p2: Tuple[float, float],
    p3: Tuple[float, float],
    steps: int = 24,
) -> List[Tuple[float, float]]:
    pts: List[Tuple[float, float]] = []
    for i in range(steps + 1):
        t = i / steps
        mt = 1.0 - t
        x = mt**3 * p0[0] + 3 * mt**2 * t * p1[0] + 3 * mt * t**2 * p2[0] + t**3 * p3[0]
        y = mt**3 * p0[1] + 3 * mt**2 * t * p1[1] + 3 * mt * t**2 * p2[1] + t**3 * p3[1]
        pts.append((x, y))
    return pts


def _double_bezier(
    physics: HandwritingPhysics,
    draw: ImageDraw.ImageDraw,
    p0: Tuple[float, float],
    p1: Tuple[float, float],
    p2: Tuple[float, float],
    p3: Tuple[float, float],
    ink: InkPreset,
    width: int = 3,
    amplitude: float = 0.8,
) -> None:
    base_pts = _bezier_points(p0, p1, p2, p3, steps=26)
    jittered: List[Tuple[float, float]] = []
    echo: List[Tuple[float, float]] = []
    for idx, (x, y) in enumerate(base_pts):
        env = math.sin((idx / max(1, len(base_pts) - 1)) * math.pi)
        wob = physics.rng.uniform(-amplitude, amplitude) * (0.25 + 0.75 * env)
        jittered.append((x + wob * 0.45, y + wob))
        echo.append((x + physics.rng.uniform(-1.5, 1.8), y + physics.rng.uniform(-1.2, 1.9)))
    primary: RGBA = (*ink.rgb, int(max(105, min(255, round(ink.base_alpha * 0.90)))))
    secondary: RGBA = (*ink.rgb, int(max(42, min(125, round(ink.base_alpha * 0.34)))))
    draw.line(jittered, fill=primary, width=width, joint="curve")
    draw.line(echo, fill=secondary, width=max(1, width - 1), joint="curve")


def _draw_arrowhead(
    physics: HandwritingPhysics,
    draw: ImageDraw.ImageDraw,
    tip_x: float,
    tip_y: float,
    from_x: float,
    from_y: float,
    ink: InkPreset,
    size: float = 15.0,
    width: int = 3,
) -> None:
    dx, dy = tip_x - from_x, tip_y - from_y
    length = math.hypot(dx, dy)
    if length < 1e-3:
        return
    ux, uy = dx / length, dy / length
    nx, ny = -uy, ux
    wing_back = size
    wing_spread = size * 0.52
    lx = tip_x - ux * wing_back + nx * wing_spread
    ly = tip_y - uy * wing_back + ny * wing_spread
    rx = tip_x - ux * wing_back - nx * wing_spread
    ry = tip_y - uy * wing_back - ny * wing_spread
    primary: RGBA = (*ink.rgb, int(max(115, min(255, round(ink.base_alpha * 0.95)))))
    draw.polygon([(tip_x, tip_y), (lx, ly), (tip_x - ux * wing_back * 0.65, tip_y - uy * wing_back * 0.65), (rx, ry)], fill=primary)
    physics.draw_hand_line(draw, lx, ly, tip_x, tip_y, primary, width=max(1, width - 1), amplitude=0.35, segments=2)
    physics.draw_hand_line(draw, rx, ry, tip_x, tip_y, primary, width=max(1, width - 1), amplitude=0.35, segments=2)


def _draw_centered_lines(
    draw: ImageDraw.ImageDraw,
    lines: Sequence[str],
    cx: float,
    cy: float,
    font: ImageFont.FreeTypeFont,
    ink: InkPreset,
    line_gap: float = 1.24,
) -> None:
    if not lines:
        return
    step = font.size * line_gap
    total_h = step * len(lines)
    y = cy - total_h / 2.0 + (step - font.size) * 0.15
    col: RGBA = (*ink.rgb, int(max(150, min(255, ink.base_alpha))))
    for line in lines:
        w, _ = _text_size(line, font)
        draw.text((cx - w / 2.0, y), line, font=font, fill=col)
        y += step


# ---------------------------------------------------------------------------
# Parsers & auto-detection
# ---------------------------------------------------------------------------


def parse_mindmap(code: str, allow_multi_root: bool = False) -> Optional[MindMapNode]:
    """Parse an indentation-based mind-map tree into a ``MindMapNode`` root."""
    raw_entries: List[Tuple[int, str]] = []
    for raw_line in code.splitlines():
        if not raw_line.strip():
            continue
        expanded = raw_line.expandtabs(4)
        stripped_leading = expanded.lstrip(" ")
        indent = len(expanded) - len(stripped_leading)
        cleaned = stripped_leading.strip()
        # Strip tree-drawing glyphs / bullet prefixes cleanly.
        cleaned = _TREE_PREFIX_RE.sub("", cleaned).strip()
        cleaned = re.sub(r"^[│|]\s*", "", cleaned).strip()
        cleaned = re.sub(r"^\[([^\[\]]+)\]$", r"\1", cleaned).strip()
        cleaned = re.sub(r"^\(([^()]+)\)$", r"\1", cleaned).strip()
        if cleaned:
            raw_entries.append((indent, cleaned))

    if not raw_entries:
        return None

    min_indent = min(ind for ind, _ in raw_entries)
    roots_at_min = [lbl for ind, lbl in raw_entries if ind == min_indent]
    if len(roots_at_min) > 1:
        if not allow_multi_root:
            return None
        # Wrap multiple top-level branches under a clean synthetic root.
        root = MindMapNode(label="Overview")
        stack: List[Tuple[int, MindMapNode]] = [(min_indent - 2, root)]
    else:
        first_indent, first_label = raw_entries[0]
        if first_indent != min_indent and not allow_multi_root:
            return None
        root = MindMapNode(label=first_label)
        stack = [(first_indent, root)]
        raw_entries = raw_entries[1:]

    for ind, label in raw_entries:
        node = MindMapNode(label=label)
        while len(stack) > 1 and ind <= stack[-1][0]:
            stack.pop()
        stack[-1][1].children.append(node)
        stack.append((ind, node))

    if not allow_multi_root and not root.children:
        return None
    return root


def parse_bracket_flow(code: str) -> Optional[FlowGraph]:
    """Parse ``[Node A] --> [Node B]`` (horizontal or vertical ``|``/``v``) diagrams."""
    lines = [ln.rstrip() for ln in code.splitlines() if ln.strip()]
    if not lines:
        return None

    nodes_by_label: Dict[str, FlowNode] = {}
    edges: List[FlowEdge] = []
    seen_edges = set()

    def get_node(raw_label: str) -> FlowNode:
        label = " ".join(raw_label.strip().split())
        key = label.lower()
        if key not in nodes_by_label:
            nodes_by_label[key] = FlowNode(node_id=f"n{len(nodes_by_label)}", label=label)
        return nodes_by_label[key]

    def add_edge(src_label: str, dst_label: str, label: str = "", bidirectional: bool = False) -> None:
        s = get_node(src_label)
        d = get_node(dst_label)
        ek = (s.node_id, d.node_id, label.strip(), bidirectional)
        if ek not in seen_edges:
            seen_edges.add(ek)
            edges.append(FlowEdge(src=s.node_id, dst=d.node_id, label=label.strip(), bidirectional=bidirectional))

    saw_vertical = False
    saw_horizontal = False
    prev_single_node: Optional[str] = None
    pending_vert_arrow = False

    for line in lines:
        # Handle chained bracket arrows on one line: [A] --> [B] <--> [C]
        line_pos = 0
        matched_chain = False
        while True:
            m = _BRACKET_EDGE_RE.search(line, line_pos)
            if not m:
                break
            matched_chain = True
            saw_horizontal = True
            src_lbl, arrow, edge_lbl, dst_lbl = m.group(1), m.group(2), m.group(3) or "", m.group(4)
            bidir = "<" in arrow and ">" in arrow
            if arrow.startswith("<") and not bidir:
                add_edge(dst_lbl, src_lbl, label=edge_lbl, bidirectional=False)
            else:
                add_edge(src_lbl, dst_lbl, label=edge_lbl, bidirectional=bidir)
            # Rewind before [dst_lbl] so chained [A] --> [B] --> [C] catches [B] --> [C].
            dst_start = m.start(4) - 1
            if dst_start <= line_pos:
                break
            line_pos = dst_start

        if matched_chain:
            prev_single_node = None
            pending_vert_arrow = False
            continue

        if _VERT_ARROW_RE.match(line):
            if prev_single_node is not None:
                pending_vert_arrow = True
                saw_vertical = True
            continue

        m_single = _BRACKET_ONLY_RE.match(line)
        if m_single:
            lbl = m_single.group(1)
            get_node(lbl)
            if prev_single_node is not None and pending_vert_arrow:
                add_edge(prev_single_node, lbl)
            prev_single_node = lbl
            pending_vert_arrow = False
            continue

        # Also accept bare "A --> B" lines only if arrow tokens exist and line isn't code-like.
        if _EDGE_ARROW_TOKEN_RE.search(line) and not any(tok in line for tok in (";", "{", "}", "=>", "::")):
            m_arrow = _EDGE_ARROW_TOKEN_RE.search(line)
            if m_arrow:
                left = line[: m_arrow.start()].strip(" []")
                right = line[m_arrow.end() :].strip(" []")
                arrow = m_arrow.group(0)
                if left and right and len(left) <= 44 and len(right) <= 44:
                    saw_horizontal = True
                    bidir = "<" in arrow and ">" in arrow
                    if arrow.startswith("<") and not bidir:
                        add_edge(right, left, bidirectional=False)
                    else:
                        add_edge(left, right, bidirectional=bidir)
                    prev_single_node = None
                    pending_vert_arrow = False
                    continue

        return None

    if not nodes_by_label:
        return None
    if len(nodes_by_label) == 1 and not edges:
        return FlowGraph(nodes=list(nodes_by_label.values()), edges=[], prefer_vertical=False)
    if not edges:
        return None
    return FlowGraph(nodes=list(nodes_by_label.values()), edges=edges, prefer_vertical=saw_vertical and not saw_horizontal)


def parse_ascii_boxes(code: str) -> Optional[List[AsciiBox]]:
    """Detect closed ``+---+`` ASCII boxes (including nested container boxes)."""
    lines = [ln.rstrip() for ln in code.splitlines()]
    if not lines:
        return None
    max_w = max((len(ln) for ln in lines), default=0)
    if max_w < 4:
        return None
    grid = [ln.ljust(max_w) for ln in lines]
    rows = len(grid)

    def has_horiz(y: int, x0: int, x1: int) -> bool:
        return all(grid[y][x] in "-=+" for x in range(x0 + 1, x1))

    def has_vert(x: int, y0: int, y1: int) -> bool:
        return all(grid[y][x] in "|+" for y in range(y0 + 1, y1))

    boxes: List[AsciiBox] = []
    seen = set()
    for y0 in range(rows):
        for m in _HORIZ_BORDER_SPAN_RE.finditer(grid[y0]):
            x0, x1 = m.start(), m.end() - 1
            # Walk down looking for the matching closing row with '+---+'.
            for y1 in range(y0 + 2, rows):
                if grid[y1][x0] == "+" and grid[y1][x1] == "+" and has_horiz(y1, x0, x1):
                    if has_vert(x0, y0, y1) and has_vert(x1, y0, y1):
                        key = (x0, y0, x1, y1)
                        if key not in seen:
                            seen.add(key)
                            boxes.append(AsciiBox(x0=x0, y0=y0, x1=x1, y1=y1))
                        break
                if grid[y1][x0] not in "|+" or grid[y1][x1] not in "|+":
                    break

    if not boxes:
        return None

    # Build nesting tree (outer -> inner).
    boxes.sort(key=lambda b: (b.x1 - b.x0) * (b.y1 - b.y0), reverse=True)
    roots: List[AsciiBox] = []
    for box in boxes:
        parent: Optional[AsciiBox] = None
        for cand in boxes:
            if cand is box:
                continue
            if cand.x0 < box.x0 and cand.y0 < box.y0 and cand.x1 > box.x1 and cand.y1 > box.y1:
                if parent is None or (cand.x1 - cand.x0) * (cand.y1 - cand.y0) < (parent.x1 - parent.x0) * (parent.y1 - parent.y0):
                    parent = cand
        if parent is not None:
            parent.children.append(box)
        else:
            roots.append(box)

    # Assign text lines belonging directly to each box (excluding lines strictly inside child boxes).
    def inside_child(b: AsciiBox, y: int, x: int) -> bool:
        return any(ch.y0 <= y <= ch.y1 and ch.x0 <= x <= ch.x1 for ch in b.children)

    for b in boxes:
        for y in range(b.y0 + 1, b.y1):
            seg_chars: List[str] = []
            for x in range(b.x0 + 1, b.x1):
                if inside_child(b, y, x):
                    seg_chars.append(" ")
                else:
                    seg_chars.append(grid[y][x])
            text = "".join(seg_chars).strip()
            if text:
                b.content_lines.append((y, text))

    # Sort roots & children in reading order.
    def sort_tree(nodes: List[AsciiBox]) -> None:
        nodes.sort(key=lambda b: (b.y0, b.x0))
        for n in nodes:
            sort_tree(n.children)

    sort_tree(roots)
    return roots


def detect_diagram_kind(code: str, language: str = "") -> Optional[str]:
    """Return ``'mindmap'``, ``'diagram'``, or ``None`` if block should stay monospace code."""
    lang = (language or "").strip().lower()
    if lang in MINDMAP_LANGUAGES:
        return "mindmap" if parse_mindmap(code, allow_multi_root=True) is not None else None
    if lang in DIAGRAM_LANGUAGES:
        if parse_bracket_flow(code) is not None:
            return "diagram"
        if parse_ascii_boxes(code) is not None:
            return "diagram"
        return None
    if lang not in PLAIN_FENCE_LANGUAGES:
        return None
    # Auto-detect only high-confidence box/arrow diagrams in untagged/text fences.
    if parse_ascii_boxes(code) is not None:
        return "diagram"
    if parse_bracket_flow(code) is not None:
        return "diagram"
    return None


# ---------------------------------------------------------------------------
# Renderers
# ---------------------------------------------------------------------------


def _render_mindmap(
    root: MindMapNode,
    max_width: int,
    label_font: ImageFont.FreeTypeFont,
    root_font: ImageFont.FreeTypeFont,
    small_font: ImageFont.FreeTypeFont,
    ink: InkPreset,
    highlighter_name: str,
    physics: HandwritingPhysics,
) -> DiagramRenderResult:
    text_lines: List[str] = []

    def collect_text(n: MindMapNode) -> None:
        text_lines.append(n.label)
        for ch in n.children:
            collect_text(ch)

    collect_text(root)

    # Split primary branches evenly left vs right when there are >= 3 branches.
    children = root.children
    if len(children) >= 3:
        right_count = (len(children) + 1) // 2
        right_branches = children[:right_count]
        left_branches = children[right_count:]
    else:
        right_branches = children
        left_branches = []

    leaf_step_y = max(small_font.size * 1.95, 58.0)
    branch_pad_y = 28.0
    col_gap = 92.0 if left_branches else 118.0
    twig_gap = 68.0
    side_margin = 34.0
    branch_max_w = 270.0
    leaf_max_w = 250.0

    def subtree_height(node: MindMapNode, depth: int = 1) -> float:
        if not node.children:
            wrapped_n = len(_wrap_label(node.label, small_font, leaf_max_w))
            return max(leaf_step_y, wrapped_n * small_font.size * 1.24 + 24.0)
        child_sum = sum(subtree_height(ch, depth + 1) for ch in node.children) + (len(node.children) - 1) * 20.0 + 16.0
        if depth == 1:
            own_n = len(_wrap_label(node.label, label_font, branch_max_w))
            own_h = own_n * label_font.size * 1.24 + 34.0
            return max(child_sum, own_h)
        own_n = len(_wrap_label(node.label, small_font, leaf_max_w))
        return max(leaf_step_y, own_n * small_font.size * 1.24 + 24.0) + len(node.children) * small_font.size * 1.18 + 18.0

    def side_width_needs(branches: List[MindMapNode]) -> Tuple[float, float]:
        if not branches:
            return 0.0, 0.0
        max_bw = 0.0
        max_lw = 0.0
        for b in branches:
            blines = _wrap_label(b.label, label_font, branch_max_w)
            max_bw = max(max_bw, max((_text_size(ln, label_font)[0] for ln in blines), default=80.0) + 46.0)
            for ch in b.children:
                clines = _wrap_label(ch.label, small_font, leaf_max_w)
                max_lw = max(max_lw, max((_text_size(ln, small_font)[0] for ln in clines), default=60.0) + 32.0)
        return max_bw, max_lw

    right_h = sum(subtree_height(b) for b in right_branches) + max(0, len(right_branches) - 1) * branch_pad_y
    left_h = sum(subtree_height(b) for b in left_branches) + max(0, len(left_branches) - 1) * branch_pad_y

    root_lines = _wrap_label(root.label, root_font, 360.0)
    root_tw = max((_text_size(ln, root_font)[0] for ln in root_lines), default=80.0)
    root_rx = max(132.0, root_tw * 0.5 + 56.0)
    root_ry = max(72.0, len(root_lines) * root_font.size * 0.78 + 38.0)

    right_bw, right_lw = side_width_needs(right_branches)
    left_bw, left_lw = side_width_needs(left_branches)
    right_span = root_rx + col_gap + right_bw + (twig_gap + right_lw if right_lw > 0 else 0.0) + side_margin
    left_span = (root_rx + col_gap + left_bw + (twig_gap + left_lw if left_lw > 0 else 0.0) + side_margin) if left_branches else (root_rx + side_margin + 24.0)

    natural_w = max(920.0, left_span + right_span)
    canvas_w = int(math.ceil(natural_w))
    canvas_h = int(max(root_ry * 2.5 + 90.0, max(right_h, left_h) + 120.0))
    _check_diagram_buffer(canvas_w, canvas_h)
    tint = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    ink_img = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    td = ImageDraw.Draw(tint, "RGBA")
    idraw = ImageDraw.Draw(ink_img, "RGBA")

    cx = left_span + max(0.0, (canvas_w - (left_span + right_span)) / 2.0)
    cy = canvas_h / 2.0

    def draw_side(branches: List[MindMapNode], side: int, start_h: float) -> None:
        if not branches:
            return
        y_cur = cy - start_h / 2.0
        for b_idx, branch in enumerate(branches):
            bh = subtree_height(branch)
            by = y_cur + bh / 2.0
            b_lines = _wrap_label(branch.label, label_font, branch_max_w)
            bw = max((_text_size(ln, label_font)[0] for ln in b_lines), default=80.0) + 46.0
            b_h = len(b_lines) * label_font.size * 1.24 + 26.0
            if side > 0:
                bx0 = cx + root_rx + col_gap
                bx1 = bx0 + bw
            else:
                bx1 = cx - root_rx - col_gap
                bx0 = bx1 - bw
            by0 = by - b_h / 2.0
            by1 = by + b_h / 2.0

            # Organic curved Bézier branch from root ellipse edge to branch box edge.
            sx = cx + side * (root_rx - 4.0)
            sy = cy + (by - cy) * 0.14
            ex = bx0 if side > 0 else bx1
            ey = by
            ctrl_dx = (ex - sx) * 0.48
            _double_bezier(
                physics,
                idraw,
                (sx, sy),
                (sx + ctrl_dx, sy),
                (ex - ctrl_dx, ey),
                (ex, ey),
                ink=ink,
                width=4,
                amplitude=0.95,
            )
            _draw_arrowhead(physics, idraw, ex, ey, ex - side * 26.0, ey, ink=ink, size=12.0, width=2)

            fill_idx = b_idx + (0 if side > 0 else len(right_branches))
            _double_hand_box(
                physics,
                td,
                idraw,
                bx0,
                by0,
                bx1,
                by1,
                ink=ink,
                fill=_pastel_fill(fill_idx + 1, highlighter_name, alpha=125),
                width=3,
                radius=14.0,
            )
            _draw_centered_lines(idraw, b_lines, (bx0 + bx1) / 2.0, (by0 + by1) / 2.0, label_font, ink)

            # Secondary / leaf nodes fanning outwards with curved twigs.
            if branch.children:
                leaf_heights = [subtree_height(ch, 2) for ch in branch.children]
                tot_lh = sum(leaf_heights) + max(0, len(branch.children) - 1) * 20.0
                ly_cur = by - tot_lh / 2.0
                for ch, l_h in zip(branch.children, leaf_heights):
                    ly = ly_cur + l_h / 2.0
                    c_lines = _wrap_label(ch.label, small_font, leaf_max_w)
                    cw = max((_text_size(ln, small_font)[0] for ln in c_lines), default=60.0) + 32.0
                    c_box_h = len(c_lines) * small_font.size * 1.24 + 16.0
                    if side > 0:
                        cx0 = bx1 + twig_gap
                        cx1 = cx0 + cw
                        psx, pex = bx1, cx0
                    else:
                        cx1 = bx0 - twig_gap
                        cx0 = cx1 - cw
                        psx, pex = bx0, cx1
                    mid_dx = (pex - psx) * 0.5
                    _double_bezier(
                        physics,
                        idraw,
                        (psx, by),
                        (psx + mid_dx, by),
                        (pex - mid_dx, ly),
                        (pex, ly),
                        ink=ink,
                        width=2,
                        amplitude=0.7,
                    )
                    # Draw soft pill tint + underline for crisp leaf readability.
                    td.rounded_rectangle([cx0, ly - c_box_h / 2.0, cx1, ly + c_box_h / 2.0], radius=9, fill=(252, 250, 245, 195))
                    td.rounded_rectangle([cx0, ly - c_box_h / 2.0, cx1, ly + c_box_h / 2.0], radius=9, fill=_pastel_fill(fill_idx + 1, highlighter_name, alpha=72))
                    physics.draw_hand_line(
                        idraw,
                        cx0 + 6.0,
                        ly + c_box_h / 2.0 - 2.0,
                        cx1 - 6.0,
                        ly + c_box_h / 2.0 - 2.0,
                        color=(*ink.rgb, int(ink.base_alpha * 0.65)),
                        width=2,
                        amplitude=0.65,
                    )
                    _draw_centered_lines(idraw, c_lines, (cx0 + cx1) / 2.0, ly, small_font, ink)
                    if ch.children:
                        sub_y = ly + c_box_h / 2.0 + 18.0
                        for gc in ch.children:
                            gw, _ = _text_size(f"· {gc.label}", small_font)
                            gx = cx0 + 10.0 if side > 0 else max(18.0, cx1 - gw - 10.0)
                            idraw.text((gx, sub_y), f"· {gc.label}", font=small_font, fill=(*ink.rgb, int(ink.base_alpha * 0.85)))
                            sub_y += small_font.size * 1.18
                    ly_cur += l_h + 20.0
            y_cur += bh + branch_pad_y

    draw_side(right_branches, side=1, start_h=right_h)
    draw_side(left_branches, side=-1, start_h=left_h)

    # Draw central circled root last so it sits cleanly over branch origins.
    _double_hand_circle(
        physics,
        td,
        idraw,
        cx,
        cy,
        root_rx,
        root_ry,
        ink=ink,
        fill=_pastel_fill(0, highlighter_name, alpha=145),
        width=4,
    )
    _draw_centered_lines(idraw, root_lines, cx, cy, root_font, ink)

    if canvas_w > max_width > 0:
        ratio = max_width / float(canvas_w)
        new_w = int(round(canvas_w * ratio))
        new_h = max(1, int(round(canvas_h * ratio)))
        prev_tint, prev_ink = tint, ink_img
        tint = prev_tint.resize((new_w, new_h), Image.Resampling.LANCZOS)
        ink_img = prev_ink.resize((new_w, new_h), Image.Resampling.LANCZOS)
        prev_tint.close()
        prev_ink.close()
        canvas_w, canvas_h = new_w, new_h

    return DiagramRenderResult(
        kind="mindmap",
        tint_layer=tint,
        ink_layer=ink_img,
        width=canvas_w,
        height=canvas_h,
        text_lines=text_lines,
    )


def _assign_layers(graph: FlowGraph) -> List[List[FlowNode]]:
    adj: Dict[str, List[str]] = {n.node_id: [] for n in graph.nodes}
    indeg: Dict[str, int] = {n.node_id: 0 for n in graph.nodes}
    node_map = {n.node_id: n for n in graph.nodes}
    for e in graph.edges:
        adj[e.src].append(e.dst)
        indeg[e.dst] += 1

    depth: Dict[str, int] = {}
    queue = [n.node_id for n in graph.nodes if indeg[n.node_id] == 0]
    if not queue:
        queue = [graph.nodes[0].node_id]
    for nid in queue:
        depth[nid] = 0

    visited_steps = 0
    limit = max(20, len(graph.nodes) * len(graph.nodes) + 10)
    while queue and visited_steps < limit:
        visited_steps += 1
        cur = queue.pop(0)
        for nxt in adj[cur]:
            cand = depth[cur] + 1
            if nxt not in depth or (cand > depth[nxt] and cand < len(graph.nodes)):
                depth[nxt] = cand
                queue.append(nxt)

    for n in graph.nodes:
        depth.setdefault(n.node_id, 0)

    max_d = max(depth.values(), default=0)
    layers: List[List[FlowNode]] = [[] for _ in range(max_d + 1)]
    for n in graph.nodes:
        layers[depth[n.node_id]].append(node_map[n.node_id])
    return layers


def _render_flow_graph(
    graph: FlowGraph,
    max_width: int,
    label_font: ImageFont.FreeTypeFont,
    small_font: ImageFont.FreeTypeFont,
    ink: InkPreset,
    highlighter_name: str,
    physics: HandwritingPhysics,
) -> DiagramRenderResult:
    layers = _assign_layers(graph)
    node_map = {n.node_id: n for n in graph.nodes}
    max_layer_nodes = max((len(ly) for ly in layers), default=1)
    # Decide horizontal vs vertical layout.
    horizontal = (not graph.prefer_vertical) and (len(layers) <= 4) and (max_layer_nodes <= 3)

    node_sizes: Dict[str, Tuple[float, float, List[str]]] = {}
    pad_x = 34.0
    pad_y = 22.0
    max_node_text_w = min(420.0, max(200.0, (max_width / max(1, len(layers) if horizontal else max_layer_nodes)) - 120.0))
    for n in graph.nodes:
        lines = _wrap_label(n.label, label_font, max_node_text_w)
        tw = max((_text_size(ln, label_font)[0] for ln in lines), default=70.0)
        th = len(lines) * label_font.size * 1.25
        node_sizes[n.node_id] = (max(150.0, tw + pad_x * 2), max(68.0, th + pad_y * 2), lines)

    max_edge_lbl_w = max((_text_size(e.label, small_font)[0] for e in graph.edges if e.label), default=0.0)
    gap_primary = max(112.0, max_edge_lbl_w + 58.0)
    gap_secondary = 48.0
    margin = 44.0

    # Check if horizontal fits; otherwise switch smoothly to vertical.
    if horizontal:
        est_w = margin * 2 + sum(max(node_sizes[n.node_id][0] for n in ly) for ly in layers) + gap_primary * max(0, len(layers) - 1)
        if est_w > max_width:
            horizontal = False

    rects: Dict[str, Tuple[float, float, float, float]] = {}
    if horizontal:
        layer_widths = [max(node_sizes[n.node_id][0] for n in ly) for ly in layers]
        layer_heights = [sum(node_sizes[n.node_id][1] for n in ly) + gap_secondary * max(0, len(ly) - 1) for ly in layers]
        canvas_w = max(int(margin * 2 + sum(layer_widths) + gap_primary * max(0, len(layers) - 1)), 420)
        canvas_h = max(int(margin * 2 + max(layer_heights, default=90.0)), 180)
        x_cur = margin
        for ly, lw, lh in zip(layers, layer_widths, layer_heights):
            y_cur = (canvas_h - lh) / 2.0
            for n in ly:
                nw, nh, _ = node_sizes[n.node_id]
                x0 = x_cur + (lw - nw) / 2.0
                rects[n.node_id] = (x0, y_cur, x0 + nw, y_cur + nh)
                y_cur += nh + gap_secondary
            x_cur += lw + gap_primary
    else:
        layer_heights = [max(node_sizes[n.node_id][1] for n in ly) for ly in layers]
        layer_widths = [sum(node_sizes[n.node_id][0] for n in ly) + gap_secondary * max(0, len(ly) - 1) for ly in layers]
        canvas_w = max(int(margin * 2 + max(layer_widths, default=300.0)), 420)
        canvas_h = max(int(margin * 2 + sum(layer_heights) + gap_primary * 0.78 * max(0, len(layers) - 1)), 180)
        y_cur = margin
        v_gap = gap_primary * 0.78
        for ly, lw, lh in zip(layers, layer_widths, layer_heights):
            x_cur = (canvas_w - lw) / 2.0
            for n in ly:
                nw, nh, _ = node_sizes[n.node_id]
                y0 = y_cur + (lh - nh) / 2.0
                rects[n.node_id] = (x_cur, y0, x_cur + nw, y0 + nh)
                x_cur += nw + gap_secondary
            y_cur += lh + v_gap

    _check_diagram_buffer(canvas_w, canvas_h)
    tint = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    ink_img = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    td = ImageDraw.Draw(tint, "RGBA")
    idraw = ImageDraw.Draw(ink_img, "RGBA")

    # Draw connectors behind node boxes for clean joins.
    for e in graph.edges:
        sx0, sy0, sx1, sy1 = rects[e.src]
        dx0, dy0, dx1, dy1 = rects[e.dst]
        scx, scy = (sx0 + sx1) / 2.0, (sy0 + sy1) / 2.0
        dcx, dcy = (dx0 + dx1) / 2.0, (dy0 + dy1) / 2.0
        lbl_right_of_line = False
        if horizontal and dx0 >= sx1 - 8.0:
            p0 = (sx1, scy)
            p3 = (dx0, dcy)
            mid_x = (p0[0] + p3[0]) / 2.0
            if abs(scy - dcy) < 12.0:
                _double_hand_line(physics, idraw, p0[0], p0[1], p3[0], p3[1], ink, width=3)
                _draw_arrowhead(physics, idraw, p3[0], p3[1], p0[0], p0[1], ink)
                if e.bidirectional:
                    _draw_arrowhead(physics, idraw, p0[0], p0[1], p3[0], p3[1], ink)
            else:
                _double_bezier(physics, idraw, p0, (mid_x, scy), (mid_x, dcy), p3, ink, width=3)
                _draw_arrowhead(physics, idraw, p3[0], p3[1], mid_x, dcy, ink)
                if e.bidirectional:
                    _draw_arrowhead(physics, idraw, p0[0], p0[1], mid_x, scy, ink)
            lx, ly = mid_x, (scy + dcy) / 2.0 - small_font.size * 0.92 - 14.0
        elif dy0 >= sy1 - 8.0:
            p0 = (scx, sy1)
            p3 = (dcx, dy0)
            mid_y = (p0[1] + p3[1]) / 2.0
            if abs(scx - dcx) < 12.0:
                _double_hand_line(physics, idraw, p0[0], p0[1], p3[0], p3[1], ink, width=3)
                _draw_arrowhead(physics, idraw, p3[0], p3[1], p0[0], p0[1], ink)
                if e.bidirectional:
                    _draw_arrowhead(physics, idraw, p0[0], p0[1], p3[0], p3[1], ink)
            else:
                _double_bezier(physics, idraw, p0, (scx, mid_y), (dcx, mid_y), p3, ink, width=3)
                _draw_arrowhead(physics, idraw, p3[0], p3[1], dcx, mid_y, ink)
                if e.bidirectional:
                    _draw_arrowhead(physics, idraw, p0[0], p0[1], scx, mid_y, ink)
            lx, ly = (scx + dcx) / 2.0, mid_y
            lbl_right_of_line = True
        else:
            # Back-edge or side-by-side arrow.
            _double_hand_line(physics, idraw, scx, scy, dcx, dcy, ink, width=3)
            _draw_arrowhead(physics, idraw, dcx, dcy, scx, scy, ink)
            if e.bidirectional:
                _draw_arrowhead(physics, idraw, scx, scy, dcx, dcy, ink)
            lx, ly = (scx + dcx) / 2.0, (scy + dcy) / 2.0 - small_font.size * 0.92 - 12.0

        if e.label:
            ew, eh = _text_size(e.label, small_font)
            if lbl_right_of_line:
                lx = lx + ew / 2.0 + 18.0
            ly = max(eh / 2.0 + 4.0, ly)
            td.rounded_rectangle([lx - ew / 2.0 - 8, ly - eh / 2.0 - 4, lx + ew / 2.0 + 8, ly + eh / 2.0 + 5], radius=6, fill=(252, 250, 245, 242))
            idraw.text((lx - ew / 2.0, ly - eh / 2.0 - 2), e.label, font=small_font, fill=(*ink.rgb, int(ink.base_alpha * 0.92)))

    text_lines: List[str] = []
    for idx, n in enumerate(graph.nodes):
        x0, y0, x1, y1 = rects[n.node_id]
        _, _, lines = node_sizes[n.node_id]
        _double_hand_box(physics, td, idraw, x0, y0, x1, y1, ink=ink, fill=_pastel_fill(idx, highlighter_name, alpha=122), width=3, radius=12.0)
        _draw_centered_lines(idraw, lines, (x0 + x1) / 2.0, (y0 + y1) / 2.0, label_font, ink)
        text_lines.append(node_map[n.node_id].label)

    for e in graph.edges:
        if e.label:
            text_lines.append(e.label)

    return DiagramRenderResult(
        kind="diagram",
        tint_layer=tint,
        ink_layer=ink_img,
        width=canvas_w,
        height=canvas_h,
        text_lines=text_lines,
    )


def _render_ascii_boxes(
    roots: List[AsciiBox],
    max_width: int,
    label_font: ImageFont.FreeTypeFont,
    small_font: ImageFont.FreeTypeFont,
    ink: InkPreset,
    highlighter_name: str,
    physics: HandwritingPhysics,
) -> DiagramRenderResult:
    """Render nested ``+---+`` ASCII containers as hand-sketched boxes with inner arrow steps."""
    text_lines: List[str] = []

    measure_memo: Dict[int, Tuple[float, float, List[str], List[Tuple[str, bool]]]] = {}

    def measure_box(box: AsciiBox, depth: int) -> Tuple[float, float, List[str], List[Tuple[str, bool]]]:
        """Return (w, h, header_lines, step_items) where step_items are (label, followed_by_arrow)."""
        cached = measure_memo.get(id(box))
        if cached is not None:
            return cached
        headers: List[str] = []
        steps: List[Tuple[str, bool]] = []
        pending_arrow = False
        for _, raw in box.content_lines:
            if _VERT_ARROW_RE.match(raw):
                if steps:
                    steps[-1] = (steps[-1][0], True)
                elif headers:
                    pending_arrow = True
                continue
            if box.children:
                headers.append(raw)
            else:
                if pending_arrow and headers:
                    steps.append((headers.pop(), True))
                    pending_arrow = False
                steps.append((raw, False))

        inner_pad_x = 46.0
        inner_pad_y = 32.0
        head_h = sum(label_font.size * 1.30 for _ in headers)
        if headers:
            head_h += 18.0
        head_w = max((_text_size(ln, label_font)[0] for ln in headers), default=0.0)

        if box.children:
            child_dims = [measure_box(ch, depth + 1) for ch in box.children]
            # Arrange side-by-side if children overlap vertically in ASCII source.
            same_row = len(box.children) > 1 and (
                max(ch.y0 for ch in box.children) < min(ch.y1 for ch in box.children)
            )
            if same_row:
                cw = sum(d[0] for d in child_dims) + 72.0 * (len(child_dims) - 1)
                ch = max(d[1] for d in child_dims)
            else:
                cw = max(d[0] for d in child_dims)
                ch = sum(d[1] for d in child_dims) + 42.0 * (len(child_dims) - 1)
            total_w = max(280.0, max(head_w, cw) + inner_pad_x * 2)
            total_h = max(120.0, head_h + ch + inner_pad_y * 2)
            res = (total_w, total_h, headers, steps)
            measure_memo[id(box)] = res
            return res

        # Leaf box: either step flow with arrows or clean centered label lines.
        has_arrows = any(flag for _, flag in steps)
        if has_arrows:
            max_sw = max((_text_size(s[0], label_font)[0] for s in steps), default=100.0)
            pill_w = max(220.0, max_sw + 68.0)
            pill_h = label_font.size * 1.85
            arrow_gap = 56.0
            tot_h = head_h + len(steps) * pill_h + sum(arrow_gap for _, has_a in steps if has_a) + sum(18.0 for _, has_a in steps[:-1] if not has_a) + inner_pad_y * 2
            tot_w = max(pill_w + inner_pad_x * 2, head_w + inner_pad_x * 2)
            res = (tot_w, tot_h, headers, steps)
            measure_memo[id(box)] = res
            return res

        line_w = max((_text_size(s[0], label_font)[0] for s in steps), default=90.0)
        tot_w = max(240.0, max(line_w, head_w) + inner_pad_x * 2)
        tot_h = max(108.0, head_h + len(steps) * label_font.size * 1.38 + inner_pad_y * 2)
        res = (tot_w, tot_h, headers, steps)
        measure_memo[id(box)] = res
        return res

    root_dims = [measure_box(r, 0) for r in roots]
    same_row_roots = len(roots) > 1 and max(r.y0 for r in roots) < min(r.y1 for r in roots)
    margin = 34.0
    if same_row_roots:
        canvas_w = int(max(420.0, sum(d[0] for d in root_dims) + 86.0 * (len(root_dims) - 1) + margin * 2))
        canvas_h = int(max(160.0, max(d[1] for d in root_dims) + margin * 2))
    else:
        canvas_w = int(max(420.0, max(d[0] for d in root_dims) + margin * 2))
        canvas_h = int(max(160.0, sum(d[1] for d in root_dims) + 56.0 * (len(root_dims) - 1) + margin * 2))

    _check_diagram_buffer(canvas_w, canvas_h)
    tint = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    ink_img = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    td = ImageDraw.Draw(tint, "RGBA")
    idraw = ImageDraw.Draw(ink_img, "RGBA")

    def paint_box(box: AsciiBox, x0: float, y0: float, bw: float, bh: float, depth: int, color_idx: int) -> None:
        fill = _pastel_fill(color_idx, highlighter_name, alpha=78 if depth == 0 and box.children else 118)
        _double_hand_box(physics, td, idraw, x0, y0, x0 + bw, y0 + bh, ink=ink, fill=fill, width=3, radius=14.0)
        _, _, headers, steps = measure_box(box, depth)
        cy = y0 + 28.0
        for hline in headers:
            hw, _ = _text_size(hline, label_font)
            idraw.text((x0 + (bw - hw) / 2.0, cy), hline, font=label_font, fill=(*ink.rgb, int(ink.base_alpha)))
            text_lines.append(hline)
            cy += label_font.size * 1.30
        if headers:
            # Subtle divider rule underneath container title.
            _double_hand_line(physics, idraw, x0 + 26.0, cy + 4.0, x0 + bw - 26.0, cy + 4.0, ink, width=2, alpha_scale=0.45)
            cy += 22.0

        if box.children:
            child_dims = [measure_box(ch, depth + 1) for ch in box.children]
            same_row = len(box.children) > 1 and max(ch.y0 for ch in box.children) < min(ch.y1 for ch in box.children)
            if same_row:
                row_w = sum(d[0] for d in child_dims) + 72.0 * (len(child_dims) - 1)
                cx = x0 + (bw - row_w) / 2.0
                avail_h = (y0 + bh - 28.0) - cy
                prev_rect: Optional[Tuple[float, float, float, float]] = None
                for idx_c, (ch, (cw, ch_h, _, _)) in enumerate(zip(box.children, child_dims)):
                    cy_c = cy + (avail_h - ch_h) / 2.0
                    paint_box(ch, cx, cy_c, cw, ch_h, depth + 1, color_idx + idx_c + 1)
                    if prev_rect is not None:
                        px1 = prev_rect[2]
                        pmy = (prev_rect[1] + prev_rect[3]) / 2.0
                        _double_hand_line(physics, idraw, px1, pmy, cx, pmy, ink, width=3)
                        _draw_arrowhead(physics, idraw, cx, pmy, px1, pmy, ink, size=13.0)
                    prev_rect = (cx, cy_c, cx + cw, cy_c + ch_h)
                    cx += cw + 72.0
            else:
                for idx_c, (ch, (cw, ch_h, _, _)) in enumerate(zip(box.children, child_dims)):
                    cx = x0 + (bw - cw) / 2.0
                    paint_box(ch, cx, cy, cw, ch_h, depth + 1, color_idx + idx_c + 1)
                    cy += ch_h + 42.0
            return

        has_arrows = any(flag for _, flag in steps)
        if has_arrows:
            max_sw = max((_text_size(s[0], label_font)[0] for s in steps), default=100.0)
            pill_w = max(220.0, max_sw + 68.0)
            pill_h = label_font.size * 1.85
            px0 = x0 + (bw - pill_w) / 2.0
            px1 = px0 + pill_w
            for s_idx, (lbl, has_arrow) in enumerate(steps):
                _double_hand_box(
                    physics,
                    td,
                    idraw,
                    px0,
                    cy,
                    px1,
                    cy + pill_h,
                    ink=ink,
                    fill=_pastel_fill(color_idx + s_idx + 1, highlighter_name, alpha=110),
                    width=2,
                    radius=11.0,
                )
                _draw_centered_lines(idraw, [lbl], (px0 + px1) / 2.0, cy + pill_h / 2.0, label_font, ink)
                text_lines.append(lbl)
                cy += pill_h
                if has_arrow:
                    mid_x = (px0 + px1) / 2.0
                    _double_hand_line(physics, idraw, mid_x, cy + 4.0, mid_x, cy + 52.0, ink, width=3)
                    _draw_arrowhead(physics, idraw, mid_x, cy + 52.0, mid_x, cy + 4.0, ink, size=14.0)
                    cy += 56.0
                elif s_idx < len(steps) - 1:
                    cy += 18.0
        else:
            all_lbls = [s[0] for s in steps]
            rem_h = (y0 + bh - 24.0) - cy
            _draw_centered_lines(idraw, all_lbls, x0 + bw / 2.0, cy + rem_h / 2.0, label_font, ink, line_gap=1.34)
            text_lines.extend(all_lbls)

    if same_row_roots:
        row_w = sum(d[0] for d in root_dims) + 86.0 * (len(root_dims) - 1)
        x_cur = (canvas_w - row_w) / 2.0
        prev_rect: Optional[Tuple[float, float, float, float]] = None
        for r_idx, (root, (rw, rh, _, _)) in enumerate(zip(roots, root_dims)):
            y_cur = (canvas_h - rh) / 2.0
            paint_box(root, x_cur, y_cur, rw, rh, 0, r_idx)
            if prev_rect is not None:
                px1 = prev_rect[2]
                pmy = (prev_rect[1] + prev_rect[3]) / 2.0
                _double_hand_line(physics, idraw, px1, pmy, x_cur, pmy, ink, width=3)
                _draw_arrowhead(physics, idraw, x_cur, pmy, px1, pmy, ink, size=14.0)
            prev_rect = (x_cur, y_cur, x_cur + rw, y_cur + rh)
            x_cur += rw + 86.0
    else:
        y_cur = margin
        for r_idx, (root, (rw, rh, _, _)) in enumerate(zip(roots, root_dims)):
            x_cur = (canvas_w - rw) / 2.0
            paint_box(root, x_cur, y_cur, rw, rh, 0, r_idx)
            y_cur += rh + 56.0

    # Trim gently if slightly oversized width compared to target max_width.
    if canvas_w > max_width > 0:
        ratio = max_width / float(canvas_w)
        new_w = int(round(canvas_w * ratio))
        new_h = max(1, int(round(canvas_h * ratio)))
        prev_tint, prev_ink = tint, ink_img
        tint = prev_tint.resize((new_w, new_h), Image.Resampling.LANCZOS)
        ink_img = prev_ink.resize((new_w, new_h), Image.Resampling.LANCZOS)
        prev_tint.close()
        prev_ink.close()
        canvas_w, canvas_h = new_w, new_h

    return DiagramRenderResult(
        kind="diagram",
        tint_layer=tint,
        ink_layer=ink_img,
        width=canvas_w,
        height=canvas_h,
        text_lines=text_lines,
    )


def render_diagram_block(
    code: str,
    language: str,
    max_width: int,
    label_font: ImageFont.FreeTypeFont,
    root_font: ImageFont.FreeTypeFont,
    small_font: ImageFont.FreeTypeFont,
    ink: InkPreset,
    highlighter_name: str,
    physics: HandwritingPhysics,
) -> Optional[DiagramRenderResult]:
    """Render a fenced ``diagram`` / ``mindmap`` / ASCII box-arrow block, or ``None`` to fall back to code."""
    kind = detect_diagram_kind(code, language)
    if kind is None:
        return None
    non_empty_lines = [ln for ln in code.splitlines() if ln.strip()]
    if len(non_empty_lines) > MAX_DIAGRAM_ITEMS:
        return None
    try:
        if kind == "mindmap":
            root = parse_mindmap(code, allow_multi_root=(language or "").strip().lower() in MINDMAP_LANGUAGES)
            if root is None:
                return None
            return _render_mindmap(root, max_width, label_font, root_font, small_font, ink, highlighter_name, physics)

        boxes = parse_ascii_boxes(code)
        if boxes is not None:
            return _render_ascii_boxes(boxes, max_width, label_font, small_font, ink, highlighter_name, physics)
        graph = parse_bracket_flow(code)
        if graph is not None:
            if len(graph.nodes) > MAX_DIAGRAM_ITEMS:
                return None
            return _render_flow_graph(graph, max_width, label_font, small_font, ink, highlighter_name, physics)
    except ValueError:
        return None
    return None
