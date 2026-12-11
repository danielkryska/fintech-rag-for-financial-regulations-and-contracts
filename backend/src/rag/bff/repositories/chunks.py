"""Read one chunk from ``rag-chunks`` for the citation side panel.

The chunk item is keyed ``C#<chunkId>`` and stores the redacted text (placeholders
only), the section path, the page range, the tenant, the ACL groups, and the
document class.
"""

from __future__ import annotations

from typing import Any

from botocore.exceptions import ClientError

from rag.bff.models import ChunkRecord
from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, TransientError
from rag.index_writer.repositories.chunk_store import chunk_pk, deserialize_item

TABLE_PK = "PK"


class ChunksRepository:
    def __init__(self, session: AwsSessionFactory, table_name: str) -> None:
        self._session = session
        self._table_name = table_name

    async def get(self, chunk_id: str) -> ChunkRecord | None:
        try:
            async with self._session.client("dynamodb") as client:
                response = await client.get_item(
                    TableName=self._table_name,
                    Key={TABLE_PK: {"S": chunk_pk(chunk_id)}},
                    ConsistentRead=True,
                )
        except ClientError as exc:
            raise _store_unavailable(exc) from exc
        item = response.get("Item")
        if not isinstance(item, dict):
            return None
        return _parse(item)


def _parse(item: dict[str, Any]) -> ChunkRecord:
    try:
        row = deserialize_item(item)
        page_start = max(1, int(row.get("pageStart", 1)))
        page_end = max(page_start, int(row.get("pageEnd", page_start)))
        return ChunkRecord(
            chunk_id=str(row["chunkId"]),
            doc_id=str(row["docId"]),
            tenant=str(row["tenant"]),
            text=str(row["text"]),
            section_path=tuple(str(part) for part in row.get("sectionPath", [])),
            page_start=page_start,
            page_end=page_end,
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
