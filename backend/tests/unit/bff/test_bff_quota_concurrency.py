"""Two concurrent reservations must never drive a bucket below zero.

The repository delegates atomicity to DynamoDB's conditional update. This fake
models that update (refill, condition, debit) so the two in-flight calls
contend on the same bucket, which a per-call mock cannot express.
"""

from __future__ import annotations

import asyncio
from decimal import Decimal
from typing import Any

from botocore.exceptions import ClientError

from rag.bff.repositories.quota import QuotaRepository, tenant_key, user_key

RESERVE = 1_000


def _conditional_error() -> ClientError:
    return ClientError(
        {"Error": {"Code": "ConditionalCheckFailedException", "Message": "synthetic"}},
        "UpdateItem",
    )


def _number(value: dict[str, str]) -> Decimal:
    return Decimal(str(value["N"]))


class ConditionalQuotaTable:
    def __init__(self, *, capacity: int) -> None:
        self._expected_capacity = Decimal(capacity)
        self.items: dict[str, tuple[Decimal, Decimal]] = {}
        self._lock = asyncio.Lock()

    async def __aenter__(self) -> ConditionalQuotaTable:
        return self

    async def __aexit__(self, *args: object) -> bool:
        return False

    async def update_item(self, **kwargs: Any) -> dict[str, Any]:
        async with self._lock:
            key = kwargs["Key"]["PK"]["S"]
            values = kwargs["ExpressionAttributeValues"]
            capacity = _number(values[":capacity"])
            assert capacity == self._expected_capacity
            now = _number(values[":now"])
            refill = _number(values[":refill"])
            reserve = _number(values[":tokens"])
            current = self.items.get(key)
            if current is None:
                if capacity < reserve:
                    raise _conditional_error()
                self.items[key] = (capacity - reserve, now)
                return {}
            tokens, updated_at = current
            refilled = tokens + max(Decimal(0), now - updated_at) * refill
            if refilled < reserve:
                raise _conditional_error()
            self.items[key] = (refilled - reserve, now)
            return {}

    def balance(self, key: str) -> Decimal:
        item = self.items.get(key)
        return Decimal(0) if item is None else item[0]


class FakeSession:
    def __init__(self, table: ConditionalQuotaTable) -> None:
        self._table = table

    def client(self, service_name: str, **overrides: Any) -> ConditionalQuotaTable:
        return self._table


def _repository(table: ConditionalQuotaTable, capacity: int) -> QuotaRepository:
    return QuotaRepository(
        FakeSession(table),  # type: ignore[arg-type]
        "rag-quota",
        user_capacity=capacity,
        user_refill_per_second=0.0,
        tenant_capacity=capacity,
        tenant_refill_per_second=0.0,
    )


async def _two_debits(repository: QuotaRepository) -> list[bool]:
    return await asyncio.gather(
        repository.try_reserve(tenant="acme", user_id="u-1", tokens=RESERVE, now=100.0),
        repository.try_reserve(tenant="acme", user_id="u-1", tokens=RESERVE, now=100.0),
    )


def test_two_concurrent_debits_never_drive_a_bucket_below_zero() -> None:
    table = ConditionalQuotaTable(capacity=1_500)
    repository = _repository(table, capacity=1_500)

    results = asyncio.run(_two_debits(repository))

    assert sorted(results) == [False, True]
    assert table.balance(user_key("acme", "u-1")) == Decimal(500)
    assert table.balance(tenant_key("acme")) == Decimal(500)
    assert table.balance(user_key("acme", "u-1")) >= 0
    assert table.balance(tenant_key("acme")) >= 0


def test_two_concurrent_debits_both_succeed_when_the_bucket_covers_them() -> None:
    table = ConditionalQuotaTable(capacity=3_000)
    repository = _repository(table, capacity=3_000)

    results = asyncio.run(_two_debits(repository))

    assert sorted(results) == [True, True]
    assert table.balance(user_key("acme", "u-1")) == Decimal(1_000)
    assert table.balance(tenant_key("acme")) == Decimal(1_000)
