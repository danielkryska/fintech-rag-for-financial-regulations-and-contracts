"""Deterministic manifest and processed-key layout for the processed store.

``contentHashes`` maps every child chunk id to the content hash of its embedding
text, as defined by :mod:`rag.commons.embedding_text`: the section path, a blank
line, then the redacted core text without the overlap head and tail, SHA-256
after NFC normalisation and whitespace collapsing. C4 reuses the same hash as
its embedding-cache key, so re-ingesting unchanged text reuses the cached
vector. Parent chunks are kept in ``chunks.json`` but are not embedded and
therefore get no hash.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import ValidationError

from rag.commons.embedding_text import embedding_content_hash
from rag.temp_reg_worker.models import ChunkDocument, DocumentInfo


class ChunksUnreadable(Exception):
    """The pii artifact is not a chunk document for this version."""


def parse_chunk_document(data: bytes) -> ChunkDocument:
    try:
        return ChunkDocument.model_validate_json(data)
    except ValidationError as exc:
        raise ChunksUnreadable("the chunk artifact is not valid") from exc


def build_manifest(document: DocumentInfo, chunks: ChunkDocument) -> dict[str, Any]:
    if (
        chunks.doc_id != document.doc_id
        or chunks.version != document.version
        or chunks.tenant != document.tenant
    ):
        raise ChunksUnreadable("the chunk artifact belongs to another version")
    children = [chunk for chunk in chunks.chunks if not chunk.is_parent]
    identifiers = {chunk.id for chunk in children}
    if chunks.chunk_count != len(children) or len(identifiers) != len(children):
        raise ChunksUnreadable("the chunk artifact count is inconsistent")
    return {
        "docId": document.doc_id,
        "version": document.version,
        "tenant": document.tenant,
        "aclGroups": list(document.acl_groups),
        "docClass": document.doc_class,
        "chunkCount": len(children),
        "contentHashes": {
            chunk.id: embedding_content_hash(chunk.section_path, chunk.text, chunk.core)
            for chunk in children
        },
    }


def manifest_bytes(manifest: dict[str, Any]) -> bytes:
    return json.dumps(manifest, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def processed_prefix(tenant: str, doc_id: str, version: int) -> str:
    return f"processed/{tenant}/{doc_id}/v{version}"


def processed_chunks_key(tenant: str, doc_id: str, version: int) -> str:
    return f"{processed_prefix(tenant, doc_id, version)}/chunks.json"


def processed_manifest_key(tenant: str, doc_id: str, version: int) -> str:
    return f"{processed_prefix(tenant, doc_id, version)}/manifest.json"
