from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import replace
from typing import Protocol

import tiktoken
from tiktoken.core import Encoding

from rag.pdf_worker.models import Chunk, Section

CHILD_MAX_TOKENS = 1024
OVERLAP_TOKENS = 102
PARENT_MAX_TOKENS = 4096
CHUNK_ID_HEX = 16


class TokenCounter(Protocol):
    def encode(self, text: str) -> list[int]: ...

    def decode(self, tokens: Sequence[int]) -> str: ...

    def count(self, text: str) -> int: ...


class TiktokenCounter:
    def __init__(self) -> None:
        self._encoding: Encoding | None = None

    def _get_encoding(self) -> Encoding:
        if self._encoding is None:
            self._encoding = tiktoken.get_encoding("cl100k_base")
        return self._encoding

    def encode(self, text: str) -> list[int]:
        return list(self._get_encoding().encode(text))

    def decode(self, tokens: Sequence[int]) -> str:
        return self._get_encoding().decode(list(tokens))

    def count(self, text: str) -> int:
        return len(self.encode(text))


def build_chunks(
    doc_id: str,
    version: int,
    sections: tuple[Section, ...],
    counter: TokenCounter,
) -> tuple[Chunk, ...]:
    chunks: list[Chunk] = []
    for section in sections:
        chunks.extend(_section_chunks(doc_id, version, section, counter))
    return _link_children(chunks)


def _section_chunks(
    doc_id: str,
    version: int,
    section: Section,
    counter: TokenCounter,
) -> list[Chunk]:
    tokens = counter.encode(section.text)
    if not tokens:
        return []
    windows = _windows(tokens)
    parent_id = chunk_id(doc_id, version, section.path, 0)
    chunks = [
        Chunk(
            id=parent_id,
            doc_id=doc_id,
            version=version,
            section_path=section.path,
            part=0,
            part_count=len(windows),
            is_parent=True,
            parent_id=None,
            prev_id=None,
            next_id=None,
            page_start=section.page_start,
            page_end=section.page_end,
            text=counter.decode(tokens[:PARENT_MAX_TOKENS]),
        )
    ]
    token_cursor = 0
    char_cursor = 0
    for index, (start, end) in enumerate(windows):
        part = index + 1
        if start > token_cursor:
            char_cursor += len(counter.decode(tokens[token_cursor:start]))
            token_cursor = start
        window_tokens = tokens[start:end]
        text = counter.decode(window_tokens)
        page_start, page_end = section.page_span(char_cursor, char_cursor + len(text))
        chunks.append(
            Chunk(
                id=chunk_id(doc_id, version, section.path, part),
                doc_id=doc_id,
                version=version,
                section_path=section.path,
                part=part,
                part_count=len(windows),
                is_parent=False,
                parent_id=parent_id,
                prev_id=None,
                next_id=None,
                page_start=page_start,
                page_end=page_end,
                text=text,
                core=_core_offsets(windows, index, window_tokens, text, counter),
            )
        )
    return chunks


def _core_offsets(
    windows: Sequence[tuple[int, int]],
    index: int,
    window_tokens: Sequence[int],
    text: str,
    counter: TokenCounter,
) -> tuple[int, int]:
    head_tokens = windows[index - 1][1] - windows[index][0] if index else 0
    tail_tokens = windows[index][1] - windows[index + 1][0] if index + 1 < len(windows) else 0
    start = len(counter.decode(window_tokens[:head_tokens])) if head_tokens else 0
    if tail_tokens:
        end = len(text) - len(counter.decode(window_tokens[-tail_tokens:]))
    else:
        end = len(text)
    return start, end


def _windows(tokens: Sequence[int]) -> list[tuple[int, int]]:
    if len(tokens) <= CHILD_MAX_TOKENS:
        return [(0, len(tokens))]
    stride = CHILD_MAX_TOKENS - OVERLAP_TOKENS
    return [
        (start, min(start + CHILD_MAX_TOKENS, len(tokens)))
        for start in range(0, len(tokens), stride)
    ]


def chunk_id(doc_id: str, version: int, section_path: tuple[str, ...], part: int) -> str:
    path = "/".join(section_path)
    # The chunk id is a content address, not a security boundary.
    digest = hashlib.sha1(f"{doc_id}:{version}:{path}:{part}".encode()).hexdigest()  # noqa: S324
    return digest[:CHUNK_ID_HEX]


def _link_children(chunks: list[Chunk]) -> tuple[Chunk, ...]:
    children = [chunk for chunk in chunks if not chunk.is_parent]
    linked: dict[str, Chunk] = {}
    for index, chunk in enumerate(children):
        prev_id = children[index - 1].id if index > 0 else None
        next_id = children[index + 1].id if index + 1 < len(children) else None
        if prev_id is not None or next_id is not None:
            linked[chunk.id] = replace(chunk, prev_id=prev_id, next_id=next_id)
    return tuple(linked.get(chunk.id, chunk) for chunk in chunks)
