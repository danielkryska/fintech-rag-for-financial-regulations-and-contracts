from __future__ import annotations

import json

from rag.pdf_worker.models import Chunk


def build_chunk_file(
    doc_id: str,
    version: int,
    tenant: str,
    chunks: tuple[Chunk, ...],
) -> bytes:
    payload: dict[str, object] = {
        "docId": doc_id,
        "version": version,
        "tenant": tenant,
        "chunkCount": sum(1 for chunk in chunks if not chunk.is_parent),
        "chunks": [_chunk_json(chunk) for chunk in chunks],
    }
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _chunk_json(chunk: Chunk) -> dict[str, object]:
    payload: dict[str, object] = {
        "id": chunk.id,
        "docId": chunk.doc_id,
        "version": chunk.version,
        "sectionPath": list(chunk.section_path),
        "part": chunk.part,
        "partCount": chunk.part_count,
        "isParent": chunk.is_parent,
        "parentId": chunk.parent_id,
        "prevId": chunk.prev_id,
        "nextId": chunk.next_id,
        "pageStart": chunk.page_start,
        "pageEnd": chunk.page_end,
        "text": chunk.text,
    }
    if chunk.core is not None:
        payload["core"] = [chunk.core[0], chunk.core[1]]
    return payload
