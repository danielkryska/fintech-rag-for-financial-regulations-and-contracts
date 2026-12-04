"""DynamoDB access to the ``rag-temp-meta`` processing record for retries.

The orchestrator owns every normal transition. This repository adds the one
deliberate exception: a retry reset moves a quarantined record back to the failed
step. The reset is conditional on the record still being quarantined, so two
concurrent retries cannot both win.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from botocore.exceptions import ClientError

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, TransientError
from rag.contracts.dtos import FileStatus, ProcessingStep
from rag.file_service.models import ProcessingRecord
from rag.file_service.repositories.documents import parse_iso, to_iso

TABLE_PK = "PK"
_CONDITIONAL_CHECK_FAILED = "ConditionalCheckFailedException"
_SECONDS_PER_DAY = 86_400


def _pk(doc_id: str, version: int) -> str:
    return f"{doc_id}#{version}"


def _ttl(at: datetime, ttl_days: int) -> int:
    return int(at.timestamp()) + ttl_days * _SECONDS_PER_DAY


def raw_item(record: ProcessingRecord, *, ttl_days: int) -> dict[str, Any]:
    return {
        TABLE_PK: _pk(record.doc_id, record.version),
        "docId": record.doc_id,
        "version": record.version,
        "tenant": record.tenant,
        "status": str(record.status),
        "currentStep": str(record.current_step) if record.current_step else None,
        "completedSteps": [str(step) for step in record.completed_steps],
        "attempts": record.attempts,
        "startedAt": to_iso(record.started_at),
        "updatedAt": to_iso(record.updated_at),
        "completedAt": to_iso(record.completed_at) if record.completed_at else None,
        "reasonCode": record.reason_code,
        "ttl": _ttl(record.updated_at, ttl_days),
    }


class ProcessingRepository:
    def __init__(
        self,
        session: AwsSessionFactory,
        table_name: str,
        *,
        ttl_days: int,
    ) -> None:
        self._session = session
        self._table_name = table_name
        self._ttl_days = ttl_days
        self._serializer = TypeSerializer()
        self._deserializer = TypeDeserializer()

    def to_item(self, record: ProcessingRecord) -> dict[str, Any]:
        return {
            name: self._serializer.serialize(value)
            for name, value in raw_item(record, ttl_days=self._ttl_days).items()
        }

    def from_item(self, item: dict[str, Any]) -> ProcessingRecord:
        row = {name: self._deserializer.deserialize(value) for name, value in item.items()}
        current = row.get("currentStep")
        return ProcessingRecord(
            doc_id=str(row["docId"]),
            version=int(row["version"]),
            tenant=str(row["tenant"]),
            status=FileStatus(str(row["status"])),
            current_step=ProcessingStep(str(current)) if current else None,
            completed_steps=tuple(
                ProcessingStep(str(step)) for step in row.get("completedSteps", [])
            ),
            attempts=int(row.get("attempts", 0)),
            started_at=parse_iso(str(row["startedAt"])),
            updated_at=parse_iso(str(row["updatedAt"])),
            completed_at=(parse_iso(str(row["completedAt"])) if row.get("completedAt") else None),
            reason_code=(str(row["reasonCode"]) if row.get("reasonCode") else None),
        )

    async def get(self, doc_id: str, version: int) -> ProcessingRecord | None:
        try:
            async with self._session.client("dynamodb") as client:
                response = await client.get_item(
                    TableName=self._table_name,
                    Key={TABLE_PK: self._serializer.serialize(_pk(doc_id, version))},
                    ConsistentRead=True,
                )
        except ClientError as exc:
            raise _store_unavailable(exc) from exc
        item = response.get("Item")
        return self.from_item(item) if item else None

    async def reset_for_retry(  # noqa: PLR0913 - one conditional reset
        self,
        record: ProcessingRecord,
        *,
        step: ProcessingStep,
        status: FileStatus,
        attempts: int,
        started_at: datetime,
        at: datetime,
    ) -> bool:
        return await self._update(
            record,
            update_expression=(
                "SET #status = :status, #current = :current, #attempts = :attempts, "
                "#startedAt = :startedAt, #updatedAt = :updatedAt, #ttl = :ttl "
                "REMOVE #reasonCode, #completedAt"
            ),
            condition_expression=("attribute_exists(PK) AND #status = :quarantined"),
            values={
                ":status": self._serializer.serialize(str(status)),
                ":current": self._serializer.serialize(str(step)),
                ":attempts": self._serializer.serialize(attempts),
                ":startedAt": self._serializer.serialize(to_iso(started_at)),
                ":updatedAt": self._serializer.serialize(to_iso(at)),
                ":ttl": self._serializer.serialize(_ttl(at, self._ttl_days)),
                ":quarantined": self._serializer.serialize(str(FileStatus.QUARANTINED)),
            },
            names={
                "#status": "status",
                "#current": "currentStep",
                "#attempts": "attempts",
                "#startedAt": "startedAt",
                "#updatedAt": "updatedAt",
                "#ttl": "ttl",
                "#reasonCode": "reasonCode",
                "#completedAt": "completedAt",
            },
        )

    async def _update(
        self,
        record: ProcessingRecord,
        *,
        update_expression: str,
        condition_expression: str,
        values: dict[str, Any],
        names: dict[str, str],
    ) -> bool:
        try:
            async with self._session.client("dynamodb") as client:
                await client.update_item(
                    TableName=self._table_name,
                    Key={TABLE_PK: self._serializer.serialize(_pk(record.doc_id, record.version))},
                    UpdateExpression=update_expression,
                    ConditionExpression=condition_expression,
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
        "the processing store is unavailable",
        cause=exc,
    )
