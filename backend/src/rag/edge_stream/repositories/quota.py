"""Read-only second quota check for the edge.

The edge never writes usage; it reads the user and tenant token buckets, applies
the same lazy refill as intake, and reports allow or exhausted. A missing bucket
counts as a full bucket.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Literal

from botocore.exceptions import ClientError

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, TransientError

QuotaDecision = Literal["allow", "exhausted"]

TABLE_PK = "PK"


class QuotaCheckRepository:
    def __init__(  # noqa: PLR0913 - one explicit bucket configuration
        self,
        session: AwsSessionFactory,
        table_name: str,
        *,
        user_capacity: int,
        user_refill_per_second: float,
        tenant_capacity: int,
        tenant_refill_per_second: float,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._session = session
        self._table_name = table_name
        self._user_capacity = user_capacity
        self._user_refill = user_refill_per_second
        self._tenant_capacity = tenant_capacity
        self._tenant_refill = tenant_refill_per_second
        self._clock = clock

    async def check(self, tenant: str, user_id: str) -> QuotaDecision:
        now = self._clock()
        user = await self._get(f"U#{tenant}#{user_id}")
        tenant_bucket = await self._get(f"T#{tenant}")
        if not _has_tokens(user, self._user_capacity, self._user_refill, now):
            return "exhausted"
        if not _has_tokens(tenant_bucket, self._tenant_capacity, self._tenant_refill, now):
            return "exhausted"
        return "allow"

    async def _get(self, key: str) -> tuple[float, float] | None:
        try:
            async with self._session.client("dynamodb") as client:
                response = await client.get_item(
                    TableName=self._table_name,
                    Key={TABLE_PK: {"S": key}},
                    ConsistentRead=True,
                )
        except ClientError as exc:
            raise _store_unavailable(exc) from exc
        item = response.get("Item")
        if not isinstance(item, dict):
            return None
        tokens = item.get("tokens")
        updated_at = item.get("updatedAt")
        if not isinstance(tokens, dict) or not isinstance(updated_at, dict):
            # A bucket created only by answer usage has no balance yet; treat it as full.
            return None
        try:
            return float(tokens["N"]), float(updated_at["N"])
        except (KeyError, TypeError, ValueError) as exc:
            raise _store_unavailable(exc) from exc


def _has_tokens(
    bucket: tuple[float, float] | None,
    capacity: int,
    refill_per_second: float,
    now: float,
) -> bool:
    if bucket is None:
        return True
    tokens, updated_at = bucket
    refilled = tokens + max(0.0, now - updated_at) * refill_per_second
    return refilled >= 1.0


def _store_unavailable(cause: BaseException | None = None) -> TransientError:
    return TransientError(
        ErrorCode.DEPENDENCY_UNAVAILABLE,
        "the quota store is unavailable",
        cause=cause,
    )
