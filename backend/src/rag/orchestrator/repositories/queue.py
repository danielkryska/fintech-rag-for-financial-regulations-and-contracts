"""SQS publisher for the worker queues the orchestrator fills.

Every queue filled by code is FIFO: the orchestrator sets the document id as the
message group and ``docId:version:step`` as the deduplication id, so a
redelivered orchestrator event re-sends the same logical job and SQS collapses
it inside the deduplication window.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from botocore.exceptions import ClientError

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.messaging import OutgoingMessage

PDF_QUEUE = "rag-pdf.fifo"
PII_QUEUE = "rag-pii.fifo"
TEMP_REG_QUEUE = "rag-temp-reg.fifo"


class WorkflowQueueRepository:
    def __init__(
        self,
        session: AwsSessionFactory,
        queue_urls: Mapping[str, str],
    ) -> None:
        self._session = session
        self._queue_urls = dict(queue_urls)

    async def send(self, message: OutgoingMessage) -> None:
        queue_url = self._queue_urls.get(message.queue)
        if not queue_url:
            raise PermanentError(
                ErrorCode.CONFIGURATION,
                "the workflow queue URL is not configured",
            )
        kwargs: dict[str, Any] = {
            "QueueUrl": queue_url,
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
                "the workflow queue is unavailable",
                cause=exc,
            ) from exc
