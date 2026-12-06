"""Entity-registry boundary for the redaction worker.

The concrete store is ``DynamoEntityRegistryRepository``: encrypted values, the
per-tenant typed-key index, and placeholder allocation. The service depends only
on these two calls so the registry can be faked in unit tests.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from rag.pii_worker.business.models import EntityType


@dataclass(frozen=True, slots=True)
class RegistryEntity:
    entity_id: str
    placeholder: str
    keys: frozenset[str]


@dataclass(frozen=True, slots=True)
class NewEntity:
    type: EntityType
    value: str
    keys: frozenset[str]


class EntityRegistryRepository(Protocol):
    async def lookup(self, tenant: str, keys: Sequence[str]) -> list[RegistryEntity]: ...

    async def find_or_create(
        self,
        tenant: str,
        entities: Sequence[NewEntity],
    ) -> list[RegistryEntity]:
        """Return one entity per input, in input order."""
        ...
