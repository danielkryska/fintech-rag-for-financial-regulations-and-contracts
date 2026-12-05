from __future__ import annotations

from itertools import pairwise

from hypothesis import given, settings
from hypothesis import strategies as st
from pdf_worker_fakes import CharTokenCounter

from rag.pdf_worker.business.chunking import (
    CHILD_MAX_TOKENS,
    OVERLAP_TOKENS,
    PARENT_MAX_TOKENS,
    build_chunks,
)
from rag.pdf_worker.models import Chunk, Section, SectionSegment

COUNTER = CharTokenCounter()
SECTION_PATH = ("1 Introduction",)
SETTINGS = settings(max_examples=60, deadline=None)

_PRINTABLE = st.characters(min_codepoint=32, max_codepoint=126)


@st.composite
def sections(draw: st.DrawFn) -> Section:
    segment_count = draw(st.integers(min_value=1, max_value=4))
    page = draw(st.integers(min_value=1, max_value=5))
    segments: list[SectionSegment] = []
    for _ in range(segment_count):
        text = draw(st.text(alphabet=_PRINTABLE, min_size=1, max_size=600))
        segments.append(SectionSegment(text=text, page_number=page))
        page += draw(st.integers(min_value=0, max_value=3))
    return Section(path=SECTION_PATH, level=1, segments=tuple(segments))


def _children(chunks: tuple[Chunk, ...]) -> list[Chunk]:
    return [chunk for chunk in chunks if not chunk.is_parent]


@SETTINGS
@given(section=sections())
def test_no_chunk_exceeds_its_token_limit(section: Section) -> None:
    chunks = build_chunks("doc-1", 3, (section,), COUNTER)

    children = _children(chunks)
    assert children
    for child in children:
        assert COUNTER.count(child.text) <= CHILD_MAX_TOKENS
    parent = next(chunk for chunk in chunks if chunk.is_parent)
    assert COUNTER.count(parent.text) <= PARENT_MAX_TOKENS


@SETTINGS
@given(section=sections())
def test_adjacent_children_overlap_by_the_configured_window(section: Section) -> None:
    children = _children(build_chunks("doc-1", 1, (section,), COUNTER))

    for previous, following in pairwise(children):
        overlap = min(OVERLAP_TOKENS, len(following.text))
        assert previous.text[-overlap:] == following.text[:overlap]


@SETTINGS
@given(section=sections())
def test_page_ranges_are_ascending_and_inside_the_section(section: Section) -> None:
    children = _children(build_chunks("doc-1", 1, (section,), COUNTER))

    assert all(child.page_start <= child.page_end for child in children)
    assert all(
        section.page_start <= child.page_start <= child.page_end <= section.page_end
        for child in children
    )
    starts = [child.page_start for child in children]
    ends = [child.page_end for child in children]
    assert starts == sorted(starts)
    assert ends == sorted(ends)


@SETTINGS
@given(section=sections())
def test_chunk_ids_are_deterministic_and_unique(section: Section) -> None:
    first = build_chunks("doc-1", 7, (section,), COUNTER)
    second = build_chunks("doc-1", 7, (section,), COUNTER)

    ids = [chunk.id for chunk in first]
    assert ids == [chunk.id for chunk in second]
    assert len(set(ids)) == len(ids)
    assert all(len(part) == 16 for part in ids)


@SETTINGS
@given(section=sections())
def test_children_are_numbered_contiguously_from_one(section: Section) -> None:
    children = _children(build_chunks("doc-1", 1, (section,), COUNTER))

    assert [child.part for child in children] == list(range(1, len(children) + 1))
    assert all(child.part_count == len(children) for child in children)


def test_overlap_is_ten_percent_of_the_child_window_within_one_token() -> None:
    assert abs(OVERLAP_TOKENS - CHILD_MAX_TOKENS * 0.10) <= 1
