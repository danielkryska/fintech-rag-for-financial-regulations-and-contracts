"""Business logic: return one redacted passage to the entitled caller.

The service resolves the caller's entitlements at query time, then returns the
chunk only when its tenant matches and the caller's ACL groups and document
class allow it. A missing chunk or any mismatch is a 404, so the route never
reveals whether another tenant's chunk exists.
"""

from __future__ import annotations

from rag.bff.models import ChunkRecord
from rag.bff.repositories.chunks import ChunksRepository
from rag.commons.auth import Entitlements
from rag.commons.errors import ErrorCode, PermanentError
from rag.contracts.dtos import ChunkPassage
from rag.file_service.business.entitlement import EntitlementResolver, require_entitled_groups

_ALLOWED_CLASSES: frozenset[str] = frozenset({"general", "regulated", "client"})
_DEFAULT_TITLE = "Document"
_MAX_TITLE = 512


class ChunkService:
    def __init__(
        self,
        entitlements: EntitlementResolver,
        chunks: ChunksRepository,
    ) -> None:
        self._entitlements = entitlements
        self._chunks = chunks

    async def get(self, chunk_id: str, user_id: str) -> ChunkPassage:
        entitlements = await self._entitlements.resolve(user_id)
        require_entitled_groups(entitlements)
        record = await self._chunks.get(chunk_id)
        if record is None or not _entitled(record, entitlements):
            raise _not_found()
        if not record.text.strip():
            raise _not_found()
        try:
            return ChunkPassage(
                chunkId=record.chunk_id,
                docId=record.doc_id,
                title=_title(record.section_path),
                pageStart=max(1, record.page_start),
                pageEnd=max(1, record.page_end),
                text=record.text,
            )
        except ValueError as exc:
            raise _not_found(exc) from exc


def _entitled(record: ChunkRecord, entitlements: Entitlements) -> bool:
    if record.tenant != entitlements.tenant:
        return False
    if record.doc_class not in _ALLOWED_CLASSES:
        return False
    return entitlements.can_access(record.acl_groups)


def _title(section_path: tuple[str, ...]) -> str:
    for part in reversed(section_path):
        cleaned = part.strip()
        if cleaned:
            return cleaned[:_MAX_TITLE]
    return _DEFAULT_TITLE


def _not_found(cause: BaseException | None = None) -> PermanentError:
    return PermanentError(
        ErrorCode.NOT_FOUND,
        "the chunk was not found",
        cause=cause,
    )
