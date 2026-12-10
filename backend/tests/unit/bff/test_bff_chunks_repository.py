from __future__ import annotations

import asyncio
from typing import Any

import pytest
from boto3.dynamodb.types import TypeSerializer
from botocore.exceptions import ClientError

from rag.bff.repositories.chunks import ChunksRepository
from rag.commons.errors import ErrorCode, TransientError

CHUNK = "0000000000000001"


def _client_error(code: str, status: int = 500) -> ClientError:
    return ClientError(
        {
            "Error": {"Code": code, "Message": "synthetic"},
            "ResponseMetadata": {"HTTPStatusCode": status},
        },
        "Operation",
    )


def _raw() -> dict[str, Any]:
    values: dict[str, Any] = {
        "PK": f"C#{CHUNK}",
        "chunkId": CHUNK,
        "docId": "doc-1",
        "tenant": "acme",
        "text": "The supplier shall not be liable for <Person_17>.",
        "sectionPath": ["1 Introduction", "Liability"],
        "pageStart": 3,
        "pageEnd": 4,
        "aclGroups": ["/acme/geneva"],
        "docClass": "regulated",
    }
    serializer = TypeSerializer()
    return {name: serializer.serialize(value) for name, value in values.items()}


class FakeClient:
    def __init__(
        self,
        *,
        item: dict[str, Any] | None = None,
        error: Exception | None = None,
    ) -> None:
        self.item = item
        self.error = error
        self.calls: list[dict[str, Any]] = []

    async def __aenter__(self) -> FakeClient:
        return self

    async def __aexit__(self, *args: object) -> bool:
        return False

    async def get_item(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return {"Item": self.item} if self.item is not None else {}


class FakeSession:
    def __init__(self, client: FakeClient) -> None:
        self._client = client

    def client(self, service_name: str, **overrides: Any) -> FakeClient:
        return self._client


def _repository(client: FakeClient) -> ChunksRepository:
    return ChunksRepository(FakeSession(client), "rag-chunks")  # type: ignore[arg-type]


def test_a_chunk_is_read_by_id_and_parsed() -> None:
    client = FakeClient(item=_raw())

    record = asyncio.run(_repository(client).get(CHUNK))

    assert record is not None
    assert record.chunk_id == CHUNK
    assert record.doc_id == "doc-1"
    assert record.tenant == "acme"
    assert record.section_path == ("1 Introduction", "Liability")
    assert record.page_start == 3
    assert record.page_end == 4
    assert record.acl_groups == ("/acme/geneva",)
    assert record.doc_class == "regulated"
    assert client.calls[0]["Key"] == {"PK": {"S": f"C#{CHUNK}"}}
    assert client.calls[0]["ConsistentRead"] is True


def test_a_missing_chunk_is_none() -> None:
    assert asyncio.run(_repository(FakeClient()).get(CHUNK)) is None


def test_a_chunk_store_failure_is_transient() -> None:
    client = FakeClient(error=_client_error("InternalServerError"))

    with pytest.raises(TransientError) as raised:
        asyncio.run(_repository(client).get(CHUNK))

    assert raised.value.code is ErrorCode.DEPENDENCY_UNAVAILABLE


def test_a_malformed_chunk_item_is_transient() -> None:
    client = FakeClient(item={"PK": {"S": f"C#{CHUNK}"}})

    with pytest.raises(TransientError):
        asyncio.run(_repository(client).get(CHUNK))
