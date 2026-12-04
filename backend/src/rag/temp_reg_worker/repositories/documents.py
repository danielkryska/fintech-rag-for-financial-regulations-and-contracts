"""Read the document metadata and set the final PROCESSED state.

Promotion reads ``aclGroups`` and ``docClass`` here because the processing job
carries ids only. The write is conditional on the version existing, the record
not being archived or quarantined; a repeat write is safe.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from botocore.exceptions import ClientError

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, TransientError
from rag.contracts.dtos import DocumentStatus
from rag.temp_reg_worker.models import DocumentInfo
from rag.temp_reg_worker.repositories.iso_time import to_iso

TABLE_PK = "PK"
TABLE_SK = "SK"
_CONDITIONAL_CHECK_FAILED = "ConditionalCheckFailedException"


def _sk(version: int) -> str:
    return f"v{version}"


class ProcessingDocumentsRepository:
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
            acl_groups=tuple(str(group) for group in row.get("aclGroups", [])),
            doc_class=str(row["docClass"]),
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

    async def mark_processed(self, document: DocumentInfo, *, at: datetime) -> bool:
        values = {
            ":status": self._serializer.serialize(str(DocumentStatus.PROCESSED)),
            ":none": self._serializer.serialize(None),
            ":updatedAt": self._serializer.serialize(to_iso(at)),
            ":version": self._serializer.serialize(document.version),
            ":false": self._serializer.serialize(False),
            ":quarantined": self._serializer.serialize(str(DocumentStatus.QUARANTINED)),
        }
        try:
            async with self._session.client("dynamodb") as client:
                await client.update_item(
                    TableName=self._table_name,
                    Key={
                        TABLE_PK: self._serializer.serialize(document.doc_id),
                        TABLE_SK: self._serializer.serialize(_sk(document.version)),
                    },
                    UpdateExpression=(
                        "SET #status = :status, #current = :none, #reasonCode = :none, "
                        "#updatedAt = :updatedAt, GSI1SK = :updatedAt"
                    ),
                    ConditionExpression=(
                        "attribute_exists(PK) AND #version = :version "
                        "AND (attribute_not_exists(#archived) OR #archived = :false) "
                        "AND #status <> :quarantined"
                    ),
                    ExpressionAttributeNames={
                        "#status": "status",
                        "#current": "currentStep",
                        "#reasonCode": "reasonCode",
                        "#updatedAt": "updatedAt",
                        "#version": "version",
                        "#archived": "archived",
                    },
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
