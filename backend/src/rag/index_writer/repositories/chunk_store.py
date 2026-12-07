"""Chunk items in ``rag-chunks``: the text source of truth (ADR-0010).

Items are keyed by ``C#<chunkId>`` and grouped on GSI1 by
``D#<docId>#<version>``. Children carry text and metadata; parents carry text
and the same metadata but never a vector. A write is an idempotent upsert by
``PK`` so a redelivery overwrites the same item.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterable, Sequence
from typing import Any

from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from botocore.exceptions import ClientError

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, TransientError
from rag.index_writer.models import ChunkStoreItem

TABLE_PK = "PK"
GSI1_NAME = "GSI1"
GSI1_PK = "GSI1PK"
GSI1_SK = "GSI1SK"
BATCH_WRITE_LIMIT = 25


def chunk_pk(chunk_id: str) -> str:
    return f"C#{chunk_id}"


def version_pk(doc_id: str, version: int) -> str:
    return f"D#{doc_id}#{version}"


def ord_key(part: int) -> str:
    return f"{part:06d}"


def serialize_item(item: ChunkStoreItem) -> dict[str, Any]:
    serializer = TypeSerializer()
    payload: dict[str, Any] = {
        TABLE_PK: chunk_pk(item.chunk_id),
        GSI1_PK: version_pk(item.doc_id, item.version),
        GSI1_SK: ord_key(item.part),
        "chunkId": item.chunk_id,
        "docId": item.doc_id,
        "docVersion": item.version,
        "tenant": item.tenant,
        "isParent": item.is_parent,
        "part": item.part,
        "partCount": item.part_count,
        "text": item.text,
        "sectionPath": list(item.section_path),
        "pageStart": item.page_start,
        "pageEnd": item.page_end,
        "entityIds": list(item.entity_ids),
        "aclGroups": list(item.acl_groups),
        "docClass": item.doc_class,
    }
    if item.parent_id is not None:
        payload["parentId"] = item.parent_id
    if item.prev_id is not None:
        payload["prevId"] = item.prev_id
    if item.next_id is not None:
        payload["nextId"] = item.next_id
    if item.core is not None:
        payload["coreStart"], payload["coreEnd"] = item.core
    if item.content_hash is not None:
        payload["contentHash"] = item.content_hash
    return {name: serializer.serialize(value) for name, value in payload.items()}


def deserialize_item(item: dict[str, Any]) -> dict[str, Any]:
    deserializer = TypeDeserializer()
    return {name: deserializer.deserialize(value) for name, value in item.items()}


class ChunkStoreRepository:
    def __init__(self, session: AwsSessionFactory, table_name: str) -> None:
        self._session = session
        self._table_name = table_name

    async def put_items(self, items: Sequence[ChunkStoreItem]) -> int:
        unprocessed = 0
        for batch in _batches(items, BATCH_WRITE_LIMIT):
            requests = [{"PutRequest": {"Item": serialize_item(item)}} for item in batch]
            unprocessed += await self._batch_write(requests)
        return unprocessed

    async def query_version_keys(self, doc_id: str, version: int) -> list[str]:
        keys: list[str] = []
        kwargs: dict[str, Any] = {
            "TableName": self._table_name,
            "IndexName": GSI1_NAME,
            "KeyConditionExpression": "#gsi1pk = :pk",
            "ExpressionAttributeNames": {"#gsi1pk": GSI1_PK, "#pk": TABLE_PK},
            "ExpressionAttributeValues": {":pk": {"S": version_pk(doc_id, version)}},
            "ProjectionExpression": "#pk",
        }
        try:
            while True:
                async with self._session.client("dynamodb") as client:
                    response: dict[str, Any] = await client.query(**kwargs)
                for item in response.get("Items", []):
                    keys.append(str(item[TABLE_PK]["S"]))
                last = response.get("LastEvaluatedKey")
                if not last:
                    return keys
                kwargs["ExclusiveStartKey"] = last
        except ClientError as exc:
            raise _store_unavailable(exc) from exc

    async def delete_items(self, keys: Sequence[str]) -> int:
        unprocessed = 0
        for batch in _batches(keys, BATCH_WRITE_LIMIT):
            requests = [{"DeleteRequest": {"Key": {TABLE_PK: {"S": key}}}} for key in batch]
            unprocessed += await self._batch_write(requests)
        return unprocessed

    async def delete_old_versions(self, doc_id: str, version: int) -> int:
        # GSI1 is partitioned by doc and version, so each older version is queried in turn.
        unprocessed = 0
        for old_version in range(1, version):
            keys = await self.query_version_keys(doc_id, old_version)
            if keys:
                unprocessed += await self.delete_items(keys)
        return unprocessed

    async def iter_children(self) -> AsyncIterator[dict[str, Any]]:
        kwargs: dict[str, Any] = {
            "TableName": self._table_name,
            "FilterExpression": "#isParent = :false",
            "ExpressionAttributeNames": {"#isParent": "isParent"},
            "ExpressionAttributeValues": {":false": {"BOOL": False}},
        }
        try:
            while True:
                async with self._session.client("dynamodb") as client:
                    response: dict[str, Any] = await client.scan(**kwargs)
                for item in response.get("Items", []):
                    yield deserialize_item(item)
                last = response.get("LastEvaluatedKey")
                if not last:
                    return
                kwargs["ExclusiveStartKey"] = last
        except ClientError as exc:
            raise _store_unavailable(exc) from exc

    async def _batch_write(self, requests: list[dict[str, Any]]) -> int:
        try:
            async with self._session.client("dynamodb") as client:
                response: dict[str, Any] = await client.batch_write_item(
                    RequestItems={self._table_name: requests}
                )
        except ClientError as exc:
            raise _store_unavailable(exc) from exc
        pending = response.get("UnprocessedItems", {})
        return len(pending.get(self._table_name, [])) if isinstance(pending, dict) else 0


def _batches(values: Sequence[Any] | Iterable[Any], size: int) -> Iterable[list[Any]]:
    batch: list[Any] = []
    for value in values:
        batch.append(value)
        if len(batch) == size:
            yield batch
            batch = []
    if batch:
        yield batch


def _store_unavailable(exc: ClientError) -> TransientError:
    return TransientError(
        ErrorCode.DEPENDENCY_UNAVAILABLE,
        "the chunk store is unavailable",
        cause=exc,
    )
