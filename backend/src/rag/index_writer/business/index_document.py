from __future__ import annotations

from collections.abc import Sequence
from typing import Any


def title_for(section_path: Sequence[str] | None) -> str:
    return section_path[-1] if section_path else ""


def build_index_document(  # noqa: PLR0913 - one field per index document
    *,
    chunk_id: str,
    doc_id: str,
    doc_version: int,
    tenant: str,
    acl_groups: Sequence[str],
    doc_class: str,
    section_path: Sequence[str] | None,
    parent_id: str | None,
    page_start: int,
    page_end: int,
    entity_ids: Sequence[str],
    content_hash: str,
    embedding_model: str,
    text: str,
    vector: Sequence[float],
) -> dict[str, Any]:
    return {
        "chunkId": chunk_id,
        "parentId": parent_id,
        "docId": doc_id,
        "docVersion": doc_version,
        "tenant": tenant,
        "aclGroups": list(acl_groups),
        "docClass": doc_class,
        "sectionPath": list(section_path or ()),
        "title": title_for(section_path),
        "pageStart": page_start,
        "pageEnd": page_end,
        "entityIds": list(entity_ids),
        "contentHash": content_hash,
        "embeddingModel": embedding_model,
        "text": text,
        "embedding": list(vector),
    }
