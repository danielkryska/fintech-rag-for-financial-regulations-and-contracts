from __future__ import annotations

import asyncio
import json
from typing import Any

from rag.commons.embedding_text import embedding_content_hash
from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.messaging import IncomingMessage
from rag.embedding_worker.business.embedder import EmbeddingService
from rag.embedding_worker.models import CacheEntry, ChunkDocument, ChunkEntry
from rag.embedding_worker.repositories.embedding_cache import (
    EmbeddingCacheRepository,
    cache_key,
)
from rag.embedding_worker.repositories.index_writer_queue import IndexWriterQueueRepository
from rag.embedding_worker.repositories.model_adapter import EmbeddingBatch, ModelAdapter
from rag.embedding_worker.repositories.processed_store import ProcessedChunksRepository
from rag.embedding_worker.uow import EmbeddingUnitOfWork

DOC_ID = "doc-1"
TENANT = "acme"
VERSION = 1
MODEL = "bge-m3"
CHUNKS_KEY = "processed/acme/doc-1/v1/chunks.json"
MANIFEST_KEY = "processed/acme/doc-1/v1/manifest.json"
SECTION_PATH = ("1 Introduction",)
VECTOR = (1.0,) + (0.0,) * 1023


def child_id(index: int) -> str:
    return f"{index:016x}"


def make_chunk_document(  # noqa: PLR0913 - a test document builder
    *,
    doc_id: str = DOC_ID,
    version: int = VERSION,
    tenant: str = TENANT,
    texts: tuple[str, ...] = ("First child text.", "Second child text."),
    cores: tuple[tuple[int, int] | None, ...] | None = None,
    section_path: tuple[str, ...] = SECTION_PATH,
) -> ChunkDocument:
    entries: list[ChunkEntry] = [
        ChunkEntry(
            id=child_id(0),
            is_parent=True,
            section_path=section_path,
            core=None,
            text="The parent section text.",
        )
    ]
    for index, text in enumerate(texts, start=1):
        core = cores[index - 1] if cores is not None else None
        entries.append(
            ChunkEntry(
                id=child_id(index),
                is_parent=False,
                section_path=section_path,
                core=core,
                text=text,
            )
        )
    return ChunkDocument(
        doc_id=doc_id,
        version=version,
        tenant=tenant,
        chunk_count=len(texts),
        chunks=entries,
    )


def make_job(  # noqa: PLR0913 - a test body builder
    *,
    doc_id: str = DOC_ID,
    version: int = VERSION,
    tenant: str = TENANT,
    embedding_model: str = MODEL,
    chunks_key: str = CHUNKS_KEY,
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
        "chunkIds": chunk_ids if chunk_ids is not None else [child_id(1), child_id(2)],
        "batchIndex": batch_index,
        "batchCount": batch_count,
    }


def job_body(**overrides: Any) -> str:
    return json.dumps(make_job(**overrides))


def message(
    body: str,
    *,
    receive_count: int = 1,
    token: str | None = "ingest-token",  # noqa: S107 - a synthetic test token
    message_id: str = "msg-1",
) -> IncomingMessage:
    attributes = {"Authorization": f"Bearer {token}"} if token is not None else {}
    return IncomingMessage(
        message_id=message_id,
        receipt_handle="rh-1",
        body=body,
        attributes=attributes,
        receive_count=receive_count,
    )


class FakeProcessedStore(ProcessedChunksRepository):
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


class FakeCache(EmbeddingCacheRepository):
    def __init__(
        self,
        entries: dict[str, tuple[float, ...]] | None = None,
        *,
        get_error: Exception | None = None,
        put_error: Exception | None = None,
    ) -> None:
        self.entries = dict(entries or {})
        self.get_error = get_error
        self.put_error = put_error
        self.gets: list[tuple[str, str]] = []
        self.puts: list[CacheEntry] = []
        self.trace: list[str] = []
        self.active = 0
        self.max_active = 0

    async def get(self, embedding_model: str, content_hash: str) -> tuple[float, ...] | None:
        self.gets.append((embedding_model, content_hash))
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            await asyncio.sleep(0)
            if self.get_error is not None:
                raise self.get_error
            return self.entries.get(cache_key(embedding_model, content_hash))
        finally:
            self.active -= 1

    async def put(self, entry: CacheEntry) -> None:
        self.trace.append("put")
        if self.put_error is not None:
            raise self.put_error
        self.entries[cache_key(entry.embedding_model, entry.content_hash)] = entry.vector
        self.puts.append(entry)


class FakeModelAdapter(ModelAdapter):
    def __init__(
        self,
        *,
        model_id: str = MODEL,
        vector: tuple[float, ...] = VECTOR,
        error: Exception | None = None,
    ) -> None:
        self._model_id = model_id
        self._vector = vector
        self.error = error
        self.calls: list[tuple[str, ...]] = []

    @property
    def model_id(self) -> str:
        return self._model_id

    async def embed(self, texts: Any) -> EmbeddingBatch:
        self.calls.append(tuple(texts))
        if self.error is not None:
            raise self.error
        return EmbeddingBatch(
            vectors=tuple(self._vector for _ in texts),
            input_tokens=len(texts),
        )


class FakeQueue(IndexWriterQueueRepository):
    def __init__(self, *, send_error: Exception | None = None) -> None:
        self.messages: list[Any] = []
        self.send_error = send_error
        self.trace: list[str] = []

    async def send(self, message: Any) -> None:
        self.trace.append("send")
        if self.send_error is not None:
            raise self.send_error
        self.messages.append(message)


def expected_hash(
    text: str,
    core: tuple[int, int] | None = None,
    section_path: tuple[str, ...] = SECTION_PATH,
) -> str:
    return embedding_content_hash(section_path, text, core)


def make_service(
    processed: FakeProcessedStore,
    cache: FakeCache,
    adapter: FakeModelAdapter,
    queue: FakeQueue,
    *,
    cost_per_1k_tokens: float = 0.0,
) -> EmbeddingService:
    return EmbeddingService(
        processed,
        cache,
        adapter,
        lambda: EmbeddingUnitOfWork(cache, queue),
        cost_per_1k_tokens=cost_per_1k_tokens,
    )
