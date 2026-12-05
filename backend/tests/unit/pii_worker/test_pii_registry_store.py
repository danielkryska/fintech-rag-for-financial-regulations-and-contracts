from __future__ import annotations

import asyncio
import base64
import logging
from typing import Any

import pytest
from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from botocore.exceptions import ClientError

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.pii_worker.business.models import EntityType
from rag.pii_worker.repositories.registry import NewEntity, RegistryEntity
from rag.pii_worker.repositories.registry_store import (
    DynamoEntityRegistryRepository,
    associated_data,
    encryption_context,
    entity_id_for,
    entity_sk,
    gsi1_pk,
    key_sk,
    tenant_pk,
)

DATA_KEY = bytes(range(32))
DESERIALIZER = TypeDeserializer()
SERIALIZER = TypeSerializer()


def _client_error(code: str, status: int) -> ClientError:
    return ClientError(
        {
            "Error": {"Code": code, "Message": "synthetic"},
            "ResponseMetadata": {"HTTPStatusCode": status},
        },
        "Operation",
    )


class FakeKmsClient:
    def __init__(self, *, error: Exception | None = None) -> None:
        self.error = error
        self.generate_calls: list[dict[str, Any]] = []
        self.decrypt_calls: list[dict[str, Any]] = []

    async def __aenter__(self) -> FakeKmsClient:
        return self

    async def __aexit__(self, *args: object) -> bool:
        return False

    async def generate_data_key(self, **kwargs: Any) -> dict[str, Any]:
        self.generate_calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return {"Plaintext": DATA_KEY, "CiphertextBlob": b"wrapped-data-key"}

    async def decrypt(self, **kwargs: Any) -> dict[str, Any]:
        self.decrypt_calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return {"Plaintext": DATA_KEY}


class FakeDynamoClient:
    def __init__(self) -> None:
        self.items: dict[tuple[str, str], dict[str, Any]] = {}
        self.query_calls: list[str] = []
        self.get_error: Exception | None = None
        self.put_error: Exception | None = None
        self.update_error: Exception | None = None
        self.query_error: Exception | None = None

    async def __aenter__(self) -> FakeDynamoClient:
        return self

    async def __aexit__(self, *args: object) -> bool:
        return False

    async def get_item(self, **kwargs: Any) -> dict[str, Any]:
        if self.get_error is not None:
            raise self.get_error
        key = kwargs["Key"]
        item = self.items.get((key["PK"]["S"], key["SK"]["S"]))
        return {"Item": item} if item is not None else {}

    async def put_item(self, **kwargs: Any) -> dict[str, Any]:
        if self.put_error is not None:
            raise self.put_error
        item = kwargs["Item"]
        key = (item["PK"]["S"], item["SK"]["S"])
        if kwargs.get("ConditionExpression") and key in self.items:
            raise _client_error("ConditionalCheckFailedException", 400)
        self.items[key] = item
        return {}

    async def update_item(self, **kwargs: Any) -> dict[str, Any]:
        if self.update_error is not None:
            raise self.update_error
        key = kwargs["Key"]
        identity = (key["PK"]["S"], key["SK"]["S"])
        existing = self.items.get(identity)
        current = int(existing["ordinal"]["N"]) if existing is not None else 0
        ordinal = current + 1
        self.items[identity] = {
            "PK": key["PK"],
            "SK": key["SK"],
            "ordinal": {"N": str(ordinal)},
        }
        return {"Attributes": {"ordinal": {"N": str(ordinal)}}}

    async def query(self, **kwargs: Any) -> dict[str, Any]:
        if self.query_error is not None:
            raise self.query_error
        target = kwargs["ExpressionAttributeValues"][":pk"]["S"]
        self.query_calls.append(target)
        items = [item for item in self.items.values() if item.get("GSI1PK", {}).get("S") == target]
        return {"Items": items}


class FakeSession:
    def __init__(self, dynamo: FakeDynamoClient, kms: FakeKmsClient) -> None:
        self.dynamo = dynamo
        self.kms = kms

    def client(self, service_name: str, **overrides: Any) -> Any:
        return self.dynamo if service_name == "dynamodb" else self.kms


def _repository(
    session: FakeSession,
    *,
    table_name: str = "rag-pii-map",
    key_alias: str = "alias/rag-pii-map",
) -> DynamoEntityRegistryRepository:
    return DynamoEntityRegistryRepository(
        session,  # type: ignore[arg-type]
        table_name=table_name,
        key_alias=key_alias,
    )


def _row(item: dict[str, Any]) -> dict[str, Any]:
    return {name: DESERIALIZER.deserialize(value) for name, value in item.items()}


