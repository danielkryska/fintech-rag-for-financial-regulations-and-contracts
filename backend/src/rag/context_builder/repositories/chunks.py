"""Read child chunks and parent sections by id from ``rag-chunks``.

One ``BatchGetItem`` per message (ConsistentRead), keyed by ``C#<chunkId>``.
The parent section is fetched in the same batch; a missing parent lets the
caller fall back to the child's own section metadata.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from botocore.exceptions import ClientError

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, TransientError
from rag.context_builder.business.models import ChunkItem
from rag.index_writer.repositories.chunk_store import TABLE_PK, chunk_pk, deserialize_item

_BATCH_ATTEMPTS = 2


class ContextChunkRepository:
    def __init__(self, session: AwsSessionFactory, table_name: str) -> None:
        self._session = session
        self._table_name = table_name

    async def get_many(self, chunk_ids: Sequence[str]) -> dict[str, ChunkItem]:
        distinct = sorted(set(chunk_ids))
        if not distinct:
            return {}
        keys = [{TABLE_PK: {"S": chunk_pk(chunk_id)}} for chunk_id in distinct]
        request: dict[str, Any] = {self._table_name: {"Keys": keys, "ConsistentRead": True}}
        try:
            async with self._session.client("dynamodb") as client:
                for _ in range(_BATCH_ATTEMPTS):
                    response = await client.batch_get_item(RequestItems=request)
                    pending = response.get("UnprocessedKeys") or {}
                    if not pending:
                        break
                    request = pending
                else:
                    raise _store_unavailable()
        except ClientError as exc:
            raise _store_unavailable(exc) from exc
        raw_items = (response.get("Responses") or {}).get(self._table_name, [])
        items: dict[str, ChunkItem] = {}
        for raw in raw_items:
            if not isinstance(raw, dict):
                raise _store_unavailable()
            item = _parse(raw)
            items[item.chunk_id] = item
        return items


def _parse(raw: dict[str, Any]) -> ChunkItem:
    try:
        row = deserialize_item(raw)
        chunk_id = str(row["chunkId"])
        page_start = int(row.get("pageStart", 1))
        page_end = int(row.get("pageEnd", page_start))
        return ChunkItem(
            chunk_id=chunk_id,
            parent_id=str(row["parentId"]) if row.get("parentId") else None,
            tenant=str(row["tenant"]),
            text=str(row["text"]),
            section_path=tuple(str(part) for part in row.get("sectionPath", [])),
            page_start=max(1, page_start),
            page_end=max(1, page_end),
            acl_groups=tuple(str(group) for group in row.get("aclGroups", [])),
            doc_class=str(row.get("docClass", "")),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise _store_unavailable(exc) from exc


def _store_unavailable(cause: BaseException | None = None) -> TransientError:
    return TransientError(
        ErrorCode.DEPENDENCY_UNAVAILABLE,
        "the chunk store is unavailable",
        cause=cause,
    )
