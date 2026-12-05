from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from rag.commons.messaging import IncomingMessage
from rag.pdf_worker.repositories.extract_store import ExtractStoreRepository
from rag.pdf_worker.repositories.queue import OrchestratorQueueRepository
from rag.pdf_worker.repositories.raw_documents import RawDocumentsRepository

NOW = datetime(2026, 12, 4, 10, 0, tzinfo=UTC)


class CharTokenCounter:
    """One token per character; keeps the window arithmetic exact in tests."""

    def encode(self, text: str) -> list[int]:
        return [ord(char) for char in text]

    def decode(self, tokens: Sequence[int]) -> str:
        return "".join(chr(token) for token in tokens)

    def count(self, text: str) -> int:
        return len(text)


class FakeRawDocuments(RawDocumentsRepository):
    def __init__(
        self,
        content: bytes | None = None,
        *,
        error: Exception | None = None,
    ) -> None:
        self.content = content
        self.error = error
        self.calls: list[str] = []

    async def get(self, object_key: str) -> bytes:
        self.calls.append(object_key)
        if self.error is not None:
            raise self.error
        if self.content is None:
            raise AssertionError("no content configured")
        return self.content


class FakeExtractStore(ExtractStoreRepository):
    def __init__(
        self,
        existing: Sequence[str] = (),
        *,
        put_error: Exception | None = None,
    ) -> None:
        self.existing = set(existing)
        self.puts: dict[str, bytes] = {}
        self.exists_calls: list[str] = []
        self.put_error = put_error

    async def exists(self, object_key: str) -> bool:
        self.exists_calls.append(object_key)
        return object_key in self.existing

    async def put(self, object_key: str, body: bytes) -> None:
        if self.put_error is not None:
            raise self.put_error
        self.puts[object_key] = body
        self.existing.add(object_key)


class FakeQueue(OrchestratorQueueRepository):
    def __init__(self, *, send_error: Exception | None = None) -> None:
        self.messages: list[Any] = []
        self.send_error = send_error

    async def send(self, message: Any) -> None:
        if self.send_error is not None:
            raise self.send_error
        self.messages.append(message)


def job_body(  # noqa: PLR0913 - a test body builder
    *,
    doc_id: str = "doc-1",
    version: int = 1,
    tenant: str = "acme",
    step: str = "EXTRACT",
    source_key: str = "raw/acme/doc-1/1/policy.pdf",
    attempt: int = 1,
) -> str:
    return json.dumps(
        {
            "docId": doc_id,
            "version": version,
            "tenant": tenant,
            "step": step,
            "sourceKey": source_key,
            "attempt": attempt,
        }
    )


def message(body: str, *, token: str | None = "ingest-token") -> IncomingMessage:  # noqa: S107
    attributes = {"Authorization": f"Bearer {token}"} if token is not None else {}
    return IncomingMessage(
        message_id="msg-1",
        receipt_handle="rh-1",
        body=body,
        attributes=attributes,
    )
