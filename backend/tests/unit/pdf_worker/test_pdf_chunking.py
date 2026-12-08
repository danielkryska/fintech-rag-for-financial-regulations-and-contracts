from __future__ import annotations

import json
from itertools import pairwise

from pdf_worker_fakes import CharTokenCounter

from rag.pdf_worker.business.chunk_file import build_chunk_file
from rag.pdf_worker.business.chunking import (
    CHILD_MAX_TOKENS,
    OVERLAP_TOKENS,
    PARENT_MAX_TOKENS,
    TiktokenCounter,
    build_chunks,
)
from rag.pdf_worker.models import Section, SectionSegment

COUNTER = CharTokenCounter()


def _section(*segments: tuple[str, int], path: tuple[str, ...] = ("1 Introduction",)) -> Section:
    return Section(
        path=path,
        level=1,
        segments=tuple(SectionSegment(text=text, page_number=page) for text, page in segments),
    )


def _children(chunks):
    return [chunk for chunk in chunks if not chunk.is_parent]


def test_a_small_section_is_one_child_under_its_parent() -> None:
    text = "a" * 500
    chunks = build_chunks("doc-1", 1, (_section((text, 1)),), COUNTER)

    children = _children(chunks)
    assert len(chunks) == 2
    assert len(children) == 1
    assert children[0].part == 1
    assert children[0].part_count == 1
    assert children[0].text == text
    assert children[0].parent_id == chunks[0].id
    assert children[0].core == (0, len(text))
    assert chunks[0].core is None
    assert chunks[0].is_parent is True
    assert chunks[0].part == 0


def test_large_section_windows_at_1024_tokens_with_102_overlap() -> None:
    text = "".join(chr(ord("a") + index % 26) for index in range(3000))
    chunks = build_chunks("doc-1", 1, (_section((text, 1)),), COUNTER)

    children = _children(chunks)
    assert [len(child.text) for child in children] == [1024, 1024, 1024, 234]
    assert all(len(child.text) <= CHILD_MAX_TOKENS for child in children)
    for previous, following in pairwise(children):
        assert previous.text[-OVERLAP_TOKENS:] == following.text[:OVERLAP_TOKENS]
    assert [child.part for child in children] == [1, 2, 3, 4]
    assert [child.part_count for child in children] == [4, 4, 4, 4]


def test_multi_window_cores_exclude_the_overlap_head_and_tail() -> None:
    text = "".join(chr(ord("a") + index % 26) for index in range(3000))
    children = _children(build_chunks("doc-1", 1, (_section((text, 1)),), COUNTER))

    assert children[0].core == (0, len(children[0].text) - OVERLAP_TOKENS)
    for child in children[1:-1]:
        assert child.core == (OVERLAP_TOKENS, len(child.text) - OVERLAP_TOKENS)
    assert children[-1].core == (OVERLAP_TOKENS, len(children[-1].text))


def test_parent_text_is_capped_at_4096_tokens() -> None:
    text = "b" * 5000
    chunks = build_chunks("doc-1", 1, (_section((text, 1)),), COUNTER)

    parent = chunks[0]
    assert parent.is_parent is True
    assert len(parent.text) == PARENT_MAX_TOKENS
    assert len(_children(chunks)) == 6


def test_chunk_ids_are_deterministic_and_part_scoped() -> None:
    text = "c" * 1200
    first = build_chunks("doc-1", 2, (_section((text, 1)),), COUNTER)
    second = build_chunks("doc-1", 2, (_section((text, 1)),), COUNTER)

    assert [chunk.id for chunk in first] == [chunk.id for chunk in second]
    children = _children(first)
    assert len({chunk.id for chunk in first}) == len(first)
    assert all(len(chunk.id) == 16 for chunk in first)
    assert all(int(chunk.id, 16) >= 0 for chunk in first)
    assert children[0].parent_id == first[0].id


def test_children_are_linked_in_document_order() -> None:
    sections = (_section(("d" * 1200, 1)), _section(("e" * 1200, 2), path=("2 Terms",)))
    chunks = build_chunks("doc-1", 1, sections, COUNTER)

    children = _children(chunks)
    assert children[0].prev_id is None
    assert children[0].next_id == children[1].id
    assert children[1].prev_id == children[0].id
    assert children[-1].next_id is None
    assert chunks[0].prev_id is None
    assert chunks[0].next_id is None


def test_page_ranges_are_ascending_and_within_the_section() -> None:
    section = _section(("f" * 1500, 1), ("g" * 1500, 2))
    chunks = build_chunks("doc-1", 1, (section,), COUNTER)

    children = _children(chunks)
    assert all(child.page_start <= child.page_end for child in children)
    starts = [child.page_start for child in children]
    assert starts == sorted(starts)
    assert children[0].page_start == 1
    assert children[-1].page_end == 2


def test_chunk_file_is_stable_and_complete() -> None:
    chunks = build_chunks("doc-1", 3, (_section(("h" * 600, 1)),), COUNTER)
    body = build_chunk_file("doc-1", 3, "acme", chunks)
    again = build_chunk_file("doc-1", 3, "acme", chunks)

    assert body == again
    payload = json.loads(body)
    assert payload["docId"] == "doc-1"
    assert payload["version"] == 3
    assert payload["tenant"] == "acme"
    assert payload["chunkCount"] == 1
    chunk = payload["chunks"][0]
    assert set(chunk) == {
        "id",
        "docId",
        "version",
        "sectionPath",
        "part",
        "partCount",
        "isParent",
        "parentId",
        "prevId",
        "nextId",
        "pageStart",
        "pageEnd",
        "text",
    }
    assert chunk["sectionPath"] == ["1 Introduction"]
    assert chunk["isParent"] is True
    assert "core" not in chunk
    child = payload["chunks"][1]
    assert child["isParent"] is False
    assert child["core"] == [0, len(child["text"])]


def test_tiktoken_counter_uses_the_cl100k_base_encoding() -> None:
    counter = TiktokenCounter()

    assert counter.count("hello world") == 2
    assert counter.decode(counter.encode("hello world")) == "hello world"