def _person(name: str, *keys: str) -> NewEntity:
    return NewEntity(
        type=EntityType.PERSON,
        value=name,
        keys=frozenset(keys or ("person:ann", "person:mei")),
    )


def _entity_item(
    tenant: str,
    entity_id: str,
    placeholder: str,
    keys: frozenset[str],
) -> dict[str, Any]:
    return {
        name: SERIALIZER.serialize(value)
        for name, value in {
            "PK": tenant_pk(tenant),
            "SK": entity_sk(entity_id),
            "entityId": entity_id,
            "tenant": tenant,
            "type": EntityType.PERSON.value,
            "placeholder": placeholder,
            "keys": sorted(keys),
            "languages": [],
            "previousPlaceholders": [],
            "valueCiphertext": "ciphertext",
            "dataKeyCiphertext": "wrapped",
        }.items()
    }


def test_find_or_create_encrypts_the_value_and_returns_a_placeholder() -> None:
    dynamo = FakeDynamoClient()
    kms = FakeKmsClient()
    repository = _repository(FakeSession(dynamo, kms))
    entity = _person("Anna Meier")

    results = asyncio.run(repository.find_or_create("acme", [entity]))

    assert len(results) == 1
    result = results[0]
    expected_id = entity_id_for("acme", EntityType.PERSON, entity.keys)
    assert result == RegistryEntity(
        entity_id=expected_id,
        placeholder="Person_1",
        keys=entity.keys,
    )
    assert kms.generate_calls == [
        {
            "KeyId": "alias/rag-pii-map",
            "KeySpec": "AES_256",
            "EncryptionContext": {"tenant": "acme"},
        }
    ]
    item = _row(dynamo.items[(tenant_pk("acme"), entity_sk(expected_id))])
    assert item["type"] == "Person"
    assert item["keys"] == ["person:ann", "person:mei"]
    assert item["languages"] == []
    assert item["previousPlaceholders"] == []
    assert "Anna Meier" not in str(item["valueCiphertext"])
    assert item["valueCiphertext"] != "Anna Meier"
    assert item["dataKeyCiphertext"]

    assert asyncio.run(repository.get_plaintext("acme", expected_id)) == "Anna Meier"
    assert kms.decrypt_calls[0]["EncryptionContext"] == {"tenant": "acme"}


def test_every_key_gets_a_gsi1_row() -> None:
    dynamo = FakeDynamoClient()
    repository = _repository(FakeSession(dynamo, FakeKmsClient()))
    entity = _person("Anna Meier")
    entity_id = entity_id_for("acme", EntityType.PERSON, entity.keys)

    asyncio.run(repository.find_or_create("acme", [entity]))

    for key in entity.keys:
        item = _row(dynamo.items[(tenant_pk("acme"), key_sk(key, entity_id))])
        assert item["GSI1PK"] == gsi1_pk("acme", key)
        assert item["GSI1SK"] == entity_sk(entity_id)
        assert item["placeholder"] == "Person_1"
        assert item["entityId"] == entity_id


def test_lookup_queries_each_key_and_dedupes_the_entity() -> None:
    dynamo = FakeDynamoClient()
    repository = _repository(FakeSession(dynamo, FakeKmsClient()))
    anna = _person("Anna Meier", "person:ann", "person:mei")
    iban = NewEntity(
        type=EntityType.IBAN,
        value="CH93 0076 2011 6238 5295 7",
        keys=frozenset({"iban:CH9300762011623852957"}),
    )
    asyncio.run(repository.find_or_create("acme", [anna, iban]))

    candidates = asyncio.run(
        repository.lookup("acme", ["person:ann", "person:mei", "iban:CH9300762011623852957"])
    )

    assert set(dynamo.query_calls) == {
        gsi1_pk("acme", "person:ann"),
        gsi1_pk("acme", "person:mei"),
        gsi1_pk("acme", "iban:CH9300762011623852957"),
    }
    assert len(dynamo.query_calls) == 3
    assert {candidate.entity_id for candidate in candidates} == {
        entity_id_for("acme", EntityType.PERSON, anna.keys),
        entity_id_for("acme", EntityType.IBAN, iban.keys),
    }


def test_lookup_without_keys_queries_nothing() -> None:
    dynamo = FakeDynamoClient()
    repository = _repository(FakeSession(dynamo, FakeKmsClient()))

    assert asyncio.run(repository.lookup("acme", [])) == []
    assert dynamo.query_calls == []


