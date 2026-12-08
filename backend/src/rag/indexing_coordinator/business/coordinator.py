from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterable
from datetime import UTC, datetime

from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.messaging import IncomingMessage, OutgoingMessage, message_attributes
from rag.contracts.dtos import DocumentStatus, EmbedJob, FileProcessedEvent, Manifest
from rag.indexing_coordinator.messages import parse_file_processed_event
from rag.indexing_coordinator.models import DocumentInfo
from rag.indexing_coordinator.repositories.documents import IndexingDocumentsRepository
from rag.indexing_coordinator.repositories.embedding_queue import EMBEDDING_QUEUE
from rag.indexing_coordinator.repositories.processed_store import ProcessedStoreRepository
from rag.indexing_coordinator.uow import IndexingCoordinatorUnitOfWork

BATCH_SIZE = 64
Clock = Callable[[], datetime]
UnitOfWorkFactory = Callable[[], IndexingCoordinatorUnitOfWork]

_MANIFEST_SUFFIX = "/manifest.json"
_CHUNKS_SUFFIX = "/chunks.json"


def _utcnow() -> datetime:
    return datetime.now(UTC)


def chunks_key_for(manifest_key: str) -> str:
    if not manifest_key.endswith(_MANIFEST_SUFFIX):
        raise PermanentError(
            ErrorCode.VALIDATION_FAILED,
            "the manifest key is not a manifest path",
        )
    return f"{manifest_key.removesuffix(_MANIFEST_SUFFIX)}{_CHUNKS_SUFFIX}"


def plan_batches(chunk_ids: Iterable[str]) -> list[list[str]]:
    ordered = sorted(chunk_ids)
    return [ordered[start : start + BATCH_SIZE] for start in range(0, len(ordered), BATCH_SIZE)]


def _delivery_tag(message: IncomingMessage) -> str:
    # The message id separates a new re-index event from the first ingestion;
    # receive_count alone collides inside the FIFO deduplication window. The
    # digest keeps the deduplication id inside the 128-character limit.
    digest = hashlib.sha256(message.message_id.encode()).hexdigest()[:12]
    return f"m{digest}:a{message.receive_count}"


class IndexingCoordinatorService:
    def __init__(
        self,
        processed: ProcessedStoreRepository,
        documents: IndexingDocumentsRepository,
        unit_of_work_factory: UnitOfWorkFactory,
        *,
        embedding_model: str,
        clock: Clock = _utcnow,
    ) -> None:
        self._processed = processed
        self._documents = documents
        self._unit_of_work_factory = unit_of_work_factory
        self._embedding_model = embedding_model
        self._clock = clock

    async def handle_message(self, message: IncomingMessage) -> None:
        event = parse_file_processed_event(message.body)
        unit_of_work = self._unit_of_work_factory()
        try:
            await self._process(event, message, unit_of_work)
            await unit_of_work.commit()
        except BaseException:
            await unit_of_work.rollback()
            raise

    async def _process(
        self,
        event: FileProcessedEvent,
        message: IncomingMessage,
        unit_of_work: IndexingCoordinatorUnitOfWork,
    ) -> None:
        manifest = await self._processed.get_manifest(event.manifestKey)
        self._validate_manifest(event, manifest)
        chunks_key = chunks_key_for(event.manifestKey)

        document = await self._documents.get(event.docId, event.version)
        if document is None:
            raise PermanentError(ErrorCode.NOT_FOUND, "the document record does not exist")
        if not self._is_indexable(document, event):
            return

        now = self._clock()
        if document.status is DocumentStatus.PROCESSED:
            if manifest.chunkCount == 0:
                unit_of_work.stage_indexed(document, at=now)
                return
            unit_of_work.stage_indexing(document, at=now)
        elif document.status is not DocumentStatus.INDEXING:
            raise PermanentError(
                ErrorCode.VALIDATION_FAILED,
                "the document is not ready for indexing",
            )

        # INDEXING is either this attempt's own write or an earlier redelivery;
        # both re-plan the same deterministic batches.
        if manifest.chunkCount == 0:
            unit_of_work.stage_indexed(document, at=now)
            return

        batches = plan_batches(manifest.contentHashes)
        for batch_index, chunk_ids in enumerate(batches, start=1):
            unit_of_work.add_message(
                OutgoingMessage(
                    queue=EMBEDDING_QUEUE,
                    body=EmbedJob(
                        docId=event.docId,
                        version=event.version,
                        tenant=event.tenant,
                        embeddingModel=self._embedding_model,
                        chunksKey=chunks_key,
                        chunkIds=chunk_ids,
                        batchIndex=batch_index,
                        batchCount=len(batches),
                    ),
                    group_id=event.docId,
                    dedup_id=(
                        f"{event.docId}:v{event.version}:batch{batch_index}"
                        f":{_delivery_tag(message)}"
                    ),
                    attributes=message_attributes(message.bearer_token),
                )
            )

    @staticmethod
    def _is_indexable(document: DocumentInfo, event: FileProcessedEvent) -> bool:
        if document.archived or document.status is DocumentStatus.QUARANTINED:
            return False
        if document.tenant != event.tenant or document.version != event.version:
            return False
        return document.status is not DocumentStatus.INDEXED

    @staticmethod
    def _validate_manifest(event: FileProcessedEvent, manifest: Manifest) -> None:
        if (manifest.docId, manifest.version, manifest.tenant) != (
            event.docId,
            event.version,
            event.tenant,
        ):
            raise PermanentError(
                ErrorCode.VALIDATION_FAILED,
                "the manifest does not match the event",
            )
        if event.chunkCount != manifest.chunkCount:
            raise PermanentError(
                ErrorCode.VALIDATION_FAILED,
                "the manifest does not match the event chunk count",
            )
        if manifest.chunkCount != len(manifest.contentHashes):
            raise PermanentError(
                ErrorCode.VALIDATION_FAILED,
                "the manifest chunk count is inconsistent",
            )
