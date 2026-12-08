"""Read and rewrite the extracted chunk file without touching any other field."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from pydantic import ValidationError

from rag.pii_worker.models import ChunkDocument

Replacement = tuple[int, int, str]
CORE_OFFSET_COUNT = 2


class ChunkFileInvalid(Exception):
    """The input artifact is not a chunk file for this job."""


def load_chunk_document(
    data: bytes,
    *,
    doc_id: str,
    version: int,
    tenant: str,
) -> tuple[ChunkDocument, dict[str, Any]]:
    try:
        raw = json.loads(data)
    except (ValueError, UnicodeDecodeError) as exc:
        raise ChunkFileInvalid("the chunk file is not valid JSON") from exc
    if not isinstance(raw, dict):
        raise ChunkFileInvalid("the chunk file is not an object")
    try:
        document = ChunkDocument.model_validate(raw)
    except ValidationError as exc:
        raise ChunkFileInvalid("the chunk file does not match its shape") from exc
    if (document.doc_id, document.version, document.tenant) != (doc_id, version, tenant):
        raise ChunkFileInvalid("the chunk file belongs to another document version")
    if not isinstance(raw.get("chunks"), list):
        raise ChunkFileInvalid("the chunk file has no chunk list")
    return document, raw


def write_chunk_document(
    raw: dict[str, Any],
    texts: list[str],
    entity_ids_by_chunk: Sequence[Sequence[str]],
) -> bytes:
    chunks = raw["chunks"]
    if (
        not isinstance(chunks, list)
        or len(chunks) != len(texts)
        or len(chunks) != len(entity_ids_by_chunk)
    ):
        raise ChunkFileInvalid("the chunk list changed while rewriting")
    for chunk, text, entity_ids in zip(chunks, texts, entity_ids_by_chunk, strict=True):
        if not isinstance(chunk, dict):
            raise ChunkFileInvalid("a chunk entry is not an object")
        chunk["text"] = text
        chunk["entityIds"] = sorted(set(entity_ids))
    return json.dumps(raw, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def map_core_offsets(
    core: tuple[int, int],
    replacements: Sequence[Replacement],
) -> tuple[int, int]:
    """Map a core boundary from the original text to the redacted text.

    A replacement that straddles a boundary is included in the core: the start
    boundary moves to the placeholder's start and the end boundary to its end, so
    redaction never drops part of the core from the embedding text.
    """
    ordered = sorted(replacements)
    start = _map_start(core[0], ordered)
    end = _map_end(core[1], ordered)
    return start, max(start, end)


def remap_core_offsets(
    raw: dict[str, Any],
    replacements: Sequence[Sequence[Replacement]],
    redacted_texts: Sequence[str],
) -> None:
    chunks = raw.get("chunks")
    if (
        not isinstance(chunks, list)
        or len(chunks) != len(replacements)
        or len(chunks) != len(redacted_texts)
    ):
        raise ChunkFileInvalid("the chunk list changed while remapping")
    for chunk, chunk_replacements, redacted in zip(
        chunks, replacements, redacted_texts, strict=True
    ):
        if not isinstance(chunk, dict):
            raise ChunkFileInvalid("a chunk entry is not an object")
        core = chunk.get("core")
        if core is None:
            continue
        if not isinstance(core, (list, tuple)) or len(core) != CORE_OFFSET_COUNT:
            raise ChunkFileInvalid("a chunk core is not a pair")
        start, end = map_core_offsets((int(core[0]), int(core[1])), chunk_replacements)
        chunk["core"] = [
            min(max(start, 0), len(redacted)),
            min(max(end, start), len(redacted)),
        ]


def _map_start(position: int, replacements: Sequence[Replacement]) -> int:
    shift = 0
    for start, end, placeholder in replacements:
        if start < position < end:
            return start + shift
        if end <= position:
            shift += len(placeholder) - (end - start)
        elif start >= position:
            break
    return position + shift


def _map_end(position: int, replacements: Sequence[Replacement]) -> int:
    shift = 0
    for start, end, placeholder in replacements:
        delta = len(placeholder) - (end - start)
        if start < position < end:
            return end + shift + delta
        if end <= position:
            shift += delta
        elif start >= position:
            break
    return position + shift
