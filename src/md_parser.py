"""Backward-compatible re-export shim for ``src.parser``."""

from .parser import (
    Block,
    BulletItemBlock,
    CalloutBlock,
    CodeBlock,
    HeadingBlock,
    HorizontalRuleBlock,
    InlineSpan,
    NumberedItemBlock,
    ParagraphBlock,
    TableBlock,
    parse_inline,
    parse_markdown,
)

__all__ = [
    "Block",
    "BulletItemBlock",
    "CalloutBlock",
    "CodeBlock",
    "HeadingBlock",
    "HorizontalRuleBlock",
    "InlineSpan",
    "NumberedItemBlock",
    "ParagraphBlock",
    "TableBlock",
    "parse_inline",
    "parse_markdown",
]
