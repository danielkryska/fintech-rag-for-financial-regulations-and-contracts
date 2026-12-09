"""DynamoDB question record written before the query is published.

The edge stream reads ``userId`` and ``status`` by ``msgId`` to authorize the
stream against the asker. The record is not WORM; a repeated write for the same
message id is the same record, so ``PutItem`` is idempotent.
"""

from __future__ import annotations

from typing import Any

from boto3.dynamodb.types import TypeSerializer
from botocore.exceptions import ClientError

from rag.bff.models import QuestionRecord
from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, TransientError
from rag.commons.iso_time import to_iso

TABLE_PK = "PK"
DEFAULT_TTL_SECONDS = 86_400


class QuestionsRepository:
    def __init__(
        self,
        session: AwsSessionFactory,
        table_name: str,
        *,
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
    ) -> None:
        self._session = session
        self._table_name = table_name
        self._ttl_seconds = ttl_seconds
        self._serializer = TypeSerializer()

    def to_item(self, record: QuestionRecord) -> dict[str, Any]:
        return {
            TABLE_PK: self._serializer.serialize(record.msg_id),
            "userId": self._serializer.serialize(record.user_id),
            "tenant": self._serializer.serialize(record.tenant),
            "createdAt": self._serializer.serialize(to_iso(record.created_at)),
            "status": self._serializer.serialize(record.status),
            "expiresAt": self._serializer.serialize(self._expires_at(record)),
        }

    async def put(self, record: QuestionRecord) -> None:
        try:
            async with self._session.client("dynamodb") as client:
                await client.put_item(
                    TableName=self._table_name,
                    Item=self.to_item(record),
                )
        except ClientError as exc:
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "the questions store is unavailable",
                cause=exc,
            ) from exc

    def _expires_at(self, record: QuestionRecord) -> int:
        return int(record.created_at.timestamp()) + self._ttl_seconds
