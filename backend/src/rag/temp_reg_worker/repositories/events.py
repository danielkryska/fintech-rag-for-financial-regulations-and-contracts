"""EventBridge publication of the processed-document hand-off.

The detail is the ``FileProcessedEvent`` pointer; consumers fetch the manifest
and chunks from the processed store. The indexing rule matches the source and
detail type.
"""

from __future__ import annotations

from typing import Any

from botocore.exceptions import ClientError

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, TransientError
from rag.contracts.dtos import FileProcessedEvent

EVENT_SOURCE = "rag.ingestion"
EVENT_DETAIL_TYPE = "FileProcessed"


class ProcessedEventRepository:
    def __init__(self, session: AwsSessionFactory, bus_name: str) -> None:
        self._session = session
        self._bus_name = bus_name

    async def publish(self, event: FileProcessedEvent) -> None:
        entry: dict[str, Any] = {
            "Source": EVENT_SOURCE,
            "DetailType": EVENT_DETAIL_TYPE,
            "Detail": event.model_dump_json(by_alias=True),
        }
        if self._bus_name:
            entry["EventBusName"] = self._bus_name
        try:
            async with self._session.client("events") as client:
                response: dict[str, Any] = await client.put_events(Entries=[entry])
        except ClientError as exc:
            raise _event_bus_unavailable(exc) from exc
        if int(response.get("FailedEntryCount", 0)) > 0:
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "the event bus rejected the processed event",
            )


def _event_bus_unavailable(exc: ClientError) -> TransientError:
    return TransientError(
        ErrorCode.DEPENDENCY_UNAVAILABLE,
        "the event bus is unavailable",
        cause=exc,
    )
