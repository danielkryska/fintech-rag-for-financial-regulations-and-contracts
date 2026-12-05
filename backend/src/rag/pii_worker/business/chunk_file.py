"""Read and rewrite the extracted chunk file without touching any other field."""

from __future__ import annotations

import json
from typing import Any

from pydantic import ValidationError

from rag.pii_worker.models import ChunkDocument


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


def write_chunk_document(raw: dict[str, Any], texts: list[str]) -> bytes:
    chunks = raw["chunks"]
    if not isinstance(chunks, list) or len(chunks) != len(texts):
        raise ChunkFileInvalid("the chunk list changed while rewriting")
    for chunk, text in zip(chunks, texts, strict=True):
        if not isinstance(chunk, dict):
            raise ChunkFileInvalid("a chunk entry is not an object")
        chunk["text"] = text
    return json.dumps(raw, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
