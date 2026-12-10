"""DynamoDB feedback store keyed by ``msgId`` and ``userId``.

A re-submission overwrites the asker's previous rating (last write wins), so the
endpoint is idempotent for the same key. The table has no free-text attribute.
"""

from __future__ import annotations

from typing import Any

from boto3.dynamodb.types import TypeSerializer
from botocore.exceptions import ClientError

from rag.bff.models import FeedbackRecord
from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, TransientError
from rag.commons.iso_time import to_iso

TABLE_PK = "PK"
TABLE_SK = "SK"


class FeedbackRepository:
    def __init__(self, session: AwsSessionFactory, table_name: str) -> None:
        self._session = session
        self._table_name = table_name
        self._serializer = TypeSerializer()

    def to_item(self, record: FeedbackRecord) -> dict[str, Any]:
        item = {
            TABLE_PK: self._serializer.serialize(record.msg_id),
            TABLE_SK: self._serializer.serialize(record.user_id),
            "tenant": self._serializer.serialize(record.tenant),
            "rating": self._serializer.serialize(record.rating),
            "updatedAt": self._serializer.serialize(to_iso(record.updated_at)),
        }
        if record.reason_code is not None:
            item["reasonCode"] = self._serializer.serialize(record.reason_code)
        return item

    async def put(self, record: FeedbackRecord) -> None:
        try:
            async with self._session.client("dynamodb") as client:
                await client.put_item(
                    TableName=self._table_name,
                    Item=self.to_item(record),
                )
        except ClientError as exc:
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "the feedback store is unavailable",
                cause=exc,
            ) from exc
