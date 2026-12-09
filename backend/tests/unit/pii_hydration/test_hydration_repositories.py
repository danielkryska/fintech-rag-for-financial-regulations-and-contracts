from __future__ import annotations

import asyncio
import base64
import json
from datetime import UTC, datetime
from typing import Any

import pytest
from botocore.exceptions import ClientError
from hydration_fakes import MSG_ID

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.messaging import OutgoingMessage
from rag.commons.uow import AuditEntry
from rag.pii_hydration.repositories.audit import PiiHydrationAuditRepository, audit_key
from rag.pii_hydration.repositories.pii_block import PiiBlockRepository
from rag.pii_hydration.repositories.queue import QueryPrepQueueRepository

DATA_KEY = b"k" * 32
NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)


def _client_error(code: str, status: int = 500) -> ClientError:
    return ClientError(
        {
            "Error": {"Code": code, "Message": "synthetic"},
            "ResponseMetadata": {"HTTPStatusCode": status},
        },
        "Operation",
    )


class FakeClient:
    def __init__(self, **behaviour: Any) -> None:
        self.behaviour = behaviour
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def __aenter__(self) -> FakeClient:
        return self

    async def __aexit__(self, *args: object) -> bool:
        return False

    def _raise(self, operation: str) -> None:
        error = self.behaviour.get(f"{operation}_error")
        if error is not None:
            raise error

    async def generate_data_key(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("generate_data_key", kwargs))
        self._raise("generate")
        return {"Plaintext": DATA_KEY, "CiphertextBlob": b"wrapped-key"}

    async def decrypt(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("decrypt", kwargs))
        self._raise("decrypt")
        return {"Plaintext": DATA_KEY}

    async def put_object(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("put_object", kwargs))
        self._raise("put")
        return {}

    async def send_message(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("send_message", kwargs))
        self._raise("send")
        return {}


class FakeSession:
    def __init__(self, client: FakeClient) -> None:
        self._client = client

    def client(self, service_name: str, **overrides: Any) -> FakeClient:
        return self._client


def _block(client: FakeClient) -> PiiBlockRepository:
    return PiiBlockRepository(FakeSession(client), "alias/rag-pii-map")  # type: ignore[arg-type]


def test_pii_block_round_trips_temporary_values() -> None:
    client = FakeClient()
    repository = _block(client)
    values = {"<Person_t1>": "Jan Kowalski", "<Iban_t1>": "CH93 0076 2011 6238 5295 7"}

    block = asyncio.run(repository.encrypt("acme", values))
    decrypted = asyncio.run(repository.decrypt("acme", block))

    assert decrypted == values
    envelope = json.loads(block)
    assert envelope["v"] == 1
    assert envelope["alg"] == "AES-256-GCM"
    assert envelope["tenant"] == "acme"
    assert set(envelope) == {"v", "alg", "tenant", "nonce", "ciphertext", "wrappedKey"}
    assert client.calls[0][1]["EncryptionContext"] == {"tenant": "acme"}
    assert client.calls[1][1]["EncryptionContext"] == {"tenant": "acme"}


def test_an_empty_pii_block_is_the_empty_string() -> None:
    repository = _block(FakeClient())

    assert asyncio.run(repository.encrypt("acme", {})) == ""
    assert asyncio.run(repository.decrypt("acme", "")) == {}


def test_a_block_cannot_be_moved_to_another_tenant() -> None:
    client = FakeClient()
    repository = _block(client)
    block = asyncio.run(repository.encrypt("acme", {"<Person_t1>": "Jan Kowalski"}))
    envelope = json.loads(block)
    envelope["tenant"] = "other-tenant"

    with pytest.raises(PermanentError) as raised:
        asyncio.run(repository.decrypt("acme", json.dumps(envelope)))

    assert raised.value.code is ErrorCode.VALIDATION_FAILED
    assert len(client.calls) == 1


def test_a_malformed_block_is_rejected() -> None:
    repository = _block(FakeClient())

    with pytest.raises(PermanentError):
        asyncio.run(repository.decrypt("acme", "not-json"))


def test_a_kms_throttle_is_transient() -> None:
    repository = _block(FakeClient(generate_error=_client_error("ThrottlingException")))

    with pytest.raises(TransientError):
        asyncio.run(repository.encrypt("acme", {"<Person_t1>": "Jan Kowalski"}))


def test_a_kms_access_denial_is_forbidden() -> None:
    repository = _block(FakeClient(generate_error=_client_error("AccessDeniedException", 403)))

    with pytest.raises(PermanentError) as raised:
        asyncio.run(repository.encrypt("acme", {"<Person_t1>": "Jan Kowalski"}))

    assert raised.value.code is ErrorCode.FORBIDDEN


def test_a_kms_response_without_a_data_key_is_transient() -> None:
    class EmptyKms(FakeClient):
        async def generate_data_key(self, **kwargs: Any) -> dict[str, Any]:
            self.calls.append(("generate_data_key", kwargs))
            return {}

    with pytest.raises(TransientError):
        asyncio.run(_block(EmptyKms()).encrypt("acme", {"<Person_t1>": "Jan Kowalski"}))


