"""Post-render QA auditor comparing source Markdown against a rendered PDF's 3 Tr text layer.

Important limitation:
    This module audits the embedded invisible ``3 Tr`` search/extraction layer emitted
    by ``handwrite_studio`` alongside layout placement telemetry (code blocks, tables,
    and callouts). It is **not** lossless visual OCR of rasterized handwriting strokes.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set, Tuple

from .parser import (
    CalloutBlock,
    CodeBlock,
    HeadingBlock,
    NumberedItemBlock,
    ParagraphBlock,
    TableBlock,
    parse_markdown,
)
from .pdf_builder import extract_pdf_text_blocks, normalize_text_line

ORPHAN_FENCE_LABELS = frozenset({"jsp", "rjsp", "java", "html", "text", "diagram", "mindmap"})

_TRAP_NUMBER_UNIT_RE = re.compile(
    r"(?<![A-Za-z0-9_])(\d+)\s+(relationships?|types?|stages?|methods?|scopes?|ways?|layers?|steps?|bytes?|KB|MB|characters?|chars?|categories|interfaces?|classes|annotations?|mappings?|states?|beans?|directives?|tags?|rules?)\b",
    re.IGNORECASE,
)
_EXPLICIT_ANSWER_NUM_RE = re.compile(
    r"\b(?:answer|ans|total|count|result|default|limit|max|min)\s*[:=]\s*(\d+)\b",
    re.IGNORECASE,
)
_HIGH_RISK_IDENT_RE = re.compile(
    r"(?<![A-Za-z0-9_])("
    r"@[A-Za-z_][A-Za-z0-9_]*"
    r"|_[A-Za-z][A-Za-z0-9_]*(?:\(\))?"
    r"|[A-Za-z][A-Za-z0-9_]*(?:Id|Init|Destroy|Service|Safe|Entity|Repository|Interval|Dispatcher|Session|Context|Config|Request|Response|Header|Cookie|Filter|Listener)(?:\(\))?"
    r"|(?:userId|jspInit|jspDestroy|_jspService|isThreadSafe|setMaxInactiveInterval|ResponseEntity|JpaRepository|HttpServlet|RequestDispatcher)(?:\(\))?"
    r")(?![A-Za-z0-9_])"
)
_JSP_TAG_SNIPPET_RE = re.compile(r"<%[=!@]?(?:(?!%>).){1,60}%>")
_STANDALONE_NUM_RE = re.compile(r"(?<![A-Za-z0-9_])(\d+)(?![A-Za-z0-9_])")
_EXAM_TRAP_HINT_RE = re.compile(r"\bexam[\s-]+trap\b|\btrap\s*:", re.IGNORECASE)


@dataclass(frozen=True)
class QAFinding:
    """Single post-render QA warning or error."""

    severity: str  # "warning" | "error"
    code: str
    message: str
    details: Dict[str, object] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, object]:
        return {
            "severity": self.severity,
            "code": self.code,
            "message": self.message,
            "details": dict(self.details),
        }


@dataclass(frozen=True)
class QAReport:
    """Structured result emitted by ``--qa-report``."""

    source_path: str
    pdf_path: str
    page_count: int
    passed: bool
    findings: List[QAFinding] = field(default_factory=list)
    stats: Dict[str, object] = field(default_factory=dict)

    @property
    def error_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == "error")

    @property
    def warning_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == "warning")

    def to_dict(self) -> Dict[str, object]:
        return {
            "source_path": self.source_path,
            "pdf_path": self.pdf_path,
            "page_count": self.page_count,
            "passed": self.passed,
            "error_count": self.error_count,
            "warning_count": self.warning_count,
            "stats": dict(self.stats),
            "findings": [f.to_dict() for f in self.findings],
            "note": "Audits the embedded 3 Tr PDF text layer and placement metadata (not lossless visual OCR).",
        }

    def format_text(self) -> str:
        status = "PASS" if self.passed else "FAIL"
        lines = [
            f"QA Report [{status}]: {self.pdf_path} "
            f"(pages={self.page_count}, errors={self.error_count}, warnings={self.warning_count})"
        ]
        for finding in self.findings:
            tag = "ERR" if finding.severity == "error" else "WARN"
            lines.append(f"  [{tag}] {finding.code}: {finding.message}")
        if not self.findings:
            lines.append("  No issues detected in embedded 3 Tr text layer or block placements.")
        return "\n".join(lines)

    def write_json(self, dest: Path) -> Path:
        target = Path(dest).expanduser().resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(self.to_dict(), indent=2) + "\n", encoding="utf-8")
        return target


def _normalize_ws(text: str) -> str:
    return " ".join(text.split())


def _extract_body_lines_from_page_blocks(page_blocks: Sequence[Sequence[str]]) -> List[str]:
    """Pull body-zone lines from per-page BT...ET blocks (ignoring header/footer bands when 3 blocks exist)."""
    body_lines: List[str] = []
    for blocks in page_blocks:
        if len(blocks) >= 3:
            target = blocks[1]
        elif blocks:
            target = blocks[0]
        else:
            continue
        body_lines.extend(target.splitlines())
    return body_lines


def _collect_source_expectations(source_markdown: str) -> Tuple[List[str], List[str], List[Tuple[str, str]], Set[str]]:
    """Return ``(trap_numbers, numeric_answers, trap_contexts, high_risk_identifiers)``."""
    blocks = parse_markdown(source_markdown)
    trap_numbers: List[str] = []
    numeric_answers: List[str] = []
    trap_contexts: List[Tuple[str, str]] = []
    high_risk_idents: Set[str] = set()

    def scan_text(text: str, in_trap: bool = False) -> None:
        norm = normalize_text_line(text, strip_leading=True)
        for m in _HIGH_RISK_IDENT_RE.finditer(norm):
            tok = m.group(1)
            # Strip trailing () only for bare-name matching flexibility while keeping full token if present.
            if len(tok) >= 4:
                high_risk_idents.add(tok)
        for m in _JSP_TAG_SNIPPET_RE.finditer(norm):
            high_risk_idents.add(_normalize_ws(m.group(0)))

        for m in _EXPLICIT_ANSWER_NUM_RE.finditer(norm):
            val = m.group(1)
            if val not in numeric_answers:
                numeric_answers.append(val)

        for m in _TRAP_NUMBER_UNIT_RE.finditer(norm):
            pair = f"{m.group(1)} {m.group(2)}"
            if m.group(1) not in numeric_answers:
                numeric_answers.append(m.group(1))
            if in_trap or _EXAM_TRAP_HINT_RE.search(norm):
                if m.group(1) not in trap_numbers:
                    trap_numbers.append(m.group(1))
                trap_contexts.append((m.group(1), pair))

        if in_trap:
            for m in _STANDALONE_NUM_RE.finditer(norm):
                num = m.group(1)
                if num not in trap_numbers:
                    trap_numbers.append(num)
                if not any(n == num for n, _ in trap_contexts):
                    trap_contexts.append((num, _normalize_ws(norm)[:72]))

    for blk in blocks:
        if isinstance(blk, CalloutBlock):
            is_trap = blk.is_exam_trap or blk.kind == "exam_trap"
            plain = " ".join("".join(s.text for s in p).strip() for p in blk.paragraphs).strip()
            if plain:
                scan_text(plain, in_trap=is_trap)
            elif is_trap:
                trap_contexts.append(("", blk.label or "Exam Trap:"))
        elif isinstance(blk, (HeadingBlock, ParagraphBlock)):
            plain = "".join(s.text for s in blk.spans).strip()
            scan_text(plain, in_trap=bool(_EXAM_TRAP_HINT_RE.search(plain)))
        elif isinstance(blk, NumberedItemBlock):
            plain = "".join(s.text for s in blk.spans).strip()
            scan_text(plain, in_trap=bool(_EXAM_TRAP_HINT_RE.search(plain)))
        elif isinstance(blk, CodeBlock):
            scan_text(blk.code, in_trap=False)
        elif isinstance(blk, TableBlock):
            for cell in blk.headers:
                scan_text("".join(s.text for s in cell), in_trap=False)
            for row in blk.rows:
                for cell in row:
                    scan_text("".join(s.text for s in cell), in_trap=False)

    return trap_numbers, numeric_answers, trap_contexts, high_risk_idents


def audit_pdf_texts(
    source_markdown: str,
    page_blocks: Sequence[Sequence[str]],
    source_path: str = "<memory>",
    pdf_path: str = "<memory>",
    renderer_placements: Optional[Dict[str, object]] = None,
) -> QAReport:
    """Audit extracted PDF ``BT...ET`` text blocks and placement telemetry against source Markdown."""
    findings: List[QAFinding] = []
    body_lines = _extract_body_lines_from_page_blocks(page_blocks)
    normalized_lines = [ln.strip() for ln in body_lines]
    joined_body = _normalize_ws(" ".join(normalized_lines))

    trap_numbers, numeric_answers, trap_contexts, high_risk_idents = _collect_source_expectations(source_markdown)

    # 1. Missing numeric answers or blanked Exam Trap numbers (error severity).
    missing_trap_nums: List[str] = []
    for num, ctx in trap_contexts:
        if not num:
            findings.append(
                QAFinding(
                    severity="error",
                    code="blanked_exam_trap",
                    message=f"Source contains an empty Exam Trap block ({ctx!r}).",
                    details={"context": ctx},
                )
            )
            continue
        pat = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(num)}(?![A-Za-z0-9_])")
        unit_match = _TRAP_NUMBER_UNIT_RE.fullmatch(ctx.strip())
        missing = not pat.search(joined_body)
        if not missing and unit_match:
            raw_unit = unit_match.group(2)
            unit_pat = (
                rf"{re.escape(raw_unit[:-1])}s?"
                if raw_unit.lower().endswith("s") and len(raw_unit) > 3
                else rf"{re.escape(raw_unit)}s?"
            )
            pair_pat = re.compile(
                rf"(?<![A-Za-z0-9_]){re.escape(num)}[\s()*_:`'\"]{{1,20}}{unit_pat}",
                re.IGNORECASE,
            )
            missing = not pair_pat.search(joined_body)
        if missing:
            missing_trap_nums.append(num)
            findings.append(
                QAFinding(
                    severity="error",
                    code="missing_trap_number",
                    message=f"Exam Trap numeric answer '{num}' missing from PDF text layer (source context: {ctx!r}).",
                    details={"number": num, "context": ctx},
                )
            )

    missing_answers: List[str] = []
    for num in numeric_answers:
        if num in missing_trap_nums:
            continue
        pat = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(num)}(?![A-Za-z0-9_])")
        if not pat.search(joined_body):
            missing_answers.append(num)
            findings.append(
                QAFinding(
                    severity="error",
                    code="missing_numeric_answer",
                    message=f"Numeric answer '{num}' from source Markdown not found in PDF text layer.",
                    details={"number": num},
                )
            )

    # 2. Orphaned standalone fence-language labels in extracted body text.
    orphan_labels = sorted({ln.lower() for ln in normalized_lines if ln.lower() in ORPHAN_FENCE_LABELS})
    for lbl in orphan_labels:
        count = sum(1 for ln in normalized_lines if ln.lower() == lbl)
        findings.append(
            QAFinding(
                severity="error",
                code="orphan_fence_label",
                message=f"Orphaned fence-language label '{lbl}' appeared {count} time(s) in extracted PDF body text.",
                details={"label": lbl, "count": count},
            )
        )

    # 3. Split code/directive blocks, split tables, and split callouts (from renderer telemetry).
    split_code_count = 0
    split_table_count = 0
    split_callout_count = 0
    if renderer_placements:
        for cp in renderer_placements.get("code_blocks", []) or []:  # type: ignore[union-attr]
            if isinstance(cp, dict) and int(cp.get("chunks", 1)) > 1:
                split_code_count += 1
                findings.append(
                    QAFinding(
                        severity="warning",
                        code="split_code_block",
                        message=f"Code/directive block split across pages {cp.get('pages')} ({cp.get('line_count')} lines).",
                        details=dict(cp),
                    )
                )
        for tp in renderer_placements.get("tables", []) or []:  # type: ignore[union-attr]
            if isinstance(tp, dict) and int(tp.get("chunks", 1)) > 1:
                split_table_count += 1
                findings.append(
                    QAFinding(
                        severity="warning",
                        code="split_table",
                        message=f"Table split across pages {tp.get('pages')} ({tp.get('row_count')} rows).",
                        details=dict(tp),
                    )
                )
        for kp in renderer_placements.get("callouts", []) or []:  # type: ignore[union-attr]
            if isinstance(kp, dict) and int(kp.get("chunks", 1)) > 1:
                split_callout_count += 1
                findings.append(
                    QAFinding(
                        severity="warning",
                        code="split_callout",
                        message=f"Callout/Exam Trap '{kp.get('label') or kp.get('kind')}' split across pages {kp.get('pages')}.",
                        details=dict(kp),
                    )
                )

    # 4. High-risk identifier drift (check exact or whitespace-normalized match in body text).
    drifted_idents: List[str] = []
    for ident in sorted(high_risk_idents):
        core = ident[:-2] if ident.endswith("()") else ident
        if ident in joined_body or core in joined_body:
            continue
        drifted_idents.append(ident)
        findings.append(
            QAFinding(
                severity="warning",
                code="identifier_drift",
                message=f"High-risk identifier/tag '{ident}' was not found verbatim in extracted PDF body text.",
                details={"identifier": ident},
            )
        )

    passed = all(f.severity != "error" for f in findings)
    stats: Dict[str, object] = {
        "trap_numbers_checked": len(trap_numbers),
        "numeric_answers_checked": len(numeric_answers),
        "high_risk_identifiers_checked": len(high_risk_idents),
        "drifted_identifiers": len(drifted_idents),
        "orphan_fence_labels": len(orphan_labels),
        "split_code_blocks": split_code_count,
        "split_tables": split_table_count,
        "split_callouts": split_callout_count,
    }
    return QAReport(
        source_path=source_path,
        pdf_path=pdf_path,
        page_count=len(page_blocks),
        passed=passed,
        findings=findings,
        stats=stats,
    )


def audit_rendered_pdf(
    source_markdown: str,
    pdf_path: Path,
    source_path: Optional[Path] = None,
    renderer_placements: Optional[Dict[str, object]] = None,
) -> QAReport:
    """Extract text blocks from ``pdf_path`` on disk and run :func:`audit_pdf_texts`."""
    resolved_pdf = Path(pdf_path).expanduser().resolve()
    page_blocks = extract_pdf_text_blocks(resolved_pdf)
    return audit_pdf_texts(
        source_markdown=source_markdown,
        page_blocks=page_blocks,
        source_path=str(source_path) if source_path is not None else "<inline>",
        pdf_path=str(resolved_pdf),
        renderer_placements=renderer_placements,
    )


__all__ = [
    "ORPHAN_FENCE_LABELS",
    "QAFinding",
    "QAReport",
    "audit_pdf_texts",
    "audit_rendered_pdf",
]
