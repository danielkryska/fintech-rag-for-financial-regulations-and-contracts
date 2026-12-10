from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Any

from rag.bff.routes.dispatch import handle_http
from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.contracts.dtos import ChunkPassage

CHUNK = "0000000000000001"


class StubChunks:
    def __init__(
        self,
        *,
        error: Exception | None = None,
        passage: ChunkPassage | None = None,
    ) -> None:
        self.error = error
        self.passage = passage or ChunkPassage(
            chunkId=CHUNK,
            docId="doc-1",
            title="Liability",
            pageStart=3,
            pageEnd=3,
            text="The supplier shall not be liable for <Person_17>.",
        )
        self.calls: list[tuple[str, str]] = []

    async def get(self, chunk_id: str, user_id: str) -> ChunkPassage:
        self.calls.append((chunk_id, user_id))
        if self.error is not None:
            raise self.error
        return self.passage


@dataclass
class FakeApplication:
    intake: Any = None
    feedback: Any = None
    chunks: StubChunks | None = None
    cors_allow_origin: str | None = None


def _event(
    chunk_id: str = CHUNK,
    *,
    user_id: str | None = "u-1017",
) -> dict[str, Any]:
    request_context: dict[str, Any] = {"requestId": "req-1"}
    if user_id is not None:
        request_context["authorizer"] = {"userId": user_id, "tenant": "acme"}
    return {
        "httpMethod": "GET",
        "resource": "/chunks/{chunkId}",
        "path": f"/chunks/{chunk_id}",
        "pathParameters": {"chunkId": chunk_id},
        "headers": {"Authorization": "Bearer caller-token"},
        "requestContext": request_context,
        "body": None,
        "isBase64Encoded": False,
    }


def _call(
    event: dict[str, Any],
    service: StubChunks,
) -> tuple[int, dict[str, Any]]:
    response = asyncio.run(handle_http(event, FakeApplication(chunks=service)))
    body = json.loads(response["body"]) if response["body"] else {}
    return response["statusCode"], body


def test_an_entitled_caller_gets_200_and_the_passage() -> None:
    service = StubChunks()

    status, body = _call(_event(), service)

    assert status == 200
    assert body["chunkId"] == CHUNK
    assert body["docId"] == "doc-1"
    assert body["title"] == "Liability"
    assert "<Person_17>" in body["text"]
    assert service.calls == [(CHUNK, "u-1017")]


def test_a_missing_authorizer_is_401() -> None:
    status, body = _call(_event(user_id=None), StubChunks())

    assert status == 401
    assert body["errorCode"] == "INVALID_TOKEN"


def test_a_malformed_chunk_id_is_404() -> None:
    service = StubChunks()

    status, body = _call(_event(chunk_id="not-a-chunk"), service)

    assert status == 404
    assert body["errorCode"] == "NOT_FOUND"
    assert service.calls == []


def test_another_tenant_or_group_is_404() -> None:
    service = StubChunks(error=PermanentError(ErrorCode.NOT_FOUND, "missing"))

    status, body = _call(_event(), service)

    assert status == 404
    assert body["errorCode"] == "NOT_FOUND"


def test_a_chunk_store_failure_is_503() -> None:
    service = StubChunks(error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "down"))

    status, body = _call(_event(), service)

    assert status == 503
    assert body["errorCode"] == "DEPENDENCY_UNAVAILABLE"


def test_the_route_is_derived_from_the_path_when_resource_is_absent() -> None:
    service = StubChunks()
    event = _event()
    event["resource"] = None

    status, body = _call(event, service)

    assert status == 200
    assert body["chunkId"] == CHUNK