def test_a_kms_decrypt_failure_is_transient() -> None:
    client = FakeClient()
    repository = _block(client)
    block = asyncio.run(repository.encrypt("acme", {"<Person_t1>": "Jan Kowalski"}))
    client.behaviour["decrypt_error"] = _client_error("ThrottlingException")

    with pytest.raises(TransientError):
        asyncio.run(repository.decrypt("acme", block))


def test_a_kms_decrypt_denial_is_forbidden() -> None:
    client = FakeClient()
    repository = _block(client)
    block = asyncio.run(repository.encrypt("acme", {"<Person_t1>": "Jan Kowalski"}))
    client.behaviour["decrypt_error"] = _client_error("AccessDeniedException", 403)

    with pytest.raises(PermanentError) as raised:
        asyncio.run(repository.decrypt("acme", block))

    assert raised.value.code is ErrorCode.FORBIDDEN


def test_a_tampered_ciphertext_is_rejected() -> None:
    client = FakeClient()
    repository = _block(client)
    block = asyncio.run(repository.encrypt("acme", {"<Person_t1>": "Jan Kowalski"}))
    envelope = json.loads(block)
    envelope["ciphertext"] = base64.b64encode(b"tampered ciphertext").decode("ascii")

    with pytest.raises(PermanentError) as raised:
        asyncio.run(repository.decrypt("acme", json.dumps(envelope)))

    assert raised.value.code is ErrorCode.VALIDATION_FAILED


def test_the_audit_key_follows_the_adr_template() -> None:
    key = audit_key("acme", MSG_ID, NOW)

    assert key == f"audit/acme/2026/12/09/{MSG_ID}/pii-hydration/1.json"


def _audit(client: FakeClient) -> PiiHydrationAuditRepository:
    return PiiHydrationAuditRepository(FakeSession(client), "rag-audit")  # type: ignore[arg-type]


def _entry() -> AuditEntry:
    return AuditEntry(
        tenant="acme",
        stage="pii-hydration",
        outcome="ok",
        msg_id=MSG_ID,
        actor_id="u-1042",
        counts={"Person": 1, "inReview": 0},
        occurred_at=NOW,
    )


def test_the_audit_entry_is_written_insert_if_absent() -> None:
    client = FakeClient()

    asyncio.run(_audit(client).write(_entry()))

    operation, kwargs = client.calls[0]
    assert operation == "put_object"
    assert kwargs["Bucket"] == "rag-audit"
    assert kwargs["Key"] == f"audit/acme/2026/12/09/{MSG_ID}/pii-hydration/1.json"
    assert kwargs["IfNoneMatch"] == "*"


def test_an_existing_audit_entry_is_success() -> None:
    client = FakeClient(put_error=_client_error("PreconditionFailed", 412))

    asyncio.run(_audit(client).write(_entry()))


def test_an_audit_store_failure_is_transient() -> None:
    client = FakeClient(put_error=_client_error("InternalServerError"))

    with pytest.raises(TransientError):
        asyncio.run(_audit(client).write(_entry()))


def test_an_audit_entry_without_a_message_id_is_rejected() -> None:
    entry = AuditEntry(tenant="acme", stage="pii-hydration", occurred_at=NOW)

    with pytest.raises(PermanentError):
        asyncio.run(_audit(FakeClient()).write(entry))


def _queue(client: FakeClient, url: str = "http://queue/rag-query-prep.fifo"):
    return QueryPrepQueueRepository(FakeSession(client), url)  # type: ignore[arg-type]


def test_the_query_prep_message_carries_group_dedup_and_token() -> None:
    client = FakeClient()
    message = OutgoingMessage(
        queue="rag-query-prep.fifo",
        body={"msgId": MSG_ID},
        group_id=MSG_ID,
        dedup_id=MSG_ID,
        attributes={"Authorization": "Bearer query-prep-token"},
    )

    asyncio.run(_queue(client).send(message))

    kwargs = client.calls[0][1]
    assert kwargs["QueueUrl"].endswith("rag-query-prep.fifo")
    assert kwargs["MessageGroupId"] == MSG_ID
    assert kwargs["MessageDeduplicationId"] == MSG_ID
    assert kwargs["MessageAttributes"]["Authorization"]["StringValue"] == (
        "Bearer query-prep-token"
    )


def test_a_missing_query_prep_url_is_a_configuration_error() -> None:
    with pytest.raises(PermanentError) as raised:
        asyncio.run(
            _queue(FakeClient(), "").send(OutgoingMessage(queue="rag-query-prep.fifo", body={}))
        )

    assert raised.value.code is ErrorCode.CONFIGURATION


def test_a_query_prep_queue_failure_is_transient() -> None:
    client = FakeClient(send_error=_client_error("ServiceUnavailable"))

    with pytest.raises(TransientError):
        asyncio.run(_queue(client).send(OutgoingMessage(queue="rag-query-prep.fifo", body={})))
