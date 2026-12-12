from __future__ import annotations

import asyncio
from typing import Any

import pytest
from botocore.exceptions import ClientError

from rag.commons.errors import TransientError
from rag.query_prep.repositories.glossary import (
    GlossaryRepository,
    glossary_item,
    glossary_keys,
)

TABLE = "rag-glossary"


def _client_error(code: str, status: int = 500) -> ClientError:
    return ClientError(
        {
            "Error": {"Code": code, "Message": "synthetic"},
            "ResponseMetadata": {"HTTPStatusCode": status},
        },
        "Operation",
    )


class FakeClient:
    def __init__(
        self,
        *,
        responses: dict[str, list[dict[str, Any]]] | None = None,
        unprocessed: bool = False,
        error: Exception | None = None,
    ) -> None:
        self.responses = responses or {}
        self.unprocessed = unprocessed
        self.error = error
        self.batch_calls: list[dict[str, Any]] = []
        self.put_calls: list[dict[str, Any]] = []

    async def __aenter__(self) -> FakeClient:
        return self

    async def __aexit__(self, *args: object) -> bool:
        return False

    async def batch_get_item(self, **kwargs: Any) -> dict[str, Any]:
        self.batch_calls.append(kwargs)
        if self.error is not None:
            raise self.error
        requested = kwargs["RequestItems"][TABLE]["Keys"]
        found = [item for key in requested for item in self.responses.get(key["acronym"]["S"], [])]
        response: dict[str, Any] = {"Responses": {TABLE: found}}
        if self.unprocessed:
            response["UnprocessedKeys"] = {TABLE: {"Keys": requested}}
        return response

    async def put_item(self, **kwargs: Any) -> dict[str, Any]:
        self.put_calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return {}


class FakeSession:
    def __init__(self, client: FakeClient) -> None:
        self._client = client

    def client(self, service_name: str, **overrides: Any) -> FakeClient:
        return self._client


def _repository(client: FakeClient, *, version: int = 1) -> GlossaryRepository:
    return GlossaryRepository(
        FakeSession(client),  # type: ignore[arg-type]
        TABLE,
        version=version,
    )


def _item(acronym: str, definition: str, version: int = 1) -> dict[str, Any]:
    return {
        "version": {"N": str(version)},
        "acronym": {"S": acronym},
        "definition": {"S": definition},
    }


def test_glossary_keys_use_the_version_and_acronym_sort_key() -> None:
    assert glossary_keys(1, ("LCR", "KYC")) == [
        {"version": {"N": "1"}, "acronym": {"S": "LCR"}},
        {"version": {"N": "1"}, "acronym": {"S": "KYC"}},
    ]


def test_glossary_item_matches_the_table_shape() -> None:
    assert glossary_item(1, "LCR", "Liquidity Coverage Ratio") == _item(
        "LCR", "Liquidity Coverage Ratio"
    )


def test_a_batch_read_returns_the_matching_entries() -> None:
    client = FakeClient(responses={"LCR": [_item("LCR", "Liquidity Coverage Ratio")]})
    repository = _repository(client)

    entries = asyncio.run(repository.get_entries(("LCR", "UNKNOWN")))

    assert entries == {"LCR": "Liquidity Coverage Ratio"}
    request = client.batch_calls[0]["RequestItems"][TABLE]
    assert request["Keys"] == glossary_keys(1, ("LCR", "UNKNOWN"))


def test_duplicate_acronyms_are_read_once() -> None:
    client = FakeClient(responses={"LCR": [_item("LCR", "Liquidity Coverage Ratio")]})
    repository = _repository(client)

    asyncio.run(repository.get_entries(("LCR", "LCR")))

    request = client.batch_calls[0]["RequestItems"][TABLE]
    assert request["Keys"] == glossary_keys(1, ("LCR",))


def test_an_empty_request_skips_the_network() -> None:
    client = FakeClient()
    repository = _repository(client)

    assert asyncio.run(repository.get_entries(())) == {}
    assert client.batch_calls == []


def test_a_second_read_within_the_ttl_is_cached() -> None:
    client = FakeClient(responses={"LCR": [_item("LCR", "Liquidity Coverage Ratio")]})
    repository = _repository(client)

    first = asyncio.run(repository.get_entries(("LCR",)))
    second = asyncio.run(repository.get_entries(("LCR",)))

    assert first == second == {"LCR": "Liquidity Coverage Ratio"}
    assert len(client.batch_calls) == 1


def test_a_new_acronym_after_a_cached_read_is_fetched() -> None:
    client = FakeClient(
        responses={
            "LCR": [_item("LCR", "Liquidity Coverage Ratio")],
            "KYC": [_item("KYC", "Know Your Customer")],
        }
    )
    repository = _repository(client)

    asyncio.run(repository.get_entries(("LCR",)))
    entries = asyncio.run(repository.get_entries(("LCR", "KYC")))

    assert entries == {
        "LCR": "Liquidity Coverage Ratio",
        "KYC": "Know Your Customer",
    }
    assert len(client.batch_calls) == 2
    assert client.batch_calls[1]["RequestItems"][TABLE]["Keys"] == glossary_keys(1, ("KYC",))


def test_unprocessed_keys_are_transient() -> None:
    client = FakeClient(unprocessed=True)
    repository = _repository(client)

    with pytest.raises(TransientError):
        asyncio.run(repository.get_entries(("LCR",)))


def test_a_store_failure_is_transient() -> None:
    client = FakeClient(error=_client_error("InternalServerError"))
    repository = _repository(client)

    with pytest.raises(TransientError):
        asyncio.run(repository.get_entries(("LCR",)))


def test_put_entries_writes_every_item() -> None:
    client = FakeClient()
    repository = _repository(client)

    written = asyncio.run(
        repository.put_entries({"LCR": "Liquidity Coverage Ratio", "KYC": "Know Your Customer"})
    )

    assert written == 2
    tables = {call["TableName"] for call in client.put_calls}
    assert tables == {TABLE}
    items = {call["Item"]["acronym"]["S"]: call["Item"] for call in client.put_calls}
    assert items["LCR"]["version"] == {"N": "1"}
    assert items["LCR"]["definition"] == {"S": "Liquidity Coverage Ratio"}


def test_a_write_failure_is_transient() -> None:
    client = FakeClient(error=_client_error("InternalServerError"))
    repository = _repository(client)

    with pytest.raises(TransientError):
        asyncio.run(repository.put_entries({"LCR": "Liquidity Coverage Ratio"}))
