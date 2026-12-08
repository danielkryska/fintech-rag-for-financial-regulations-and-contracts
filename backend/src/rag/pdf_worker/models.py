from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class TextBlock:
    page_number: int
    top: float
    text: str
    size: float
    bold: bool


@dataclass(frozen=True, slots=True)
class TableBlock:
    page_number: int
    top: float
    rows: tuple[tuple[str, ...], ...]


Block = TextBlock | TableBlock


@dataclass(frozen=True, slots=True)
class PageLayout:
    number: int
    blocks: tuple[Block, ...]
    text_char_count: int


@dataclass(frozen=True, slots=True)
class ParsedDocument:
    pages: tuple[PageLayout, ...]


@dataclass(frozen=True, slots=True)
class SectionSegment:
    text: str
    page_number: int


@dataclass(frozen=True, slots=True)
class Section:
    path: tuple[str, ...]
    level: int
    segments: tuple[SectionSegment, ...]

    @property
    def text(self) -> str:
        return "\n".join(segment.text for segment in self.segments)

    @property
    def page_start(self) -> int:
        pages = [segment.page_number for segment in self.segments]
        return min(pages) if pages else 0

    @property
    def page_end(self) -> int:
        pages = [segment.page_number for segment in self.segments]
        return max(pages) if pages else 0

    def page_span(self, start: int, end: int) -> tuple[int, int]:
        pages: list[int] = []
        offset = 0
        for index, segment in enumerate(self.segments):
            if index:
                offset += 1
            segment_start = offset
            segment_end = offset + len(segment.text)
            if segment_end > start and segment_start < end:
                pages.append(segment.page_number)
            offset = segment_end
        if not pages:
            return self.page_start, self.page_end
        return min(pages), max(pages)


@dataclass(frozen=True, slots=True)
class Chunk:
    id: str
    doc_id: str
    version: int
    section_path: tuple[str, ...]
    part: int
    part_count: int
    is_parent: bool
    parent_id: str | None
    prev_id: str | None
    next_id: str | None
    page_start: int
    page_end: int
    text: str
    core: tuple[int, int] | None = None