def test_the_same_keys_reuse_the_entity_and_the_data_key() -> None:
    dynamo = FakeDynamoClient()
    kms = FakeKmsClient()
    repository = _repository(FakeSession(dynamo, kms))
    entity = _person("Anna Meier")

    first = asyncio.run(repository.find_or_create("acme", [entity]))
    second = asyncio.run(repository.find_or_create("acme", [entity]))

    assert first == second
    assert len(kms.generate_calls) == 1
    assert asyncio.run(repository.get_plaintext("acme", first[0].entity_id)) == "Anna Meier"


def test_placeholders_increment_per_tenant_and_per_type() -> None:
    dynamo = FakeDynamoClient()
    repository = _repository(FakeSession(dynamo, FakeKmsClient()))
    anna = _person("Anna Meier", "person:ann")
    hans = _person("Hans Meier", "person:hans")
    other = _person("Anna Meier", "person:ann")
    iban = NewEntity(
        type=EntityType.IBAN,
        value="CH93 0076 2011 6238 5295 7",
        keys=frozenset({"iban:CH9300762011623852957"}),
    )

    acme = asyncio.run(repository.find_or_create("acme", [anna, hans, iban]))
    elsewhere = asyncio.run(repository.find_or_create("other", [other]))

    assert [entity.placeholder for entity in acme] == ["Person_1", "Person_2", "Iban_1"]
    assert [entity.placeholder for entity in elsewhere] == ["Person_1"]


def test_lookup_is_tenant_scoped() -> None:
    dynamo = FakeDynamoClient()
    repository = _repository(FakeSession(dynamo, FakeKmsClient()))
    anna = _person("Anna Meier", "person:ann")

    acme = asyncio.run(repository.find_or_create("acme", [anna]))
    other = asyncio.run(repository.find_or_create("other", [anna]))

    acme_candidates = asyncio.run(repository.lookup("acme", ["person:ann"]))
    other_candidates = asyncio.run(repository.lookup("other", ["person:ann"]))

    assert [candidate.entity_id for candidate in acme_candidates] == [acme[0].entity_id]
    assert [candidate.entity_id for candidate in other_candidates] == [other[0].entity_id]
    assert acme_candidates[0].entity_id != other_candidates[0].entity_id


def test_a_conditional_put_race_returns_the_winner() -> None:
    entity = _person("Anna Meier")
    entity_id = entity_id_for("acme", EntityType.PERSON, entity.keys)
    winner = _entity_item("acme", entity_id, "Person_9", entity.keys)

    class RacingDynamoClient(FakeDynamoClient):
        def __init__(self) -> None:
            super().__init__()
            self.first_get = True

        async def get_item(self, **kwargs: Any) -> dict[str, Any]:
            if self.first_get:
                self.first_get = False
                return {}
            return await super().get_item(**kwargs)

        async def put_item(self, **kwargs: Any) -> dict[str, Any]:
            if kwargs.get("ConditionExpression"):
                item = kwargs["Item"]
                self.items[(item["PK"]["S"], item["SK"]["S"])] = winner
                raise _client_error("ConditionalCheckFailedException", 400)
            return await super().put_item(**kwargs)

    dynamo = RacingDynamoClient()
    repository = _repository(FakeSession(dynamo, FakeKmsClient()))

    results = asyncio.run(repository.find_or_create("acme", [entity]))

    assert results[0].placeholder == "Person_9"
    for key in entity.keys:
        item = _row(dynamo.items[(tenant_pk("acme"), key_sk(key, entity_id))])
        assert item["placeholder"] == "Person_9"


def test_a_missing_entity_has_no_plaintext() -> None:
    repository = _repository(FakeSession(FakeDynamoClient(), FakeKmsClient()))

    assert asyncio.run(repository.get_plaintext("acme", "missing")) is None


def test_a_tampered_ciphertext_fails_closed() -> None:
    dynamo = FakeDynamoClient()
    repository = _repository(FakeSession(dynamo, FakeKmsClient()))
    entity = _person("Anna Meier")
    result = asyncio.run(repository.find_or_create("acme", [entity]))[0]
    item = dynamo.items[(tenant_pk("acme"), entity_sk(result.entity_id))]
    sealed = base64.b64decode(item["valueCiphertext"]["S"])
    tampered = bytes([sealed[0] ^ 0xFF]) + sealed[1:]
    item["valueCiphertext"] = {"S": base64.b64encode(tampered).decode("ascii")}

    with pytest.raises(PermanentError) as caught:
        asyncio.run(repository.get_plaintext("acme", result.entity_id))

    assert caught.value.code is ErrorCode.VALIDATION_FAILED


def test_dynamodb_failures_are_transient() -> None:
    dynamo = FakeDynamoClient()
    dynamo.query_error = _client_error("InternalServerError", 500)
    repository = _repository(FakeSession(dynamo, FakeKmsClient()))

    with pytest.raises(TransientError) as caught:
        asyncio.run(repository.lookup("acme", ["person:ann"]))

    assert caught.value.code is ErrorCode.DEPENDENCY_UNAVAILABLE


