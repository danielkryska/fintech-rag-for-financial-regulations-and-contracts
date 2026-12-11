from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import pytest
from boto3.dynamodb.types import TypeSerializer
from botocore.exceptions import ClientError
from context_fakes import MSG_ID

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.messaging import OutgoingMessage
from rag.commons.uow import AuditEntry
from rag.context_builder.repositories.audit import ContextAuditRepository, audit_key
from rag.context_builder.repositories.chunks import ContextChunkRepository
from rag.context_builder.repositories.pii_registry import PiiRegistryRepository
from rag.context_builder.repositories.queue import AnswerQueueRepository

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
C1 = "0000000000000001"
P1 = "000000000000000a"


def _client_error(code: str, status: int = 500) -> ClientError:
    return ClientError(
        {
            "Error": {"Code": code, "Message": "synthetic"},
            "ResponseMetadata": {"HTTPStatusCode": status},
        },
        "Operation",
    )


def _raw(
    chunk_id: str,
    *,
    parent_id: str | None = P1,
    text: str = "Body text",
    tenant: str = "acme",
) -> dict[str, Any]:
    values: dict[str, Any] = {
        "PK": f"C#{chunk_id}",
        "chunkId": chunk_id,
        "tenant": tenant,
        "text": text,
        "sectionPath": ["1 Introduction", "Liability"],
        "pageStart": 3,
        "pageEnd": 4,
        "aclGroups": ["/acme/geneva"],
        "docClass": "regulated",
    }
    if parent_id is not None:
        values["parentId"] = parent_id
    serializer = TypeSerializer()
    return {name: serializer.serialize(value) for name, value in values.items()}


