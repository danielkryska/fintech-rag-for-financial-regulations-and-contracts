"""SQS publisher for the query-preparation hop.

The queue is FIFO: the message id is both the group and the deduplication id,
so a replayed hydration collapses onto the same preparation work. The exchanged
OBO token travels only in the ``Authorization`` message attribute.
"""

from __future__ import annotations

from typing import Any

from botocore.exceptions import ClientError

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.messaging import OutgoingMessage

QUERY_PREP_QUEUE = "rag-query-prep.fifo"


class QueryPrepQueueRepository:
    def __init__(self, session: AwsSessionFactory, queue_url: str) -> None:
        self._session = session
        self._queue_url = queue_url

    async def send(self, message: OutgoingMessage) -> None:
        if not self._queue_url:
            raise PermanentError(
                ErrorCode.CONFIGURATION,
                "the query-preparation queue URL is not configured",
            )
        kwargs: dict[str, Any] = {
            "QueueUrl": self._queue_url,
            "MessageBody": message.body_json(),
        }
        if message.group_id is not None:
            kwargs["MessageGroupId"] = message.group_id
        if message.dedup_id is not None:
            kwargs["MessageDeduplicationId"] = message.dedup_id
        if message.attributes:
            kwargs["MessageAttributes"] = {
                str(name): {"DataType": "String", "StringValue": str(value)}
                for name, value in message.attributes.items()
            }
        try:
            async with self._session.client("sqs") as client:
                await client.send_message(**kwargs)
        except ClientError as exc:
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "the query-preparation queue is unavailable",
                cause=exc,
            ) from exc
