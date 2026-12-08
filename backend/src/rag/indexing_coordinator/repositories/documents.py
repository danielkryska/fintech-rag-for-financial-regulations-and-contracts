"""Read the document record and apply the indexing status guards.

The write model is the lifecycle guard: PROCESSED -> INDEXING on the first
attempt, and PROCESSED/INDEXING -> INDEXED for the zero-child path. Every write
requires the matching version and an unarchived record, so a concurrent archive
wins.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from botocore.exceptions import ClientError

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, TransientError
from rag.commons.iso_time import to_iso
from rag.contracts.dtos import DocumentStatus
from rag.indexing_coordinator.models import DocumentInfo

TABLE_PK = "PK"
TABLE_SK = "SK"
_CONDITIONAL_CHECK_FAILED = "ConditionalCheckFailedException"


def _sk(version: int) -> str:
    return f"v{version}"


class IndexingDocumentsRepository:
    def __init__(self, session: AwsSessionFactory, table_name: str) -> None:
        self._session = session
        self._table_name = table_name
        self._serializer = TypeSerializer()
        self._deserializer = TypeDeserializer()

    def from_item(self, item: dict[str, Any]) -> DocumentInfo:
        row = {name: self._deserializer.deserialize(value) for name, value in item.items()}
        return DocumentInfo(
            doc_id=str(row["docId"]),
            version=int(row["version"]),
            tenant=str(row["tenant"]),
            status=DocumentStatus(str(row["status"])),
            archived=bool(row.get("archived", False)),
        )

    async def get(self, doc_id: str, version: int) -> DocumentInfo | None:
        try:
            async with self._session.client("dynamodb") as client:
                response = await client.get_item(
                    TableName=self._table_name,
                    Key={
                        TABLE_PK: self._serializer.serialize(doc_id),
                        TABLE_SK: self._serializer.serialize(_sk(version)),
                    },
                    ConsistentRead=True,
                )
        except ClientError as exc:
            raise _store_unavailable(exc) from exc
        item = response.get("Item")
        return self.from_item(item) if item else None

    async def mark_indexing(self, document: DocumentInfo, *, at: datetime) -> bool:
        return await self._update(
            document,
            update_expression=(
                "SET #status = :indexing, #reindexPending = :false, "
                "#updatedAt = :updatedAt, GSI1SK = :updatedAt"
            ),
            condition=(
                "attribute_exists(PK) AND #version = :version "
                "AND (attribute_not_exists(#archived) OR #archived = :false) "
                "AND #status = :processed"
            ),
            values={
                ":indexing": self._serializer.serialize(str(DocumentStatus.INDEXING)),
                ":processed": self._serializer.serialize(str(DocumentStatus.PROCESSED)),
                ":false": self._serializer.serialize(False),
                ":updatedAt": self._serializer.serialize(to_iso(at)),
            },
        )

    async def mark_indexed(self, document: DocumentInfo, *, at: datetime) -> bool:
        return await self._update(
            document,
            update_expression=(
                "SET #status = :indexed, #reindexPending = :false, "
                "#updatedAt = :updatedAt, GSI1SK = :updatedAt"
            ),
            condition=(
                "attribute_exists(PK) AND #version = :version "
                "AND (attribute_not_exists(#archived) OR #archived = :false) "
                "AND (#status = :processed OR #status = :indexing)"
            ),
            values={
                ":indexed": self._serializer.serialize(str(DocumentStatus.INDEXED)),
                ":processed": self._serializer.serialize(str(DocumentStatus.PROCESSED)),
                ":indexing": self._serializer.serialize(str(DocumentStatus.INDEXING)),
                ":false": self._serializer.serialize(False),
                ":updatedAt": self._serializer.serialize(to_iso(at)),
            },
        )

    async def _update(
        self,
        document: DocumentInfo,
        *,
        update_expression: str,
        condition: str,
        values: dict[str, Any],
    ) -> bool:
        payload = {**values, ":version": self._serializer.serialize(document.version)}
        names = {
            "#status": "status",
            "#reindexPending": "reindexPending",
            "#updatedAt": "updatedAt",
            "#archived": "archived",
            "#version": "version",
        }
        try:
            async with self._session.client("dynamodb") as client:
                await client.update_item(
                    TableName=self._table_name,
                    Key={
                        TABLE_PK: self._serializer.serialize(document.doc_id),
                        TABLE_SK: self._serializer.serialize(_sk(document.version)),
                    },
                    UpdateExpression=update_expression,
                    ConditionExpression=condition,
                    ExpressionAttributeNames=names,
                    ExpressionAttributeValues=payload,
                )
        except ClientError as exc:
            if _error_code(exc) == _CONDITIONAL_CHECK_FAILED:
                return False
            raise _store_unavailable(exc) from exc
        return True


def _error_code(exc: ClientError) -> str:
    response = exc.response
    error = response.get("Error", {}) if isinstance(response, dict) else {}
    return str(error.get("Code", ""))


def _store_unavailable(exc: ClientError) -> TransientError:
    return TransientError(
        ErrorCode.DEPENDENCY_UNAVAILABLE,
        "the documents store is unavailable",
        cause=exc,
    )
