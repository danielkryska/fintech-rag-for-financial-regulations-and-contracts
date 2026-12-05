from __future__ import annotations

import json
from typing import Any

from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.messaging import IncomingMessage
from rag.pii_worker.repositories.artifact_store import ArtifactStoreRepository
from rag.pii_worker.repositories.queue import OrchestratorQueueRepository


class FakeArtifactStore(ArtifactStoreRepository):
    def __init__(
        self,
        objects: dict[str, bytes] | None = None,
        *,
        get_error: Exception | None = None,
        put_error: Exception | None = None,
    ) -> None:
        self.objects = dict(objects or {})
        self.get_error = get_error
        self.put_error = put_error
        self.gets: list[str] = []
        self.puts: dict[str, bytes] = {}

    async def exists(self, object_key: str) -> bool:
        return object_key in self.objects

    async def get(self, object_key: str) -> bytes:
        self.gets.append(object_key)
        if self.get_error is not None:
            raise self.get_error
        if object_key not in self.objects:
            raise PermanentError(ErrorCode.NOT_FOUND, "missing")
        return self.objects[object_key]

    async def put(self, object_key: str, body: bytes) -> None:
        if self.put_error is not None:
            raise self.put_error
        self.puts[object_key] = body
        self.objects[object_key] = body


class FakeQueue(OrchestratorQueueRepository):
    def __init__(self, *, send_error: Exception | None = None) -> None:
        self.messages: list[Any] = []
        self.send_error = send_error

    async def send(self, message: Any) -> None:
        if self.send_error is not None:
            raise self.send_error
        self.messages.append(message)


def chunk_artifact() -> bytes:
    payload = {
        "docId": "doc-1",
        "version": 1,
        "tenant": "acme",
        "chunkCount": 1,
        "chunks": [
            {
                "id": "0123456789abcdef",
                "docId": "doc-1",
                "version": 1,
                "sectionPath": ["1 Introduction"],
                "part": 0,
                "partCount": 2,
                "isParent": True,
                "parentId": None,
                "prevId": None,
                "nextId": "fedcba9876543210",
                "pageStart": 1,
                "pageEnd": 2,
                "text": "The parent section text.",
            },
            {
                "id": "fedcba9876543210",
                "docId": "doc-1",
                "version": 1,
                "sectionPath": ["1 Introduction"],
                "part": 1,
                "partCount": 2,
                "isParent": False,
                "parentId": "0123456789abcdef",
                "prevId": None,
                "nextId": None,
                "pageStart": 1,
                "pageEnd": 2,
                "text": "A child chunk with synthetic content.",
            },
        ],
    }
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def job_body(  # noqa: PLR0913 - a test body builder
    *,
    doc_id: str = "doc-1",
    version: int = 1,
    tenant: str = "acme",
    step: str = "REDACT",
    source_key: str = "extract/doc-1/1/chunks.json",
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