def test_kms_failures_are_transient() -> None:
    kms = FakeKmsClient(error=_client_error("KMSInternalException", 500))
    repository = _repository(FakeSession(FakeDynamoClient(), kms))

    with pytest.raises(TransientError) as caught:
        asyncio.run(repository.find_or_create("acme", [_person("Anna Meier")]))

    assert caught.value.code is ErrorCode.DEPENDENCY_UNAVAILABLE


def test_an_entity_without_keys_is_rejected() -> None:
    repository = _repository(FakeSession(FakeDynamoClient(), FakeKmsClient()))

    with pytest.raises(PermanentError) as caught:
        asyncio.run(
            repository.find_or_create(
                "acme",
                [NewEntity(type=EntityType.PERSON, value="Anna Meier", keys=frozenset())],
            )
        )

    assert caught.value.code is ErrorCode.VALIDATION_FAILED


def test_entity_ids_are_deterministic_and_tenant_scoped() -> None:
    keys = frozenset({"person:ann", "person:mei"})

    assert entity_id_for("acme", EntityType.PERSON, keys) == entity_id_for(
        "acme", EntityType.PERSON, sorted(keys)
    )
    assert entity_id_for("acme", EntityType.PERSON, keys) != entity_id_for(
        "other", EntityType.PERSON, keys
    )
    assert entity_id_for("acme", EntityType.PERSON, keys) != entity_id_for(
        "acme", EntityType.ORGANIZATION, keys
    )


def test_the_encryption_context_is_the_tenant() -> None:
    assert encryption_context("acme") == {"tenant": "acme"}
    assert associated_data("acme") == b'{"tenant":"acme"}'


def test_the_registry_never_logs_a_value(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    repository = _repository(FakeSession(FakeDynamoClient(), FakeKmsClient()))

    asyncio.run(repository.find_or_create("acme", [_person("Anna Meier")]))

    assert "Anna Meier" not in caplog.text


def test_a_placeholder_points_back_to_its_entity() -> None:
    dynamo = FakeDynamoClient()
    repository = _repository(FakeSession(dynamo, FakeKmsClient()))
    result = asyncio.run(repository.find_or_create("acme", [_person("Anna Meier")]))[0]

    assert (
        asyncio.run(repository.get_entity_id_for_placeholder("acme", result.placeholder))
        == result.entity_id
    )
    assert asyncio.run(repository.get_entity_id_for_placeholder("other", "Person_1")) is None


@pytest.mark.parametrize(
    "code",
    [
        "InvalidCiphertextException",
        "IncorrectKeyException",
        "IncorrectKeyMaterialException",
        "KMSInvalidStateException",
    ],
)
def test_invalid_key_errors_are_permanent(code: str) -> None:
    kms = FakeKmsClient(error=_client_error(code, 400))
    repository = _repository(FakeSession(FakeDynamoClient(), kms))

    with pytest.raises(PermanentError) as caught:
        asyncio.run(repository.find_or_create("acme", [_person("Anna Meier")]))

    assert caught.value.code is ErrorCode.VALIDATION_FAILED


def test_key_access_denied_is_permanent_forbidden() -> None:
    kms = FakeKmsClient(error=_client_error("AccessDeniedException", 403))
    repository = _repository(FakeSession(FakeDynamoClient(), kms))

    with pytest.raises(PermanentError) as caught:
        asyncio.run(repository.find_or_create("acme", [_person("Anna Meier")]))

    assert caught.value.code is ErrorCode.FORBIDDEN


def test_kms_throttling_stays_transient() -> None:
    kms = FakeKmsClient(error=_client_error("ThrottlingException", 400))
    repository = _repository(FakeSession(FakeDynamoClient(), kms))

    with pytest.raises(TransientError) as caught:
        asyncio.run(repository.find_or_create("acme", [_person("Anna Meier")]))

    assert caught.value.code is ErrorCode.DEPENDENCY_UNAVAILABLE


def test_a_bad_ciphertext_on_rehydration_is_permanent() -> None:
    kms = FakeKmsClient()
    repository = _repository(FakeSession(FakeDynamoClient(), kms))
    result = asyncio.run(repository.find_or_create("acme", [_person("Anna Meier")]))[0]
    kms.error = _client_error("InvalidCiphertextException", 400)

    with pytest.raises(PermanentError) as caught:
        asyncio.run(repository.get_plaintext("acme", result.entity_id))

    assert caught.value.code is ErrorCode.VALIDATION_FAILED
