"""The INDEXED write-back, guarded by the indexing lifecycle.

The writer sets ``INDEXED`` only while the record is ``INDEXING``, for the
matching version, and while it is not archived. A concurrent archive or a
redelivery after a successful commit makes the conditional update a no-op.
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
from rag.index_writer.models import DocumentMetadata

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

    async def get(self, doc_id: str, version: int) -> DocumentMetadata | None:
        try:
            async with self._session.client("dynamodb") as client:
                response: dict[str, Any] = await client.get_item(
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
        if not item:
            return None
        row = {name: self._deserializer.deserialize(value) for name, value in item.items()}
        return DocumentMetadata(
            doc_id=str(row["docId"]),
            version=int(row["version"]),
            tenant=str(row["tenant"]),
            acl_groups=tuple(str(group) for group in row.get("aclGroups", [])),
            doc_class=str(row["docClass"]),
            archived=bool(row.get("archived", False)),
        )

    async def mark_indexed(self, doc_id: str, version: int, *, at: datetime) -> bool:
        names = {
            "#status": "status",
            "#reindexPending": "reindexPending",
            "#updatedAt": "updatedAt",
            "#archived": "archived",
            "#version": "version",
        }
        values = {
            ":indexed": self._serializer.serialize(str(DocumentStatus.INDEXED)),
            ":indexing": self._serializer.serialize(str(DocumentStatus.INDEXING)),
            ":false": self._serializer.serialize(False),
            ":version": self._serializer.serialize(version),
            ":updatedAt": self._serializer.serialize(to_iso(at)),
        }
        try:
            async with self._session.client("dynamodb") as client:
                await client.update_item(
                    TableName=self._table_name,
                    Key={
                        TABLE_PK: self._serializer.serialize(doc_id),
                        TABLE_SK: self._serializer.serialize(_sk(version)),
                    },
                    UpdateExpression=(
                        "SET #status = :indexed, #reindexPending = :false, "
                        "#updatedAt = :updatedAt, GSI1SK = :updatedAt"
                    ),
                    ConditionExpression=(
                        "attribute_exists(PK) AND #version = :version "
                        "AND (attribute_not_exists(#archived) OR #archived = :false) "
                        "AND #status = :indexing"
                    ),
                    ExpressionAttributeNames=names,
                    ExpressionAttributeValues=values,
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
