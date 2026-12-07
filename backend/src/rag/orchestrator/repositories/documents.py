"""Conditional mirror of the processing state into ``rag-documents``.

The processing record in ``rag-temp-meta`` is the source of truth; this
repository keeps the Files read model's status, step, attempts, and timestamps in
step so the UI can poll it. Writes are conditional on the version existing and
the record not being archived, and are safe to repeat.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from botocore.exceptions import ClientError

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, TransientError
from rag.commons.iso_time import to_iso
from rag.contracts.dtos import DocumentStatus, FileStatus, ProcessingStep
from rag.orchestrator.models import DocumentInfo

TABLE_PK = "PK"
TABLE_SK = "SK"
GSI1_SK = "GSI1SK"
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
            filename=str(row["filename"]),
            object_key=str(row["objectKey"]),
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

    async def apply_processing(  # noqa: PLR0913 - one conditional write
        self,
        document: DocumentInfo,
        *,
        status: FileStatus,
        current_step: ProcessingStep | None,
        attempts: int,
        started_at: datetime,
        at: datetime,
    ) -> bool:
        return await self._update(
            document,
            update_expression=(
                "SET #status = :status, #current = :current, #attempts = :attempts, "
                "#startedAt = :startedAt, "
                "#reasonCode = :none, #updatedAt = :updatedAt, GSI1SK = :updatedAt"
            ),
            values={
                ":status": self._serializer.serialize(str(status)),
                ":current": self._serializer.serialize(str(current_step) if current_step else None),
                ":attempts": self._serializer.serialize(attempts),
                ":startedAt": self._serializer.serialize(to_iso(started_at)),
                ":none": self._serializer.serialize(None),
                ":updatedAt": self._serializer.serialize(to_iso(at)),
                ":false": self._serializer.serialize(False),
                ":indexing": self._serializer.serialize(str(FileStatus.INDEXING)),
                ":indexed": self._serializer.serialize(str(FileStatus.INDEXED)),
            },
            names={
                "#status": "status",
                "#current": "currentStep",
                "#attempts": "attempts",
                "#startedAt": "startedAt",
                "#reasonCode": "reasonCode",
                "#updatedAt": "updatedAt",
                "#archived": "archived",
                "#version": "version",
            },
            # The indexing coordinator can move PROCESSED -> INDEXING before a
            # late pipeline StepDone mirrors its final state; a pipeline mirror
            # must never overwrite a document the index has already claimed.
            condition=(
                "attribute_exists(PK) AND #version = :version "
                "AND (attribute_not_exists(#archived) OR #archived = :false) "
                "AND #status <> :indexing AND #status <> :indexed"
            ),
            extra_values={":version": self._serializer.serialize(document.version)},
        )

    async def mark_quarantined(
        self,
        document: DocumentInfo,
        *,
        reason_code: str,
        at: datetime,
    ) -> bool:
        return await self._update(
            document,
            update_expression=(
                "SET #status = :status, #reasonCode = :reason, #current = :none, "
                "#updatedAt = :updatedAt, GSI1SK = :updatedAt"
            ),
            values={
                ":status": self._serializer.serialize(str(FileStatus.QUARANTINED)),
                ":reason": self._serializer.serialize(reason_code),
                ":none": self._serializer.serialize(None),
                ":updatedAt": self._serializer.serialize(to_iso(at)),
                ":false": self._serializer.serialize(False),
            },
            names={
                "#status": "status",
                "#reasonCode": "reasonCode",
                "#current": "currentStep",
                "#updatedAt": "updatedAt",
                "#archived": "archived",
                "#version": "version",
            },
            condition=(
                "attribute_exists(PK) AND #version = :version "
                "AND (attribute_not_exists(#archived) OR #archived = :false)"
            ),
            extra_values={":version": self._serializer.serialize(document.version)},
        )

    async def _update(  # noqa: PLR0913 - one conditional write
        self,
        document: DocumentInfo,
        *,
        update_expression: str,
        values: dict[str, Any],
        names: dict[str, str],
        condition: str,
        extra_values: dict[str, Any],
    ) -> bool:
        payload = {**values, **extra_values}
        key = {
            TABLE_PK: self._serializer.serialize(document.doc_id),
            TABLE_SK: self._serializer.serialize(_sk(document.version)),
        }
        try:
            async with self._session.client("dynamodb") as client:
                await client.update_item(
                    TableName=self._table_name,
                    Key=key,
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
