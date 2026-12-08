"""SQS publisher for the orchestrator's step-completion queue.

Registration is the first pipeline step, so it reports its outcome to the
orchestrator instead of touching the processing record itself. The queue is
FIFO: the document id is the message group and ``docId:version:STEP`` the
deduplication id, so a redelivered registration collapses onto the same notice.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from botocore.exceptions import ClientError

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.messaging import OutgoingMessage

ORCHESTRATOR_QUEUE = "rag-orchestrator.fifo"
PDF_QUEUE = "rag-pdf.fifo"
PII_QUEUE = "rag-pii.fifo"
TEMP_REG_QUEUE = "rag-temp-reg.fifo"
INDEXING_QUEUE = "rag-indexing"
WORKFLOW_QUEUES = frozenset({PDF_QUEUE, PII_QUEUE, TEMP_REG_QUEUE})


class RoutingQueueRepository:
    """SQS publisher that sends each message to the queue named on it."""

    def __init__(self, session: AwsSessionFactory, queue_urls: Mapping[str, str]) -> None:
        self._session = session
        self._queue_urls = dict(queue_urls)

    async def send(self, message: OutgoingMessage) -> None:
        queue_url = self._queue_urls.get(message.queue)
        if not queue_url:
            raise PermanentError(
                ErrorCode.CONFIGURATION,
                "the queue URL is not configured",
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
                "the queue is unavailable",
                cause=exc,
            ) from exc


class OrchestratorQueueRepository:
    def __init__(self, session: AwsSessionFactory, queue_url: str) -> None:
        self._session = session
        self._queue_url = queue_url

    async def send(self, message: OutgoingMessage) -> None:
        if not self._queue_url:
            raise PermanentError(
                ErrorCode.CONFIGURATION,
                "the orchestrator queue URL is not configured",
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
                "the orchestrator queue is unavailable",
                cause=exc,
            ) from exc
