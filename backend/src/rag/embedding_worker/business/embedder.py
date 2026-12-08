from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from collections.abc import Callable

from rag.commons.embedding_text import embedding_content_hash, embedding_text
from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.messaging import IncomingMessage, OutgoingMessage, message_attributes
from rag.contracts.dtos import EmbedJob, IndexWriteJob
from rag.embedding_worker.metrics import EmbeddingRun, record_failure, record_run
from rag.embedding_worker.models import CacheEntry, ChunkDocument, ChunkEntry
from rag.embedding_worker.repositories.embedding_cache import EmbeddingCacheRepository
from rag.embedding_worker.repositories.index_writer_queue import INDEX_WRITER_QUEUE
from rag.embedding_worker.repositories.model_adapter import ModelAdapter
from rag.embedding_worker.repositories.processed_store import ProcessedChunksRepository
from rag.embedding_worker.uow import EmbeddingUnitOfWork

logger = logging.getLogger(__name__)

EMBED_BATCH_SIZE = 16
CACHE_READ_CONCURRENCY = 8
_CHUNKS_SUFFIX = "/chunks.json"
_MANIFEST_SUFFIX = "/manifest.json"
UnitOfWorkFactory = Callable[[], EmbeddingUnitOfWork]


def manifest_key_for(chunks_key: str) -> str:
    if not chunks_key.endswith(_CHUNKS_SUFFIX):
        raise PermanentError(
            ErrorCode.VALIDATION_FAILED,
            "the chunks key is not a chunks path",
        )
    return f"{chunks_key.removesuffix(_CHUNKS_SUFFIX)}{_MANIFEST_SUFFIX}"


class EmbeddingService:
    def __init__(
        self,
        processed: ProcessedChunksRepository,
        cache: EmbeddingCacheRepository,
        adapter: ModelAdapter,
        unit_of_work_factory: UnitOfWorkFactory,
        *,
        cost_per_1k_tokens: float = 0.0,
    ) -> None:
        self._processed = processed
        self._cache = cache
        self._adapter = adapter
        self._unit_of_work_factory = unit_of_work_factory
        self._cost_per_1k_tokens = cost_per_1k_tokens

    async def handle_message(self, message: IncomingMessage) -> None:
        job = message.parse_body(EmbedJob)
        self._validate_job(job)
        unit_of_work = self._unit_of_work_factory()
        started = time.monotonic()
        try:
            run = await self._process(job, message, unit_of_work)
            await unit_of_work.commit()
        except BaseException:
            await unit_of_work.rollback()
            record_failure()
            raise
        latency_ms = (time.monotonic() - started) * 1000.0
        record_run(run, latency_ms)
        logger.info(
            "embedding_worker chunks=%d cache_hits=%d cache_misses=%d model_calls=%d "
            "input_tokens=%d cost=%.6f latency_ms=%.2f",
            run.cache_hits + run.cache_misses,
            run.cache_hits,
            run.cache_misses,
            run.model_calls,
            run.input_tokens,
            run.cost,
            latency_ms,
        )

    def _validate_job(self, job: EmbedJob) -> None:
        if job.batchIndex > job.batchCount:
            raise PermanentError(
                ErrorCode.VALIDATION_FAILED,
                "the batch index exceeds the batch count",
            )
        if job.embeddingModel != self._adapter.model_id:
            raise PermanentError(
                ErrorCode.CONFIGURATION,
                "the job model does not match the configured adapter",
            )

    async def _process(
        self,
        job: EmbedJob,
        message: IncomingMessage,
        unit_of_work: EmbeddingUnitOfWork,
    ) -> EmbeddingRun:
        manifest_key = manifest_key_for(job.chunksKey)
        document = await self._processed.get_chunks(job.chunksKey)
        selected = _select_chunks(job, document)

        hashes = [
            embedding_content_hash(chunk.section_path, chunk.text, chunk.core) for chunk in selected
        ]
        semaphore = asyncio.Semaphore(CACHE_READ_CONCURRENCY)

        async def read_cached(content_hash: str) -> tuple[float, ...] | None:
            async with semaphore:
                return await self._cache.get(job.embeddingModel, content_hash)

        cached = await asyncio.gather(*(read_cached(content_hash) for content_hash in hashes))

        misses: dict[str, str] = {}
        run = EmbeddingRun()
        for chunk, content_hash, vector in zip(selected, hashes, cached, strict=True):
            if vector is not None:
                run.cache_hits += 1
                continue
            run.cache_misses += 1
            misses.setdefault(
                content_hash,
                embedding_text(chunk.section_path, chunk.text, chunk.core),
            )

        miss_items = list(misses.items())
        for start in range(0, len(miss_items), EMBED_BATCH_SIZE):
            batch = miss_items[start : start + EMBED_BATCH_SIZE]
            result = await self._adapter.embed([text for _, text in batch])
            if len(result.vectors) != len(batch):
                raise TransientError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE,
                    "the embedding model returned an inconsistent batch",
                )
            run.model_calls += 1
            run.input_tokens += result.input_tokens
            for (content_hash, _), vector in zip(batch, result.vectors, strict=True):
                unit_of_work.stage_cache(
                    CacheEntry(
                        embedding_model=job.embeddingModel,
                        content_hash=content_hash,
                        vector=vector,
                    )
                )

        run.cost = run.input_tokens / 1000.0 * self._cost_per_1k_tokens
        unit_of_work.add_message(
            OutgoingMessage(
                queue=INDEX_WRITER_QUEUE,
                body=IndexWriteJob(
                    docId=job.docId,
                    version=job.version,
                    tenant=job.tenant,
                    embeddingModel=job.embeddingModel,
                    chunksKey=job.chunksKey,
                    manifestKey=manifest_key,
                    chunkIds=list(job.chunkIds),
                    batchIndex=job.batchIndex,
                    batchCount=job.batchCount,
                ),
                group_id=job.docId,
                dedup_id=(
                    f"{job.docId}:v{job.version}:batch{job.batchIndex}:{_delivery_tag(message)}"
                ),
                attributes=message_attributes(message.bearer_token),
            )
        )
        return run


def _delivery_tag(message: IncomingMessage) -> str:
    # A re-index of the same version is a new delivery; the message id keeps
    # its index-write job out of the first ingestion's deduplication window.
    digest = hashlib.sha256(message.message_id.encode()).hexdigest()[:12]
    return f"m{digest}:a{message.receive_count}"


def _select_chunks(job: EmbedJob, document: ChunkDocument) -> list[ChunkEntry]:
    if (document.doc_id, document.version, document.tenant) != (
        job.docId,
        job.version,
        job.tenant,
    ):
        raise PermanentError(
            ErrorCode.VALIDATION_FAILED,
            "the chunk document does not match the job",
        )
    children = {chunk.id: chunk for chunk in document.chunks if not chunk.is_parent}
    selected: list[ChunkEntry] = []
    seen: set[str] = set()
    for chunk_id in job.chunkIds:
        if chunk_id in seen:
            raise PermanentError(
                ErrorCode.VALIDATION_FAILED,
                "the job repeats a chunk id",
            )
        chunk = children.get(chunk_id)
        if chunk is None:
            raise PermanentError(
                ErrorCode.VALIDATION_FAILED,
                "the job requests a chunk that is not a child chunk",
            )
        seen.add(chunk_id)
        selected.append(chunk)
    return selected
