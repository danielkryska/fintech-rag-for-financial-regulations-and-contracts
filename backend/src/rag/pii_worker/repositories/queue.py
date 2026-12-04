"""SQS publisher for the orchestrator's step-completion queue.

The pass-through worker never advances the pipeline itself; it reports the
redaction outcome and the orchestrator owns every state transition and the
quarantine path.
"""

from __future__ import annotations

from typing import Any

from botocore.exceptions import ClientError

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.messaging import OutgoingMessage

ORCHESTRATOR_QUEUE = "rag-orchestrator.fifo"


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
