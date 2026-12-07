"""SQS publisher for the index writer.

The index-writer queue is FIFO; the document id is the message group so a
document's batches stay ordered, and the deduplication id carries the batch and
receive attempt so a retry is not suppressed.
"""

from __future__ import annotations

from typing import Any

from botocore.exceptions import ClientError

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.messaging import OutgoingMessage

INDEX_WRITER_QUEUE = "rag-index-writer.fifo"


class IndexWriterQueueRepository:
    def __init__(self, session: AwsSessionFactory, queue_url: str) -> None:
        self._session = session
        self._queue_url = queue_url

    async def send(self, message: OutgoingMessage) -> None:
        if not self._queue_url:
            raise PermanentError(
                ErrorCode.CONFIGURATION,
                "the index-writer queue URL is not configured",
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
                "the index-writer queue is unavailable",
                cause=exc,
            ) from exc
