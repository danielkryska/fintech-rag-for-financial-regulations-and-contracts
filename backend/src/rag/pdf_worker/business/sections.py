from __future__ import annotations

import re

from rag.pdf_worker.business.tables import to_markdown
from rag.pdf_worker.models import (
    Block,
    ParsedDocument,
    Section,
    SectionSegment,
    TableBlock,
    TextBlock,
)

HEADING_SCALE = 1.15
PREAMBLE_TITLE = "Preamble"

_NUMBERED_HEADING = re.compile(r"^(\d+(?:\.\d+)*)\s+\S")


class _SectionBuilder:
    def __init__(self, path: tuple[str, ...], level: int) -> None:
        self.path = path
        self.level = level
        self.segments: list[SectionSegment] = []

    def add(self, text: str, page_number: int) -> None:
        self.segments.append(SectionSegment(text=text, page_number=page_number))

    def build(self) -> Section | None:
        if not any(segment.text.strip() for segment in self.segments):
            return None
        return Section(path=self.path, level=self.level, segments=tuple(self.segments))


def build_sections(document: ParsedDocument) -> tuple[Section, ...]:
    blocks = _ordered_blocks(document)
    median = _body_median(blocks)
    siblings: dict[tuple[str, ...], dict[str, int]] = {}
    builders: list[_SectionBuilder] = []
    stack: list[_SectionBuilder] = []
    preamble = _SectionBuilder((PREAMBLE_TITLE,), 1)
    builders.append(preamble)

    for block in blocks:
        if isinstance(block, TextBlock) and _is_heading(block, median):
            level = _heading_level(block.text)
            while stack and stack[-1].level >= level:
                stack.pop()
            parent_path = stack[-1].path if stack else ()
            title = _unique_title(parent_path, block.text, siblings)
            builder = _SectionBuilder(path=(*parent_path, title), level=level)
            builder.add(block.text.strip(), block.page_number)
            builders.append(builder)
            stack.append(builder)
            continue
        target = stack[-1] if stack else preamble
        if isinstance(block, TableBlock):
            markdown = to_markdown(block.rows)
            if markdown:
                target.add(markdown, block.page_number)
        else:
            target.add(block.text, block.page_number)

    return tuple(section for builder in builders if (section := builder.build()) is not None)


def _ordered_blocks(document: ParsedDocument) -> tuple[Block, ...]:
    return tuple(block for page in document.pages for block in page.blocks)


def _body_median(blocks: tuple[Block, ...]) -> float:
    weighted: list[tuple[float, int]] = []
    for block in blocks:
        if not isinstance(block, TextBlock):
            continue
        weight = len(block.text.strip())
        if weight and block.size > 0:
            weighted.append((block.size, weight))
    if not weighted:
        return 0.0
    weighted.sort()
    total = sum(weight for _, weight in weighted)
    running = 0
    for size, weight in weighted:
        running += weight
        if running * 2 >= total:
            return size
    return weighted[-1][0]


def _is_heading(block: TextBlock, median: float) -> bool:
    if median > 0 and block.size >= median * HEADING_SCALE:
        return True
    return block.bold and _NUMBERED_HEADING.match(block.text.strip()) is not None


def _heading_level(text: str) -> int:
    match = _NUMBERED_HEADING.match(text.strip())
    if match is None:
        return 1
    return match.group(1).count(".") + 1


def _unique_title(
    parent_path: tuple[str, ...],
    title: str,
    siblings: dict[tuple[str, ...], dict[str, int]],
) -> str:
    cleaned = title.strip() or "(untitled)"
    counts = siblings.setdefault(parent_path, {})
    occurrence = counts.get(cleaned, 0) + 1
    counts[cleaned] = occurrence
    return cleaned if occurrence == 1 else f"{cleaned} ({occurrence})"
