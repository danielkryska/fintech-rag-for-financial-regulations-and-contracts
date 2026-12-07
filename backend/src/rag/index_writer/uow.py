from __future__ import annotations

from datetime import datetime

from rag.commons.errors import ErrorCode, TransientError
from rag.commons.uow import UnitOfWork
from rag.index_writer.models import (
    ChunkStoreItem,
    CleanupRequest,
    IndexAction,
    IndexedRequest,
)
from rag.index_writer.repositories.chunk_store import ChunkStoreRepository
from rag.index_writer.repositories.documents import IndexingDocumentsRepository
from rag.index_writer.repositories.opensearch import OpenSearchRepository


class IndexWriterUnitOfWork(UnitOfWork):
    def __init__(
        self,
        chunks: ChunkStoreRepository,
        opensearch: OpenSearchRepository,
        documents: IndexingDocumentsRepository,
    ) -> None:
        super().__init__()
        self._chunks = chunks
        self._opensearch = opensearch
        self._documents = documents
        self._chunk_items: list[ChunkStoreItem] = []
        self._index_actions: list[IndexAction] = []
        self._wait_for_last = False
        self._cleanup: CleanupRequest | None = None
        self._indexed: IndexedRequest | None = None
        self._marked_indexed = False

    @property
    def indexed(self) -> bool:
        return self._marked_indexed

    def stage_chunk_items(self, items: list[ChunkStoreItem]) -> None:
        self._chunk_items.extend(items)

    def stage_index_actions(self, actions: list[IndexAction], *, wait_for_last: bool) -> None:
        self._index_actions.extend(actions)
        self._wait_for_last = self._wait_for_last or wait_for_last

    def stage_cleanup(self, doc_id: str, version: int) -> None:
        self._cleanup = CleanupRequest(doc_id=doc_id, version=version)

    def stage_indexed(self, doc_id: str, version: int, *, at: datetime) -> None:
        self._indexed = IndexedRequest(doc_id=doc_id, version=version, at=at)

    async def _commit(self) -> None:
        if self._chunk_items:
            unprocessed = await self._chunks.put_items(self._chunk_items)
            if unprocessed:
                raise TransientError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE,
                    "the chunk store left items unprocessed",
                )
        if self._index_actions:
            result = await self._opensearch.bulk_index(
                self._index_actions,
                wait_for_last=self._wait_for_last,
            )
            if result.errors:
                raise TransientError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE,
                    "the chunks index reported item errors",
                )
        if self._cleanup is not None:
            await self._opensearch.delete_old_versions(
                doc_id=self._cleanup.doc_id,
                version=self._cleanup.version,
            )
            unprocessed = await self._chunks.delete_old_versions(
                self._cleanup.doc_id,
                self._cleanup.version,
            )
            if unprocessed:
                raise TransientError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE,
                    "the chunk store left old-version deletes unprocessed",
                )
        if self._indexed is not None:
            self._marked_indexed = await self._documents.mark_indexed(
                self._indexed.doc_id,
                self._indexed.version,
                at=self._indexed.at,
            )
