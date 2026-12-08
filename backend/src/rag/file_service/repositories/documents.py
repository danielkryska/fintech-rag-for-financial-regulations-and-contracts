"""DynamoDB repository for document metadata (the source of truth).

The table stores ``PK = docId`` and ``SK = v<version>`` with a ``GSI1`` of
``tenant``/``updatedAt``. There is deliberately no ``DeleteItem``: archival sets
a flag (ADR-0006). All writes are idempotent or conditional.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from typing import Any

from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from botocore.exceptions import ClientError

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.iso_time import parse_iso, to_iso
from rag.contracts.dtos import DocumentStatus, ProcessingStep
from rag.file_service.models import DocumentRecord

TABLE_PK = "PK"
TABLE_SK = "SK"
GSI1_NAME = "GSI1"
GSI1_PK = "GSI1PK"
GSI1_SK = "GSI1SK"

_CONDITIONAL_CHECK_FAILED = "ConditionalCheckFailedException"
_MAX_QUERY_PAGES = 10


def _sk(version: int) -> str:
    return f"v{version}"


def raw_item(record: DocumentRecord) -> dict[str, Any]:
    """Render the Python-valued item; exported for the repository tests."""
    return {
        TABLE_PK: record.doc_id,
        TABLE_SK: _sk(record.version),
        GSI1_PK: record.tenant,
        GSI1_SK: to_iso(record.updated_at),
        "docId": record.doc_id,
        "version": record.version,
        "filename": record.filename,
        "sizeBytes": record.size_bytes,
        "sha256": record.sha256,
        "mime": record.mime,
        "aclGroups": list(record.acl_groups),
        "docClass": record.doc_class,
        "tenant": record.tenant,
        "status": str(record.status),
        "archived": record.archived,
        "reasonCode": record.reason_code,
        "currentStep": str(record.current_step) if record.current_step else None,
        "attempts": record.attempts,
        "startedAt": to_iso(record.started_at) if record.started_at else None,
        "reindexPending": record.reindex_pending,
        "updatedAt": to_iso(record.updated_at),
        "archivedAt": to_iso(record.archived_at) if record.archived_at else None,
        "uploaderId": record.uploader_id,
        "objectKey": record.object_key,
    }


class DocumentsRepository:
    def __init__(self, session: AwsSessionFactory, table_name: str) -> None:
        self._session = session
        self._table_name = table_name
        self._serializer = TypeSerializer()
        self._deserializer = TypeDeserializer()

    def to_item(self, record: DocumentRecord) -> dict[str, Any]:
        return {name: self._serializer.serialize(value) for name, value in raw_item(record).items()}

    def from_item(self, item: dict[str, Any]) -> DocumentRecord:
        row = {name: self._deserializer.deserialize(value) for name, value in item.items()}
        return DocumentRecord(
            doc_id=str(row["docId"]),
            version=int(row["version"]),
            filename=str(row["filename"]),
            size_bytes=int(row["sizeBytes"]),
            sha256=str(row["sha256"]),
            mime=str(row["mime"]),
            acl_groups=tuple(str(group) for group in row.get("aclGroups", [])),
            doc_class=str(row["docClass"]),
            tenant=str(row["tenant"]),
            status=DocumentStatus(str(row["status"])),
            updated_at=parse_iso(str(row["updatedAt"])),
            uploader_id=str(row["uploaderId"]),
            object_key=str(row["objectKey"]),
            archived=bool(row.get("archived", False)),
            reason_code=_optional_str(row.get("reasonCode")),
            current_step=_optional_step(row.get("currentStep")),
            attempts=int(row.get("attempts", 0)),
            started_at=(parse_iso(str(row["startedAt"])) if row.get("startedAt") else None),
            archived_at=(parse_iso(str(row["archivedAt"])) if row.get("archivedAt") else None),
            reindex_pending=bool(row.get("reindexPending", False)),
        )

    async def put(self, record: DocumentRecord) -> None:
        item = self.to_item(record)
        try:
            async with self._session.client("dynamodb") as client:
                await client.put_item(
                    TableName=self._table_name,
                    Item=item,
                    ConditionExpression="attribute_not_exists(PK)",
                )
        except ClientError as exc:
            _raise_write_error(exc)

    async def get_latest(self, doc_id: str) -> DocumentRecord | None:
        try:
            async with self._session.client("dynamodb") as client:
                response = await client.query(
                    TableName=self._table_name,
                    KeyConditionExpression="#pk = :pk",
                    ExpressionAttributeNames={"#pk": TABLE_PK},
                    ExpressionAttributeValues={":pk": self._serializer.serialize(doc_id)},
                    ScanIndexForward=False,
                    Limit=1,
                )
        except ClientError as exc:
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "the documents store is unavailable",
                cause=exc,
            ) from exc
        items = response.get("Items", [])
        return self.from_item(items[0]) if items else None

    async def get_many(self, doc_ids: Iterable[str]) -> list[DocumentRecord]:
        records: list[DocumentRecord] = []
        for doc_id in doc_ids:
            record = await self.get_latest(doc_id)
            if record is not None:
                records.append(record)
        return records

    async def query_tenant(self, tenant: str) -> list[DocumentRecord]:
        records: list[DocumentRecord] = []
        async with self._session.client("dynamodb") as client:
            kwargs: dict[str, Any] = {
                "TableName": self._table_name,
                "IndexName": GSI1_NAME,
                "KeyConditionExpression": "#gsi1pk = :tenant",
                "ExpressionAttributeNames": {"#gsi1pk": GSI1_PK},
                "ExpressionAttributeValues": {
                    ":tenant": self._serializer.serialize(tenant),
                },
                "ScanIndexForward": False,
            }
            for _ in range(_MAX_QUERY_PAGES):
                try:
                    response = await client.query(**kwargs)
                except ClientError as exc:
                    raise TransientError(
                        ErrorCode.DEPENDENCY_UNAVAILABLE,
                        "the documents store is unavailable",
                        cause=exc,
                    ) from exc
                records.extend(self.from_item(item) for item in response.get("Items", []))
                last_key = response.get("LastEvaluatedKey")
                if not last_key:
                    break
                kwargs["ExclusiveStartKey"] = last_key
        return records

    async def update_metadata(
        self,
        record: DocumentRecord,
        *,
        expected_version: int,
    ) -> bool:
        values = {
            ":filename": self._serializer.serialize(record.filename),
            ":docClass": self._serializer.serialize(record.doc_class),
            ":aclGroups": self._serializer.serialize(list(record.acl_groups)),
            ":updatedAt": self._serializer.serialize(to_iso(record.updated_at)),
            ":gsi1sk": self._serializer.serialize(to_iso(record.updated_at)),
            ":version": self._serializer.serialize(expected_version),
        }
        conditions = "attribute_exists(PK) AND #version = :version"
        return await self._update(
            doc_id=record.doc_id,
            version=record.version,
            update_expression=(
                "SET #filename = :filename, #docClass = :docClass, "
                "#aclGroups = :aclGroups, #updatedAt = :updatedAt, GSI1SK = :gsi1sk"
            ),
            condition_expression=conditions,
            values=values,
            names={
                "#filename": "filename",
                "#docClass": "docClass",
                "#aclGroups": "aclGroups",
                "#updatedAt": "updatedAt",
                "#version": "version",
            },
        )

    async def update_and_mark_indexing(
        self,
        record: DocumentRecord,
        *,
        previous_acl_groups: tuple[str, ...],
        previous_doc_class: str,
        previous_updated_at: datetime,
        expected_version: int,
    ) -> bool:
        values = {
            ":filename": self._serializer.serialize(record.filename),
            ":docClass": self._serializer.serialize(record.doc_class),
            ":aclGroups": self._serializer.serialize(list(record.acl_groups)),
            ":status": self._serializer.serialize(str(DocumentStatus.INDEXING)),
            ":reindexPending": self._serializer.serialize(True),
            ":updatedAt": self._serializer.serialize(to_iso(record.updated_at)),
            ":gsi1sk": self._serializer.serialize(to_iso(record.updated_at)),
            ":version": self._serializer.serialize(expected_version),
            ":indexed": self._serializer.serialize(str(DocumentStatus.INDEXED)),
            ":false": self._serializer.serialize(False),
            ":prevAclGroups": self._serializer.serialize(list(previous_acl_groups)),
            ":prevDocClass": self._serializer.serialize(previous_doc_class),
            ":prevUpdatedAt": self._serializer.serialize(to_iso(previous_updated_at)),
        }
        return await self._update(
            doc_id=record.doc_id,
            version=record.version,
            update_expression=(
                "SET #filename = :filename, #docClass = :docClass, #aclGroups = :aclGroups, "
                "#status = :status, #reindexPending = :reindexPending, "
                "#updatedAt = :updatedAt, GSI1SK = :gsi1sk"
            ),
            condition_expression=(
                "attribute_exists(PK) AND #version = :version AND #status = :indexed "
                "AND (attribute_not_exists(#archived) OR #archived = :false) "
                "AND #aclGroups = :prevAclGroups AND #docClass = :prevDocClass "
                "AND #updatedAt = :prevUpdatedAt"
            ),
            values=values,
            names={
                "#filename": "filename",
                "#docClass": "docClass",
                "#aclGroups": "aclGroups",
                "#status": "status",
                "#reindexPending": "reindexPending",
                "#updatedAt": "updatedAt",
                "#version": "version",
                "#archived": "archived",
            },
        )

    async def restore_indexed(
        self,
        record: DocumentRecord,
        *,
        previous_acl_groups: tuple[str, ...],
        previous_doc_class: str,
    ) -> bool:
        values = {
            ":indexed": self._serializer.serialize(str(DocumentStatus.INDEXED)),
            ":indexing": self._serializer.serialize(str(DocumentStatus.INDEXING)),
            ":true": self._serializer.serialize(True),
            ":false": self._serializer.serialize(False),
            ":version": self._serializer.serialize(record.version),
            ":prevAclGroups": self._serializer.serialize(list(previous_acl_groups)),
            ":prevDocClass": self._serializer.serialize(previous_doc_class),
        }
        return await self._update(
            doc_id=record.doc_id,
            version=record.version,
            update_expression=(
                "SET #status = :indexed, #reindexPending = :false, "
                "#aclGroups = :prevAclGroups, #docClass = :prevDocClass"
            ),
            condition_expression=(
                "attribute_exists(PK) AND #version = :version AND #status = :indexing "
                "AND #reindexPending = :true "
                "AND (attribute_not_exists(#archived) OR #archived = :false)"
            ),
            values=values,
            names={
                "#status": "status",
                "#reindexPending": "reindexPending",
                "#aclGroups": "aclGroups",
                "#docClass": "docClass",
                "#version": "version",
                "#archived": "archived",
            },
        )

    async def mark_registered(
        self,
        record: DocumentRecord,
        *,
        registered_at: datetime,
    ) -> bool:
        return await self._transition(
            record,
            to_status=DocumentStatus.REGISTERED,
            at=registered_at,
        )

    async def mark_quarantined(
        self,
        record: DocumentRecord,
        *,
        reason_code: str,
        quarantined_at: datetime,
    ) -> bool:
        values = {
            ":reasonCode": self._serializer.serialize(reason_code),
        }
        return await self._transition(
            record,
            to_status=DocumentStatus.QUARANTINED,
            at=quarantined_at,
            extra_set="#reasonCode = :reasonCode",
            extra_values=values,
        )

    async def mark_archived(
        self,
        record: DocumentRecord,
        *,
        archived_at: datetime,
    ) -> bool:
        values = {
            ":archived": self._serializer.serialize(True),
            ":false": self._serializer.serialize(False),
            ":archivedAt": self._serializer.serialize(to_iso(archived_at)),
            ":updatedAt": self._serializer.serialize(to_iso(archived_at)),
            ":gsi1sk": self._serializer.serialize(to_iso(archived_at)),
            ":version": self._serializer.serialize(record.version),
        }
        return await self._update(
            doc_id=record.doc_id,
            version=record.version,
            update_expression=(
                "SET #archived = :archived, #archivedAt = :archivedAt, "
                "#updatedAt = :updatedAt, GSI1SK = :gsi1sk"
            ),
            condition_expression=(
                "attribute_exists(PK) AND #version = :version "
                "AND (attribute_not_exists(#archived) OR #archived = :false)"
            ),
            values=values,
            names={
                "#archived": "archived",
                "#archivedAt": "archivedAt",
                "#updatedAt": "updatedAt",
                "#version": "version",
            },
        )

    async def reset_processing(  # noqa: PLR0913 - one conditional reset
        self,
        record: DocumentRecord,
        *,
        status: DocumentStatus,
        current_step: ProcessingStep,
        attempts: int,
        started_at: datetime,
        at: datetime,
    ) -> bool:
        values = {
            ":status": self._serializer.serialize(str(status)),
            ":current": self._serializer.serialize(str(current_step)),
            ":attempts": self._serializer.serialize(attempts),
            ":startedAt": self._serializer.serialize(to_iso(started_at)),
            ":none": self._serializer.serialize(None),
            ":updatedAt": self._serializer.serialize(to_iso(at)),
            ":gsi1sk": self._serializer.serialize(to_iso(at)),
            ":version": self._serializer.serialize(record.version),
            ":quarantined": self._serializer.serialize(str(DocumentStatus.QUARANTINED)),
            ":false": self._serializer.serialize(False),
        }
        return await self._update(
            doc_id=record.doc_id,
            version=record.version,
            update_expression=(
                "SET #status = :status, #current = :current, #attempts = :attempts, "
                "#startedAt = :startedAt, #reasonCode = :none, #updatedAt = :updatedAt, "
                "GSI1SK = :gsi1sk"
            ),
            condition_expression=(
                "attribute_exists(PK) AND #version = :version AND #status = :quarantined "
                "AND (attribute_not_exists(#archived) OR #archived = :false)"
            ),
            values=values,
            names={
                "#status": "status",
                "#current": "currentStep",
                "#attempts": "attempts",
                "#startedAt": "startedAt",
                "#reasonCode": "reasonCode",
                "#updatedAt": "updatedAt",
                "#version": "version",
                "#archived": "archived",
            },
        )

    async def _transition(
        self,
        record: DocumentRecord,
        *,
        to_status: DocumentStatus,
        at: datetime,
        extra_set: str | None = None,
        extra_values: dict[str, Any] | None = None,
    ) -> bool:
        values: dict[str, Any] = {
            ":toStatus": self._serializer.serialize(str(to_status)),
            ":uploading": self._serializer.serialize(str(DocumentStatus.UPLOADING)),
            ":updatedAt": self._serializer.serialize(to_iso(at)),
            ":gsi1sk": self._serializer.serialize(to_iso(at)),
            ":version": self._serializer.serialize(record.version),
        }
        if extra_values:
            values.update(extra_values)
        set_clause = "#status = :toStatus, #updatedAt = :updatedAt, GSI1SK = :gsi1sk"
        if extra_set:
            set_clause = f"{set_clause}, {extra_set}"
        return await self._update(
            doc_id=record.doc_id,
            version=record.version,
            update_expression=f"SET {set_clause}",
            condition_expression=(
                "attribute_exists(PK) AND #version = :version AND #status = :uploading"
            ),
            values=values,
            names={
                "#status": "status",
                "#updatedAt": "updatedAt",
                "#version": "version",
            },
        )

    async def _update(  # noqa: PLR0913 - a single conditional write
        self,
        *,
        doc_id: str,
        version: int,
        update_expression: str,
        condition_expression: str,
        values: dict[str, Any],
        names: dict[str, str],
    ) -> bool:
        key = {
            TABLE_PK: self._serializer.serialize(doc_id),
            TABLE_SK: self._serializer.serialize(_sk(version)),
        }
        try:
            async with self._session.client("dynamodb") as client:
                await client.update_item(
                    TableName=self._table_name,
                    Key=key,
                    UpdateExpression=update_expression,
                    ConditionExpression=condition_expression,
                    ExpressionAttributeNames=names,
                    ExpressionAttributeValues=values,
                )
        except ClientError as exc:
            if _error_code(exc) == _CONDITIONAL_CHECK_FAILED:
                return False
            _raise_write_error(exc)
        return True


def _raise_write_error(exc: ClientError) -> None:
    if _error_code(exc) == _CONDITIONAL_CHECK_FAILED:
        raise PermanentError(ErrorCode.CONFLICT, "the document write conflicted") from exc
    raise TransientError(
        ErrorCode.DEPENDENCY_UNAVAILABLE,
        "the documents store is unavailable",
    ) from exc


def _error_code(exc: ClientError) -> str:
    response = exc.response
    error = response.get("Error", {}) if isinstance(response, dict) else {}
    return str(error.get("Code", ""))


def _optional_str(value: Any) -> str | None:
    return str(value) if value is not None else None


def _optional_step(value: Any) -> ProcessingStep | None:
    return ProcessingStep(str(value)) if value is not None else None