class FakeDynamo:
    def __init__(self, responses: list[dict[str, Any]], *, error: Exception | None = None) -> None:
        self.responses = responses
        self.error = error
        self.calls: list[dict[str, Any]] = []

    async def __aenter__(self) -> FakeDynamo:
        return self

    async def __aexit__(self, *args: object) -> bool:
        return False

    async def batch_get_item(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return self.responses.pop(0)

    async def put_object(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return {}

    async def send_message(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return {}


class FakeSession:
    def __init__(self, client: FakeDynamo) -> None:
        self._client = client

    def client(self, service_name: str, **overrides: Any) -> FakeDynamo:
        return self._client


def _chunks(client: FakeDynamo) -> ContextChunkRepository:
    return ContextChunkRepository(FakeSession(client), "rag-chunks")  # type: ignore[arg-type]


def test_chunk_get_many_keys_by_chunk_prefix_and_parses_items() -> None:
    client = FakeDynamo([{"Responses": {"rag-chunks": [_raw(C1), _raw(P1, parent_id=None)]}}])

    items = asyncio.run(_chunks(client).get_many([C1, P1]))

    assert set(items) == {C1, P1}
    item = items[C1]
    assert item.tenant == "acme"
    assert item.text == "Body text"
    assert item.section_path == ("1 Introduction", "Liability")
    assert item.page_start == 3
    assert item.page_end == 4
    assert item.acl_groups == ("/acme/geneva",)
    assert items[P1].parent_id is None
    request = client.calls[0]["RequestItems"]["rag-chunks"]
    assert request["ConsistentRead"] is True
    assert request["Keys"] == [{"PK": {"S": f"C#{C1}"}}, {"PK": {"S": f"C#{P1}"}}]


def test_unprocessed_keys_are_retried_once() -> None:
    pending = {"rag-chunks": {"Keys": [{"PK": {"S": f"C#{C1}"}}]}}
    client = FakeDynamo(
        [
            {"Responses": {}, "UnprocessedKeys": pending},
            {"Responses": {"rag-chunks": [_raw(C1)]}},
        ]
    )

    items = asyncio.run(_chunks(client).get_many([C1]))

    assert set(items) == {C1}
    assert len(client.calls) == 2


def test_persistent_unprocessed_keys_are_transient() -> None:
    pending = {"rag-chunks": {"Keys": [{"PK": {"S": f"C#{C1}"}}]}}
    client = FakeDynamo([{"UnprocessedKeys": pending}, {"UnprocessedKeys": pending}])

    with pytest.raises(TransientError):
        asyncio.run(_chunks(client).get_many([C1]))


def test_an_empty_id_list_does_not_call_dynamodb() -> None:
    client = FakeDynamo([])

    assert asyncio.run(_chunks(client).get_many([])) == {}
    assert client.calls == []


def test_a_chunk_store_failure_is_transient() -> None:
    client = FakeDynamo([], error=_client_error("InternalServerError"))

    with pytest.raises(TransientError):
        asyncio.run(_chunks(client).get_many([C1]))


def test_a_malformed_chunk_item_is_transient() -> None:
    client = FakeDynamo([{"Responses": {"rag-chunks": [{"PK": {"S": f"C#{C1}"}}]}}])

    with pytest.raises(TransientError):
        asyncio.run(_chunks(client).get_many([C1]))


def test_a_non_object_chunk_item_is_transient() -> None:
    client = FakeDynamo([{"Responses": {"rag-chunks": ["not-a-dict"]}}])

    with pytest.raises(TransientError):
        asyncio.run(_chunks(client).get_many([C1]))


def _audit(client: Any) -> ContextAuditRepository:
    return ContextAuditRepository(FakeSession(client), "rag-audit")  # type: ignore[arg-type]


def _entry() -> AuditEntry:
    return AuditEntry(
        tenant="acme",
        stage="context",
        outcome="ok",
        msg_id=MSG_ID,
        actor_id="u-1042",
        counts={"passagesUsed": 1},
        occurred_at=NOW,
    )


def test_the_audit_key_follows_the_adr_template() -> None:
    assert audit_key("acme", MSG_ID, NOW) == f"audit/acme/2026/12/09/{MSG_ID}/context/1.json"


def test_the_audit_entry_is_written_insert_if_absent() -> None:
    client = FakeDynamo([])

    asyncio.run(_audit(client).write(_entry()))

    kwargs = client.calls[0]
    assert kwargs["Key"] == f"audit/acme/2026/12/09/{MSG_ID}/context/1.json"
    assert kwargs["IfNoneMatch"] == "*"


def test_an_existing_audit_entry_is_success() -> None:
    client = FakeDynamo([], error=_client_error("PreconditionFailed", 412))

    asyncio.run(_audit(client).write(_entry()))


def test_an_audit_store_failure_is_transient() -> None:
    client = FakeDynamo([], error=_client_error("InternalServerError"))

    with pytest.raises(TransientError):
        asyncio.run(_audit(client).write(_entry()))


def test_an_audit_entry_without_a_message_id_is_rejected() -> None:
    entry = AuditEntry(tenant="acme", stage="context", occurred_at=NOW)

    with pytest.raises(PermanentError):
        asyncio.run(_audit(FakeDynamo([])).write(entry))


def _queue(client: Any, url: str = "http://queue/rag-answer.fifo") -> AnswerQueueRepository:
    return AnswerQueueRepository(FakeSession(client), url)  # type: ignore[arg-type]


def test_the_answer_message_carries_group_dedup_and_token() -> None:
    client = FakeDynamo([])
    message = OutgoingMessage(
        queue="rag-answer.fifo",
        body={"msgId": MSG_ID},
        group_id=MSG_ID,
        dedup_id=MSG_ID,
        attributes={"Authorization": "Bearer answer-token"},
    )

    asyncio.run(_queue(client).send(message))

    kwargs = client.calls[0]
    assert kwargs["QueueUrl"].endswith("rag-answer.fifo")
    assert kwargs["MessageGroupId"] == MSG_ID
    assert kwargs["MessageDeduplicationId"] == MSG_ID
    assert kwargs["MessageAttributes"]["Authorization"]["StringValue"] == "Bearer answer-token"


def test_a_missing_answer_queue_url_is_a_configuration_error() -> None:
    with pytest.raises(PermanentError) as raised:
        asyncio.run(
            _queue(FakeDynamo([]), "").send(OutgoingMessage(queue="rag-answer.fifo", body={}))
        )

    assert raised.value.code is ErrorCode.CONFIGURATION


def test_an_answer_queue_failure_is_transient() -> None:
    client = FakeDynamo([], error=_client_error("ServiceUnavailable"))

    with pytest.raises(TransientError):
        asyncio.run(_queue(client).send(OutgoingMessage(queue="rag-answer.fifo", body={})))


class FakeBlock:
    def __init__(
        self,
        values: dict[str, str],
        *,
        error: Exception | None = None,
    ) -> None:
        self.values = values
        self.error = error
        self.calls: list[tuple[str, str]] = []

    async def decrypt(self, tenant: str, block: str) -> dict[str, str]:
        self.calls.append((tenant, block))
        if self.error is not None:
            raise self.error
        return dict(self.values)


class FakeRegistry:
    def __init__(
        self,
        entities: dict[str, str],
        values: dict[str, str],
        *,
        plaintext_errors: dict[str, Exception] | None = None,
    ) -> None:
        self.entities = entities
        self.values = values
        self.plaintext_errors = dict(plaintext_errors or {})
        self.placeholder_calls: list[str] = []
        self.plaintext_calls: list[str] = []

    async def get_entity_id_for_placeholder(self, tenant: str, placeholder: str) -> str | None:
        self.placeholder_calls.append(placeholder)
        return self.entities.get(placeholder)

    async def get_plaintext(self, tenant: str, entity_id: str) -> str | None:
        self.plaintext_calls.append(entity_id)
        error = self.plaintext_errors.get(entity_id)
        if error is not None:
            raise error
        return self.values.get(entity_id)


def _pii(block: FakeBlock, registry: FakeRegistry) -> PiiRegistryRepository:
    return PiiRegistryRepository(
        object(),  # type: ignore[arg-type]
        table_name="rag-pii-map",
        key_alias="alias/rag-pii-map",
        block=block,  # type: ignore[arg-type]
        registry=registry,  # type: ignore[arg-type]
    )


def test_pii_resolution_combines_temporary_and_corpus_values() -> None:
    block = FakeBlock({"<Person_t1>": "Jan"})
    registry = FakeRegistry({"Person_17": "e-17"}, {"e-17": "Anna"})
    repository = _pii(block, registry)

    values = asyncio.run(
        repository.resolve(
            "acme",
            ["<Person_t1>", "<Person_17>", "<Unknown_9>"],
            "BLOCK",
            corpus_keys=["<Person_17>", "<Unknown_9>"],
        )
    )

    assert values == {"<Person_t1>": "Jan", "<Person_17>": "Anna"}
    assert block.calls == [("acme", "BLOCK")]
    assert registry.placeholder_calls == ["Person_17", "Unknown_9"]
    assert registry.plaintext_calls == ["e-17"]


def test_a_question_only_corpus_key_is_not_resolved() -> None:
    block = FakeBlock({})
    registry = FakeRegistry({"Person_17": "e-17", "Person_99": "e-99"}, {"e-17": "Anna"})
    repository = _pii(block, registry)

    values = asyncio.run(
        repository.resolve(
            "acme",
            ["<Person_17>", "<Person_99>"],
            "",
            corpus_keys=["<Person_17>"],
        )
    )

    assert values == {"<Person_17>": "Anna"}
    assert registry.placeholder_calls == ["Person_17"]


def test_a_temporary_key_resolves_even_when_it_is_not_in_a_passage() -> None:
    block = FakeBlock({"<Person_t1>": "Jan"})
    repository = _pii(block, FakeRegistry({}, {}))

    values = asyncio.run(
        repository.resolve(
            "acme",
            ["<Person_t1>"],
            "BLOCK",
            corpus_keys=[],
        )
    )

    assert values == {"<Person_t1>": "Jan"}


def test_a_decryption_failure_degrades_to_the_corpus_only() -> None:
    block = FakeBlock(
        {},
        error=PermanentError(ErrorCode.VALIDATION_FAILED, "the PII block is malformed"),
    )
    registry = FakeRegistry({"Person_17": "e-17"}, {"e-17": "Anna"})
    repository = _pii(block, registry)

    values = asyncio.run(
        repository.resolve(
            "acme",
            ["<Person_t1>", "<Person_17>"],
            "MALFORMED",
            corpus_keys=["<Person_17>"],
        )
    )

    assert values == {"<Person_17>": "Anna"}


def test_a_transient_block_decrypt_failure_redrives() -> None:
    block = FakeBlock(
        {},
        error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "the PII key is unavailable"),
    )
    repository = _pii(block, FakeRegistry({}, {}))

    with pytest.raises(TransientError):
        asyncio.run(repository.resolve("acme", ["<Person_t1>"], "BLOCK"))


def test_a_permanent_block_decrypt_failure_leaves_temporary_placeholders() -> None:
    block = FakeBlock(
        {},
        error=PermanentError(ErrorCode.VALIDATION_FAILED, "the PII block is malformed"),
    )
    repository = _pii(block, FakeRegistry({}, {}))

    values = asyncio.run(repository.resolve("acme", ["<Person_t1>"], "MALFORMED"))

    assert values == {}


def test_a_registry_value_decryption_failure_degrades_to_a_placeholder() -> None:
    registry = FakeRegistry(
        {"Person_17": "e-17"},
        {"e-17": "Anna"},
        plaintext_errors={
            "e-17": PermanentError(ErrorCode.VALIDATION_FAILED, "the PII key cannot be used")
        },
    )
    repository = _pii(FakeBlock({}), registry)

    values = asyncio.run(
        repository.resolve("acme", ["<Person_17>"], "", corpus_keys=["<Person_17>"])
    )

    assert values == {}


def test_a_registry_store_outage_stays_transient() -> None:
    registry = FakeRegistry(
        {"Person_17": "e-17"},
        {"e-17": "Anna"},
        plaintext_errors={
            "e-17": TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "the registry is unavailable")
        },
    )
    repository = _pii(FakeBlock({}), registry)

    with pytest.raises(TransientError):
        asyncio.run(repository.resolve("acme", ["<Person_17>"], "", corpus_keys=["<Person_17>"]))


def test_a_non_contract_placeholder_is_not_looked_up() -> None:
    registry = FakeRegistry({"word_word": "e-1"}, {"e-1": "value"})

    values = asyncio.run(
        _pii(FakeBlock({}), registry).resolve(
            "acme",
            ["<word_word>"],
            "",
            corpus_keys=["<word_word>"],
        )
    )

    assert values == {}
    assert registry.placeholder_calls == []


def test_pii_resolution_with_no_keys_skips_the_block() -> None:
    block = FakeBlock({"<Person_t1>": "Jan"})
    repository = _pii(block, FakeRegistry({}, {}))

    assert asyncio.run(repository.resolve("acme", [], "BLOCK")) == {}
    assert block.calls == []


def test_an_empty_block_still_resolves_corpus_keys() -> None:
    block = FakeBlock({})
    registry = FakeRegistry({"Person_17": "e-17"}, {"e-17": "Anna"})
    repository = _pii(block, registry)

    values = asyncio.run(
        repository.resolve("acme", ["<Person_17>"], "", corpus_keys=["<Person_17>"])
    )

    assert values == {"<Person_17>": "Anna"}
    assert block.calls == []


def test_a_non_placeholder_key_is_not_looked_up() -> None:
    registry = FakeRegistry({}, {})

    values = asyncio.run(_pii(FakeBlock({}), registry).resolve("acme", ["plain"], ""))

    assert values == {}
    assert registry.placeholder_calls == []
