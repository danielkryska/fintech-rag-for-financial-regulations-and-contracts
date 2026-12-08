from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from typing import Any

from rag.commons.embedding_text import embedding_content_hash
from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.messaging import IncomingMessage
from rag.contracts.dtos import Manifest
from rag.index_writer.business.writer import IndexWriterService
from rag.index_writer.models import ChunkDocument, ChunkEntry, ChunkStoreItem, DocumentMetadata
from rag.index_writer.repositories.chunk_store import ChunkStoreRepository
from rag.index_writer.repositories.chunks import ProcessedChunksRepository
from rag.index_writer.repositories.documents import IndexingDocumentsRepository
from rag.index_writer.repositories.embedding_cache import (
    EmbeddingVectorCacheRepository,
    cache_key,
)
from rag.index_writer.repositories.manifest import ManifestRepository
from rag.index_writer.repositories.opensearch import BulkResult, OpenSearchRepository
from rag.index_writer.uow import IndexWriterUnitOfWork

DOC_ID = "doc-1"
TENANT = "acme"
VERSION = 1
MODEL = "bge-m3"
CHUNKS_KEY = "processed/acme/doc-1/v1/chunks.json"
MANIFEST_KEY = "processed/acme/doc-1/v1/manifest.json"
SECTION_PATH = ("1 Introduction", "1.1 Scope")
ACL_GROUPS = ["/acme/geneva", "/acme/risk"]
DOC_CLASS = "regulated"
VECTOR = (0.5,) * 1024
PARENT_ID = "ffffffffffffffff"
FIXED_NOW = datetime(2026, 12, 7, 10, 0, tzinfo=UTC)


def child_id(index: int) -> str:
    return f"{index:016x}"


def make_chunk_document(  # noqa: PLR0913 - a test document builder
    *,
    doc_id: str = DOC_ID,
    version: int = VERSION,
    tenant: str = TENANT,
    texts: tuple[str, ...] = ("First child text.", "Second child text."),
    cores: tuple[tuple[int, int] | None, ...] | None = None,
    entity_ids: tuple[str, ...] = ("entity-1",),
) -> ChunkDocument:
    entries: list[ChunkEntry] = [
        ChunkEntry(
            id=PARENT_ID,
            is_parent=True,
            section_path=SECTION_PATH,
            core=None,
            text="The parent section text.",
            part=0,
            part_count=len(texts),
            page_start=1,
            page_end=2,
            entity_ids=(),
        )
    ]
    for index, text in enumerate(texts, start=1):
        entries.append(
            ChunkEntry(
                id=child_id(index),
                is_parent=False,
                section_path=SECTION_PATH,
                core=cores[index - 1] if cores is not None else None,
                text=text,
                parent_id=PARENT_ID,
                prev_id=child_id(index - 1) if index > 1 else None,
                next_id=child_id(index + 1) if index < len(texts) else None,
                page_start=1,
                page_end=2,
                entity_ids=entity_ids,
                part=index,
                part_count=len(texts),
            )
        )
    return ChunkDocument(
        doc_id=doc_id,
        version=version,
        tenant=tenant,
        chunk_count=len(texts),
        chunks=entries,
    )


def make_manifest(  # noqa: PLR0913 - a test manifest builder
    document: ChunkDocument | None = None,
    *,
    doc_id: str = DOC_ID,
    version: int = VERSION,
    tenant: str = TENANT,
    acl_groups: list[str] | None = None,
    doc_class: str = DOC_CLASS,
) -> Manifest:
    source = document or make_chunk_document(doc_id=doc_id, version=version, tenant=tenant)
    children = [chunk for chunk in source.chunks if not chunk.is_parent]
    return Manifest(
        docId=source.doc_id,
        version=source.version,
        tenant=source.tenant,
        aclGroups=acl_groups if acl_groups is not None else ACL_GROUPS,
        docClass=doc_class,
        chunkCount=len(children),
        contentHashes={
            chunk.id: embedding_content_hash(chunk.section_path, chunk.text, chunk.core)
            for chunk in children
        },
    )


def manifest_for(document: ChunkDocument) -> Manifest:
    return make_manifest(document)


def make_job(  # noqa: PLR0913 - a test body builder
    *,
    doc_id: str = DOC_ID,
    version: int = VERSION,
    tenant: str = TENANT,
    embedding_model: str = MODEL,
    chunks_key: str = CHUNKS_KEY,
    manifest_key: str = MANIFEST_KEY,
    chunk_ids: list[str] | None = None,
    batch_index: int = 1,
    batch_count: int = 1,
) -> dict[str, Any]:
    return {
        "docId": doc_id,
        "version": version,
        "tenant": tenant,
        "embeddingModel": embedding_model,
        "chunksKey": chunks_key,
        "manifestKey": manifest_key,
        "chunkIds": chunk_ids if chunk_ids is not None else [child_id(1), child_id(2)],
        "batchIndex": batch_index,
        "batchCount": batch_count,
    }


def job_body(**overrides: Any) -> str:
    return json.dumps(make_job(**overrides))


def message(body: str, *, receive_count: int = 1) -> IncomingMessage:
    return IncomingMessage(
        message_id="msg-1",
        receipt_handle="rh-1",
        body=body,
        attributes={"Authorization": "Bearer ingest-token"},
        receive_count=receive_count,
    )


