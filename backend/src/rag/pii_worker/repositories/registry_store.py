"""DynamoDB entity registry with AES-GCM envelope encryption.

The table holds three item kinds under ``PK = TENANT#<tenant>``:

- ``ENTITY#<entityId>`` — the entity, its placeholder, and the encrypted value
  with the KMS-wrapped data key;
- ``KEY#<typedKey>#<entityId>`` — a sparse-GSI row per lookup key (GSI1);
- ``COUNTER#<type>`` — the per-tenant, per-type placeholder ordinal.

The KMS data key is generated with encryption context ``{tenant}``; the same
context is the AES-GCM associated data, so a ciphertext cannot be moved to
another tenant. Values are never logged.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
from collections.abc import Collection, Sequence
from typing import Any

from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from botocore.exceptions import ClientError
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import AppError, ErrorCode, PermanentError, TransientError
from rag.pii_worker.business.models import EntityType
from rag.pii_worker.repositories.registry import NewEntity, RegistryEntity

TABLE_PK = "PK"
TABLE_SK = "SK"
GSI1_NAME = "GSI1"
GSI1_PK = "GSI1PK"
GSI1_SK = "GSI1SK"
ENTITY_PREFIX = "ENTITY#"
KEY_PREFIX = "KEY#"
COUNTER_PREFIX = "COUNTER#"
PLACEHOLDER_PREFIX = "PLACEHOLDER#"
TENANT_PREFIX = "TENANT#"
COUNTER_ATTRIBUTE = "ordinal"
CONDITIONAL_CHECK_FAILED = "ConditionalCheckFailedException"
AES_GCM_NONCE_BYTES = 12
DATA_KEY_SPEC = "AES_256"
MAX_LOOKUP_CONCURRENCY = 10


def tenant_pk(tenant: str) -> str:
    return f"{TENANT_PREFIX}{tenant}"


def entity_sk(entity_id: str) -> str:
    return f"{ENTITY_PREFIX}{entity_id}"


def key_sk(key: str, entity_id: str) -> str:
    return f"{KEY_PREFIX}{key}#{entity_id}"


def counter_sk(entity_type: EntityType) -> str:
    return f"{COUNTER_PREFIX}{entity_type.value}"


def placeholder_sk(placeholder: str) -> str:
    return f"{PLACEHOLDER_PREFIX}{placeholder}"


def gsi1_pk(tenant: str, key: str) -> str:
    return f"{tenant}#{key}"


def gsi1_sk(entity_id: str) -> str:
    return entity_sk(entity_id)


def entity_id_for(tenant: str, entity_type: EntityType, keys: Collection[str]) -> str:
    material = "\x1f".join([tenant, entity_type.value, *sorted(keys)])
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:32]


def encryption_context(tenant: str) -> dict[str, str]:
    return {"tenant": tenant}


def associated_data(tenant: str) -> bytes:
    return json.dumps(
        encryption_context(tenant),
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


class DynamoEntityRegistryRepository:
    def __init__(
        self,
        session: AwsSessionFactory,
        *,
        table_name: str = "rag-pii-map",
        key_alias: str = "alias/rag-pii-map",
    ) -> None:
        self._session = session
        self._table_name = table_name
        self._key_alias = key_alias
        self._serializer = TypeSerializer()
        self._deserializer = TypeDeserializer()

    async def lookup(self, tenant: str, keys: Sequence[str]) -> list[RegistryEntity]:
        distinct = sorted(set(keys))
        if not distinct:
            return []
        async with self._session.client("dynamodb") as client:
            semaphore = asyncio.Semaphore(MAX_LOOKUP_CONCURRENCY)

            async def query(key: str) -> list[RegistryEntity]:
                async with semaphore:
                    return await self._query_key(client, tenant, key)

            groups = await asyncio.gather(*(query(key) for key in distinct))
        unique: dict[str, RegistryEntity] = {}
        for group in groups:
            for entity in group:
                unique.setdefault(entity.entity_id, entity)
        return list(unique.values())

    async def find_or_create(
        self,
        tenant: str,
        entities: Sequence[NewEntity],
    ) -> list[RegistryEntity]:
        if any(not entity.keys for entity in entities):
            raise PermanentError(
                ErrorCode.VALIDATION_FAILED,
                "an entity has no lookup key",
            )
        results: list[RegistryEntity] = []
        async with self._session.client("dynamodb") as client:
            async with self._session.client("kms") as kms:
                for entity in entities:
                    results.append(await self._resolve(client, kms, tenant, entity))
        return results

    async def get_plaintext(self, tenant: str, entity_id: str) -> str | None:
        async with self._session.client("dynamodb") as client:
            item = await self._get_item(client, tenant, entity_id)
        if item is None:
            return None
        row = self._deserialize(item)
        async with self._session.client("kms") as kms:
            return await self._open(kms, tenant, row)

    async def get_entity_id_for_placeholder(
        self,
        tenant: str,
        placeholder: str,
    ) -> str | None:
        async with self._session.client("dynamodb") as client:
            try:
                response = await client.get_item(
                    TableName=self._table_name,
                    Key={
                        "PK": self._serializer.serialize(tenant_pk(tenant)),
                        "SK": self._serializer.serialize(placeholder_sk(placeholder)),
                    },
                    ConsistentRead=True,
                )
            except ClientError as exc:
                raise _registry_unavailable(exc) from exc
        item = response.get("Item")
        if not isinstance(item, dict):
            return None
        row = self._deserialize(item)
        entity_id = row.get("entityId")
        return str(entity_id) if entity_id is not None else None

    async def _resolve(
        self,
        client: Any,
        kms: Any,
        tenant: str,
        entity: NewEntity,
    ) -> RegistryEntity:
        # The id is derived from the sorted typed keys, so two concurrent creates
        # of the same entity converge on one conditional put.
        entity_id = entity_id_for(tenant, entity.type, entity.keys)
        existing = await self._get_entity(client, tenant, entity_id)
        if existing is None:
            ordinal = await self._next_ordinal(client, tenant, entity.type)
            placeholder = f"{entity.type.value}_{ordinal}"
            sealed, wrapped = await self._seal(kms, tenant, entity.value)
            existing = await self._put_entity(
                client,
                tenant,
                entity,
                entity_id,
                placeholder=placeholder,
                sealed=sealed,
                wrapped=wrapped,
            )
            if existing is None:
                existing = await self._get_entity(client, tenant, entity_id)
                if existing is None:
                    raise _registry_unavailable()
        # Rewrite the key rows every time so a half commit repairs itself.
        await self._put_keys(client, tenant, entity, entity_id, existing.placeholder)
        await self._put_placeholder(client, tenant, entity, entity_id, existing.placeholder)
        return existing

    async def _query_key(
        self,
        client: Any,
        tenant: str,
        key: str,
    ) -> list[RegistryEntity]:
        entities: list[RegistryEntity] = []
        start_key: dict[str, Any] | None = None
        # GSI1 is eventually consistent; find_or_create re-reads the entity item by
        # its deterministic id, so a not-yet-visible key row cannot duplicate it.
        while True:
            kwargs: dict[str, Any] = {
                "TableName": self._table_name,
                "IndexName": GSI1_NAME,
                "KeyConditionExpression": "#gsi1pk = :pk",
                "ExpressionAttributeNames": {"#gsi1pk": GSI1_PK},
                "ExpressionAttributeValues": {
                    ":pk": self._serializer.serialize(gsi1_pk(tenant, key)),
                },
            }
            if start_key is not None:
                kwargs["ExclusiveStartKey"] = start_key
            try:
                response = await client.query(**kwargs)
            except ClientError as exc:
                raise _registry_unavailable(exc) from exc
            for item in response.get("Items", []):
                entities.append(self._registry_entity(item))
            start_key = response.get("LastEvaluatedKey")
            if not start_key:
                return entities

    async def _get_entity(
        self,
        client: Any,
        tenant: str,
        entity_id: str,
    ) -> RegistryEntity | None:
        item = await self._get_item(client, tenant, entity_id)
        return None if item is None else self._registry_entity(item)

    async def _get_item(
        self,
        client: Any,
        tenant: str,
        entity_id: str,
    ) -> dict[str, Any] | None:
        try:
            response = await client.get_item(
                TableName=self._table_name,
                Key={
                    "PK": self._serializer.serialize(tenant_pk(tenant)),
                    "SK": self._serializer.serialize(entity_sk(entity_id)),
                },
                ConsistentRead=True,
            )
        except ClientError as exc:
            raise _registry_unavailable(exc) from exc
        item = response.get("Item")
        return item if isinstance(item, dict) else None

    async def _put_entity(  # noqa: PLR0913 - one write per stored attribute
        self,
        client: Any,
        tenant: str,
        entity: NewEntity,
        entity_id: str,
        *,
        placeholder: str,
        sealed: str,
        wrapped: str,
    ) -> RegistryEntity | None:
        item = self._serialize(
            {
                "PK": tenant_pk(tenant),
                "SK": entity_sk(entity_id),
                "entityId": entity_id,
                "tenant": tenant,
                "type": entity.type.value,
                "placeholder": placeholder,
                "keys": sorted(entity.keys),
                "languages": [],
                "previousPlaceholders": [],
                "valueCiphertext": sealed,
                "dataKeyCiphertext": wrapped,
            }
        )
        try:
            await client.put_item(
                TableName=self._table_name,
                Item=item,
                ConditionExpression="attribute_not_exists(#pk)",
                ExpressionAttributeNames={"#pk": TABLE_PK},
            )
        except ClientError as exc:
            if _error_code(exc) == CONDITIONAL_CHECK_FAILED:
                return None
            raise _registry_unavailable(exc) from exc
        return RegistryEntity(entity_id=entity_id, placeholder=placeholder, keys=entity.keys)

    async def _put_keys(
        self,
        client: Any,
        tenant: str,
        entity: NewEntity,
        entity_id: str,
        placeholder: str,
    ) -> None:
        for key in sorted(entity.keys):
            item = self._serialize(
                {
                    "PK": tenant_pk(tenant),
                    "SK": key_sk(key, entity_id),
                    "tenant": tenant,
                    "entityId": entity_id,
                    "type": entity.type.value,
                    "placeholder": placeholder,
                    "keys": sorted(entity.keys),
                    "GSI1PK": gsi1_pk(tenant, key),
                    "GSI1SK": gsi1_sk(entity_id),
                }
            )
            try:
                await client.put_item(TableName=self._table_name, Item=item)
            except ClientError as exc:
                raise _registry_unavailable(exc) from exc

    async def _put_placeholder(
        self,
        client: Any,
        tenant: str,
        entity: NewEntity,
        entity_id: str,
        placeholder: str,
    ) -> None:
        item = self._serialize(
            {
                "PK": tenant_pk(tenant),
                "SK": placeholder_sk(placeholder),
                "tenant": tenant,
                "entityId": entity_id,
                "type": entity.type.value,
                "placeholder": placeholder,
                "keys": sorted(entity.keys),
            }
        )
        try:
            await client.put_item(TableName=self._table_name, Item=item)
        except ClientError as exc:
            raise _registry_unavailable(exc) from exc

    async def _next_ordinal(self, client: Any, tenant: str, entity_type: EntityType) -> int:
        try:
            response = await client.update_item(
                TableName=self._table_name,
                Key={
                    "PK": self._serializer.serialize(tenant_pk(tenant)),
                    "SK": self._serializer.serialize(counter_sk(entity_type)),
                },
                UpdateExpression="SET #ordinal = if_not_exists(#ordinal, :zero) + :one",
                ExpressionAttributeNames={"#ordinal": COUNTER_ATTRIBUTE},
                ExpressionAttributeValues={
                    ":zero": self._serializer.serialize(0),
                    ":one": self._serializer.serialize(1),
                },
                ReturnValues="UPDATED_NEW",
            )
        except ClientError as exc:
            raise _registry_unavailable(exc) from exc
        attributes = response.get("Attributes") or {}
        ordinal = attributes.get(COUNTER_ATTRIBUTE)
        if ordinal is None:
            raise _registry_unavailable()
        try:
            return int(self._deserializer.deserialize(ordinal))
        except (TypeError, ValueError) as exc:
            raise _registry_unavailable(exc) from exc

    async def _seal(self, kms: Any, tenant: str, value: str) -> tuple[str, str]:
        try:
            response = await kms.generate_data_key(
                KeyId=self._key_alias,
                KeySpec=DATA_KEY_SPEC,
                EncryptionContext=encryption_context(tenant),
            )
        except ClientError as exc:
            raise _key_error(exc) from exc
        try:
            data_key = response["Plaintext"]
            wrapped_key = response["CiphertextBlob"]
            nonce = os.urandom(AES_GCM_NONCE_BYTES)
            ciphertext = AESGCM(data_key).encrypt(
                nonce,
                value.encode("utf-8"),
                associated_data(tenant),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise _key_unavailable(exc) from exc
        sealed = base64.b64encode(nonce + ciphertext).decode("ascii")
        wrapped = base64.b64encode(wrapped_key).decode("ascii")
        return sealed, wrapped

    async def _open(self, kms: Any, tenant: str, row: dict[str, Any]) -> str:
        try:
            wrapped = base64.b64decode(str(row["dataKeyCiphertext"]))
            sealed = base64.b64decode(str(row["valueCiphertext"]))
        except (KeyError, ValueError) as exc:
            raise _malformed(exc) from exc
        try:
            response = await kms.decrypt(
                CiphertextBlob=wrapped,
                EncryptionContext=encryption_context(tenant),
            )
        except ClientError as exc:
            raise _key_error(exc) from exc
        try:
            data_key = response["Plaintext"]
            plaintext = AESGCM(data_key).decrypt(
                sealed[:AES_GCM_NONCE_BYTES],
                sealed[AES_GCM_NONCE_BYTES:],
                associated_data(tenant),
            )
            return plaintext.decode("utf-8")
        except (InvalidTag, KeyError, TypeError, UnicodeDecodeError, ValueError) as exc:
            raise _malformed(exc) from exc

    def _registry_entity(self, item: dict[str, Any]) -> RegistryEntity:
        row = self._deserialize(item)
        try:
            return RegistryEntity(
                entity_id=str(row["entityId"]),
                placeholder=str(row["placeholder"]),
                keys=frozenset(str(key) for key in row.get("keys", [])),
            )
        except (KeyError, TypeError) as exc:
            raise _malformed(exc) from exc

    def _serialize(self, values: dict[str, Any]) -> dict[str, Any]:
        return {name: self._serializer.serialize(value) for name, value in values.items()}

    def _deserialize(self, item: dict[str, Any]) -> dict[str, Any]:
        return {name: self._deserializer.deserialize(value) for name, value in item.items()}


def _error_code(exc: ClientError) -> str:
    response = exc.response
    error = response.get("Error", {}) if isinstance(response, dict) else {}
    return str(error.get("Code", ""))


_PERMANENT_KEY_ERRORS: dict[str, ErrorCode] = {
    "InvalidCiphertextException": ErrorCode.VALIDATION_FAILED,
    "IncorrectKeyException": ErrorCode.VALIDATION_FAILED,
    "IncorrectKeyMaterialException": ErrorCode.VALIDATION_FAILED,
    "KMSInvalidStateException": ErrorCode.VALIDATION_FAILED,
    "AccessDeniedException": ErrorCode.FORBIDDEN,
}


def _key_error(exc: ClientError) -> AppError:
    code = _PERMANENT_KEY_ERRORS.get(_error_code(exc))
    if code is not None:
        return PermanentError(code, "the PII key cannot be used", cause=exc)
    return _key_unavailable(exc)


def _registry_unavailable(cause: BaseException | None = None) -> TransientError:
    return TransientError(
        ErrorCode.DEPENDENCY_UNAVAILABLE,
        "the entity registry is unavailable",
        cause=cause,
    )


def _key_unavailable(cause: BaseException | None = None) -> TransientError:
    return TransientError(
        ErrorCode.DEPENDENCY_UNAVAILABLE,
        "the PII key is unavailable",
        cause=cause,
    )


def _malformed(cause: BaseException | None = None) -> PermanentError:
    return PermanentError(
        ErrorCode.VALIDATION_FAILED,
        "the entity registry item is malformed",
        cause=cause,
    )
