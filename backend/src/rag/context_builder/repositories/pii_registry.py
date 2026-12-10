"""Resolve prompt placeholder keys to values for the entitled caller.

Temporary keys (``<Type_tN>``) come from the step-3 encrypted PII envelope;
corpus keys (``<Type_n>``) are read from ``rag-pii-map`` and decrypted with the
dedicated KMS key. Unknown or unentitled keys are omitted so the answer keeps
the placeholder. Resolved values never enter the prompt and are never logged.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from rag.commons.aws import AwsSessionFactory
from rag.pii_hydration.repositories.pii_block import PiiBlockRepository
from rag.pii_worker.repositories.registry_store import DynamoEntityRegistryRepository

_PLACEHOLDER = re.compile(r"^<[A-Za-z]+_[A-Za-z0-9]+>$")


class PiiRegistryRepository:
    def __init__(
        self,
        session: AwsSessionFactory,
        *,
        table_name: str,
        key_alias: str,
        block: PiiBlockRepository | None = None,
        registry: DynamoEntityRegistryRepository | None = None,
    ) -> None:
        self._block = block or PiiBlockRepository(session, key_alias)
        self._registry = registry or DynamoEntityRegistryRepository(
            session,
            table_name=table_name,
            key_alias=key_alias,
        )

    async def resolve(
        self,
        tenant: str,
        keys: Sequence[str],
        block: str,
    ) -> dict[str, str]:
        if not keys:
            return {}
        resolved: dict[str, str] = {}
        if block:
            resolved.update(await self._block.decrypt(tenant, block))
        for key in keys:
            if key in resolved:
                continue
            value = await self._lookup_corpus_value(tenant, key)
            if value is not None:
                resolved[key] = value
        return {key: resolved[key] for key in keys if key in resolved}

    async def _lookup_corpus_value(self, tenant: str, key: str) -> str | None:
        if not _PLACEHOLDER.match(key):
            return None
        placeholder = key[1:-1]
        entity_id = await self._registry.get_entity_id_for_placeholder(tenant, placeholder)
        if entity_id is None:
            return None
        return await self._registry.get_plaintext(tenant, entity_id)