class FakeManifestRepository(ManifestRepository):
    def __init__(
        self,
        manifests: dict[str, Manifest] | None = None,
        *,
        error: Exception | None = None,
    ) -> None:
        self.manifests = dict(manifests or {})
        self.error = error
        self.reads: list[str] = []

    async def get(self, manifest_key: str) -> Manifest:
        self.reads.append(manifest_key)
        if self.error is not None:
            raise self.error
        manifest = self.manifests.get(manifest_key)
        if manifest is None:
            raise PermanentError(ErrorCode.NOT_FOUND, "missing")
        return manifest


class FakeProcessedChunksRepository(ProcessedChunksRepository):
    def __init__(
        self,
        documents: dict[str, ChunkDocument] | None = None,
        *,
        error: Exception | None = None,
    ) -> None:
        self.documents = dict(documents or {})
        self.error = error
        self.reads: list[str] = []

    async def get_chunks(self, chunks_key: str) -> ChunkDocument:
        self.reads.append(chunks_key)
        if self.error is not None:
            raise self.error
        document = self.documents.get(chunks_key)
        if document is None:
            raise PermanentError(ErrorCode.NOT_FOUND, "missing")
        return document


class FakeEmbeddingCache(EmbeddingVectorCacheRepository):
    def __init__(
        self,
        vectors: dict[str, tuple[float, ...]] | None = None,
        *,
        error: Exception | None = None,
    ) -> None:
        self.vectors = dict(vectors or {})
        self.error = error
        self.gets: list[tuple[str, str]] = []
        self.active = 0
        self.max_active = 0

    async def get(self, embedding_model: str, content_hash: str) -> tuple[float, ...] | None:
        self.gets.append((embedding_model, content_hash))
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            await asyncio.sleep(0)
            if self.error is not None:
                raise self.error
            return self.vectors.get(cache_key(embedding_model, content_hash))
        finally:
            self.active -= 1


def cache_with(document: ChunkDocument, manifest: Manifest) -> FakeEmbeddingCache:
    vectors: dict[str, tuple[float, ...]] = {}
    for chunk in document.chunks:
        content_hash = manifest.contentHashes.get(chunk.id)
        if content_hash is not None:
            vectors[cache_key(MODEL, content_hash)] = VECTOR
    return FakeEmbeddingCache(vectors)


class FakeChunkStore(ChunkStoreRepository):
    def __init__(
        self,
        *,
        unprocessed: int = 0,
        delete_unprocessed: int = 0,
        error: Exception | None = None,
    ) -> None:
        self.unprocessed = unprocessed
        self.delete_unprocessed = delete_unprocessed
        self.error = error
        self.items: list[ChunkStoreItem] = []
        self.put_calls: list[list[ChunkStoreItem]] = []
        self.cleanup_calls: list[tuple[str, int]] = []

    async def put_items(self, items: Any) -> int:
        if self.error is not None:
            raise self.error
        self.put_calls.append(list(items))
        self.items.extend(items)
        return self.unprocessed

    async def delete_old_versions(self, doc_id: str, version: int) -> int:
        if self.error is not None:
            raise self.error
        self.cleanup_calls.append((doc_id, version))
        return self.delete_unprocessed


DEFAULT_METADATA = DocumentMetadata(
    doc_id=DOC_ID,
    version=VERSION,
    tenant=TENANT,
    acl_groups=tuple(ACL_GROUPS),
    doc_class=DOC_CLASS,
    archived=False,
)


class FakeDocuments(IndexingDocumentsRepository):
    def __init__(
        self,
        *,
        result: bool = True,
        error: Exception | None = None,
        metadata: DocumentMetadata | None = DEFAULT_METADATA,
        get_error: Exception | None = None,
    ) -> None:
        self.result = result
        self.error = error
        self.metadata = metadata
        self.get_error = get_error
        self.calls: list[tuple[str, int, datetime]] = []
        self.reads: list[tuple[str, int]] = []

    async def get(self, doc_id: str, version: int) -> DocumentMetadata | None:
        self.reads.append((doc_id, version))
        if self.get_error is not None:
            raise self.get_error
        return self.metadata

    async def mark_indexed(self, doc_id: str, version: int, *, at: datetime) -> bool:
        if self.error is not None:
            raise self.error
        self.calls.append((doc_id, version, at))
        return self.result


class FakeOpenSearch(OpenSearchRepository):
    def __init__(
        self,
        *,
        errors: int = 0,
        delete_error: Exception | None = None,
    ) -> None:
        self.errors = errors
        self.delete_error = delete_error
        self.bulk_calls: list[tuple[list[Any], bool]] = []
        self.delete_calls: list[tuple[str, int]] = []

    async def bulk_index(self, actions: Any, *, wait_for_last: bool) -> BulkResult:
        self.bulk_calls.append((list(actions), wait_for_last))
        return BulkResult(indexed=len(actions), errors=self.errors)

    async def delete_old_versions(self, *, doc_id: str, version: int) -> int:
        if self.delete_error is not None:
            raise self.delete_error
        self.delete_calls.append((doc_id, version))
        return 0


def make_service(  # noqa: PLR0913, PLR0917 - one fake per repository
    manifest: FakeManifestRepository,
    processed: FakeProcessedChunksRepository,
    cache: FakeEmbeddingCache,
    chunk_store: FakeChunkStore,
    opensearch: FakeOpenSearch,
    documents: FakeDocuments,
) -> IndexWriterService:
    return IndexWriterService(
        manifest,
        processed,
        cache,
        documents,
        lambda: IndexWriterUnitOfWork(chunk_store, opensearch, documents),
        clock=lambda: FIXED_NOW,
    )
