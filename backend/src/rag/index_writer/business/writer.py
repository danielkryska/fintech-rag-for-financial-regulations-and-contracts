"""The index writer service: one IndexWriteJob per message.

The writer validates the job against the manifest and the chunk document,
reads each child's cached vector, stages the chunk items and index actions, and
lets the unit of work commit them. The last batch also refreshes, cleans old
versions, and sets INDEXED only when every write was clean.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime

from rag.commons.errors import AppError, ErrorCode, PermanentError, TransientError
from rag.commons.messaging import IncomingMessage
from rag.contracts.dtos import IndexWriteJob, Manifest
from rag.index_writer.business.index_document import build_index_document
from rag.index_writer.metrics import (
    IndexWriterRun,
    record_document_failed,
    record_document_indexed,
    record_failure,
    record_run,
)
from rag.index_writer.models import (
    ChunkDocument,
    ChunkEntry,
    ChunkStoreItem,
    DocumentMetadata,
    IndexAction,
)
from rag.index_writer.repositories.chunks import ProcessedChunksRepository
from rag.index_writer.repositories.documents import IndexingDocumentsRepository
from rag.index_writer.repositories.embedding_cache import EmbeddingVectorCacheRepository
from rag.index_writer.repositories.manifest import ManifestRepository
from rag.index_writer.uow import IndexWriterUnitOfWork

logger = logging.getLogger(__name__)

_CHUNKS_SUFFIX = "/chunks.json"
_MANIFEST_SUFFIX = "/manifest.json"
CACHE_READ_CONCURRENCY = 8
UnitOfWorkFactory = Callable[[], IndexWriterUnitOfWork]


def _utcnow() -> datetime:
    return datetime.now(UTC)


def manifest_key_for(chunks_key: str) -> str:
    if not chunks_key.endswith(_CHUNKS_SUFFIX):
        raise PermanentError(
            ErrorCode.VALIDATION_FAILED,
            "the chunks key is not a chunks path",
        )
    return f"{chunks_key.removesuffix(_CHUNKS_SUFFIX)}{_MANIFEST_SUFFIX}"


class IndexWriterService:
    def __init__(  # noqa: PLR0913 - one repository per data source
        self,
        manifest: ManifestRepository,
        processed: ProcessedChunksRepository,
        cache: EmbeddingVectorCacheRepository,
        documents: IndexingDocumentsRepository,
        unit_of_work_factory: UnitOfWorkFactory,
        *,
        clock: Callable[[], datetime] = _utcnow,
    ) -> None:
        self._manifest = manifest
        self._processed = processed
        self._cache = cache
        self._documents = documents
        self._unit_of_work_factory = unit_of_work_factory
        self._clock = clock

    async def handle_message(self, message: IncomingMessage) -> None:
        job = message.parse_body(IndexWriteJob)
        self._validate_job(job)
        unit_of_work = self._unit_of_work_factory()
        started = time.monotonic()
        try:
            run = await self._process(job, unit_of_work)
            await unit_of_work.commit()
        except BaseException as exc:
            await unit_of_work.rollback()
            record_failure()
            if isinstance(exc, AppError) and exc.is_permanent:
                record_document_failed()
            raise
        latency_ms = (time.monotonic() - started) * 1000.0
        record_run(run, latency_ms)
        if run.is_last:
            if unit_of_work.indexed:
                record_document_indexed()
            else:
                logger.info("index_writer outcome=skipped")
        logger.info(
            "index_writer children=%d parents=%d actions=%d last_batch=%s latency_ms=%.2f",
            run.children,
            run.parents,
            run.actions,
            run.is_last,
            latency_ms,
        )

    def _validate_job(self, job: IndexWriteJob) -> None:
        if job.batchIndex > job.batchCount:
            raise PermanentError(
                ErrorCode.VALIDATION_FAILED,
                "the batch index exceeds the batch count",
            )
        if manifest_key_for(job.chunksKey) != job.manifestKey:
            raise PermanentError(
                ErrorCode.VALIDATION_FAILED,
                "the manifest key does not share the chunk key prefix",
            )

    async def _process(
        self,
        job: IndexWriteJob,
        unit_of_work: IndexWriterUnitOfWork,
    ) -> IndexWriterRun:
        manifest = await self._manifest.get(job.manifestKey)
        _validate_manifest(job, manifest)
        metadata = await self._documents.get(job.docId, job.version)
        if metadata is None:
            raise PermanentError(ErrorCode.NOT_FOUND, "the document record does not exist")
        _validate_document(job, metadata)

        document = await self._processed.get_chunks(job.chunksKey)
        selected = _select_chunks(job, document)
        parents = _select_parents(selected, document)

        hashes = [_content_hash(manifest, child) for child in selected]
        semaphore = asyncio.Semaphore(CACHE_READ_CONCURRENCY)

        async def read_cached(content_hash: str) -> tuple[float, ...] | None:
            async with semaphore:
                return await self._cache.get(job.embeddingModel, content_hash)

        cached = await asyncio.gather(*(read_cached(content_hash) for content_hash in hashes))
        vectors: list[tuple[float, ...]] = []
        for content_hash, vector in zip(hashes, cached, strict=True):
            if vector is None:
                raise TransientError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE,
                    f"the cached vector is missing for content hash {content_hash}",
                )
            vectors.append(vector)

        run = IndexWriterRun(
            children=len(selected),
            parents=len(parents),
            is_last=job.batchIndex == job.batchCount,
        )
        chunk_items: list[ChunkStoreItem] = []
        actions: list[IndexAction] = []
        for child, content_hash, vector in zip(selected, hashes, vectors, strict=True):
            item = _store_item(child, job, metadata.acl_groups, metadata.doc_class, content_hash)
            chunk_items.append(item)
            run.chunk_bytes += len(child.text.encode("utf-8"))
            action = IndexAction(
                chunk_id=child.id,
                document=build_index_document(
                    chunk_id=child.id,
                    doc_id=job.docId,
                    doc_version=job.version,
                    tenant=job.tenant,
                    acl_groups=metadata.acl_groups,
                    doc_class=metadata.doc_class,
                    section_path=child.section_path,
                    parent_id=child.parent_id,
                    page_start=child.page_start,
                    page_end=child.page_end,
                    entity_ids=child.entity_ids,
                    content_hash=content_hash,
                    embedding_model=job.embeddingModel,
                    text=child.text,
                    vector=vector,
                ),
            )
            actions.append(action)
            run.action_bytes += len(child.text.encode("utf-8"))
        for parent in parents:
            chunk_items.append(
                _store_item(parent, job, metadata.acl_groups, metadata.doc_class, None)
            )
            run.chunk_bytes += len(parent.text.encode("utf-8"))

        run.actions = len(actions)
        unit_of_work.stage_chunk_items(chunk_items)
        unit_of_work.stage_index_actions(actions, wait_for_last=run.is_last)
        if run.is_last:
            unit_of_work.stage_cleanup(job.docId, job.version)
            unit_of_work.stage_indexed(job.docId, job.version, at=self._clock())
        return run


def _validate_manifest(job: IndexWriteJob, manifest: Manifest) -> None:
    if (manifest.docId, manifest.version, manifest.tenant) != (
        job.docId,
        job.version,
        job.tenant,
    ):
        raise PermanentError(
            ErrorCode.VALIDATION_FAILED,
            "the manifest does not match the job",
        )


def _validate_document(job: IndexWriteJob, metadata: DocumentMetadata) -> None:
    if (metadata.doc_id, metadata.version, metadata.tenant) != (
        job.docId,
        job.version,
        job.tenant,
    ):
        raise PermanentError(
            ErrorCode.VALIDATION_FAILED,
            "the document record does not match the job",
        )
    if metadata.archived:
        raise PermanentError(
            ErrorCode.CONFLICT,
            "the document was archived before its entries were written",
        )


def _select_chunks(job: IndexWriteJob, document: ChunkDocument) -> list[ChunkEntry]:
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


def _select_parents(
    selected: list[ChunkEntry],
    document: ChunkDocument,
) -> list[ChunkEntry]:
    parents = {chunk.id: chunk for chunk in document.chunks if chunk.is_parent}
    result: dict[str, ChunkEntry] = {}
    for child in selected:
        if child.parent_id is None:
            continue
        parent = parents.get(child.parent_id)
        if parent is None:
            raise PermanentError(
                ErrorCode.VALIDATION_FAILED,
                "a requested child has no parent chunk",
            )
        result[parent.id] = parent
    return list(result.values())


def _content_hash(manifest: Manifest, child: ChunkEntry) -> str:
    content_hash = manifest.contentHashes.get(child.id)
    if content_hash is None:
        raise PermanentError(
            ErrorCode.VALIDATION_FAILED,
            "the manifest has no content hash for a requested chunk",
        )
    return content_hash


def _store_item(
    entry: ChunkEntry,
    job: IndexWriteJob,
    acl_groups: tuple[str, ...],
    doc_class: str,
    content_hash: str | None,
) -> ChunkStoreItem:
    return ChunkStoreItem(
        chunk_id=entry.id,
        doc_id=job.docId,
        version=job.version,
        tenant=job.tenant,
        is_parent=entry.is_parent,
        text=entry.text,
        section_path=entry.section_path or (),
        parent_id=entry.parent_id,
        prev_id=entry.prev_id,
        next_id=entry.next_id,
        page_start=entry.page_start,
        page_end=entry.page_end,
        core=entry.core,
        part=entry.part,
        part_count=entry.part_count,
        entity_ids=entry.entity_ids,
        content_hash=content_hash,
        acl_groups=acl_groups,
        doc_class=doc_class,
    )
