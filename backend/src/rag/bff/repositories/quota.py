"""Token-bucket store for intake reservations.

Each bucket is one conditional ``UpdateItem``: the expression refills by the
elapsed seconds since the stored ``updatedAt``, subtracts the reservation, and
the condition refuses the write when the refilled balance cannot cover it. The
condition is evaluated atomically, so concurrent reservations never drive a
bucket below zero.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from boto3.dynamodb.types import TypeSerializer
from botocore.exceptions import ClientError

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, TransientError

TABLE_PK = "PK"
_CONDITIONAL_CHECK_FAILED = "ConditionalCheckFailedException"


def user_key(tenant: str, user_id: str) -> str:
    return f"U#{tenant}#{user_id}"


def tenant_key(tenant: str) -> str:
    return f"T#{tenant}"


class QuotaRepository:
    def __init__(  # noqa: PLR0913 - one explicit bucket configuration
        self,
        session: AwsSessionFactory,
        table_name: str,
        *,
        user_capacity: int,
        user_refill_per_second: float,
        tenant_capacity: int,
        tenant_refill_per_second: float,
    ) -> None:
        self._session = session
        self._table_name = table_name
        self._user_capacity = user_capacity
        self._user_refill = user_refill_per_second
        self._tenant_capacity = tenant_capacity
        self._tenant_refill = tenant_refill_per_second
        self._serializer = TypeSerializer()

    async def try_reserve(
        self,
        *,
        tenant: str,
        user_id: str,
        tokens: int,
        now: float,
    ) -> bool:
        if not await self._reserve(
            user_key(tenant, user_id),
            tokens=tokens,
            now=now,
            capacity=self._user_capacity,
            refill=self._user_refill,
        ):
            return False
        return await self._reserve(
            tenant_key(tenant),
            tokens=tokens,
            now=now,
            capacity=self._tenant_capacity,
            refill=self._tenant_refill,
        )

    async def _reserve(
        self,
        key: str,
        *,
        tokens: int,
        now: float,
        capacity: int,
        refill: float,
    ) -> bool:
        values = {
            ":capacity": self._serializer.serialize(capacity),
            ":now": self._serializer.serialize(Decimal(str(now))),
            ":refill": self._serializer.serialize(Decimal(str(refill))),
            ":tokens": self._serializer.serialize(tokens),
        }
        try:
            async with self._session.client("dynamodb") as client:
                await client.update_item(
                    TableName=self._table_name,
                    Key={TABLE_PK: self._serializer.serialize(key)},
                    UpdateExpression=(
                        "SET #tokens = if_not_exists(#tokens, :capacity) "
                        "+ (:now - if_not_exists(#updatedAt, :now)) * :refill - :tokens, "
                        "#updatedAt = :now"
                    ),
                    ConditionExpression=(
                        "attribute_not_exists(#tokens) "
                        "OR #tokens + (:now - #updatedAt) * :refill >= :tokens"
                    ),
                    ExpressionAttributeNames={
                        "#tokens": "tokens",
                        "#updatedAt": "updatedAt",
                    },
                    ExpressionAttributeValues=values,
                )
        except ClientError as exc:
            if _error_code(exc) == _CONDITIONAL_CHECK_FAILED:
                return False
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "the quota store is unavailable",
                cause=exc,
            ) from exc
        return True


def _error_code(exc: ClientError) -> str:
    response: Any = exc.response
    error = response.get("Error", {}) if isinstance(response, dict) else {}
    return str(error.get("Code", ""))
