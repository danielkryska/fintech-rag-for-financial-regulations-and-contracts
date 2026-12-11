"""Idempotent answer usage accounting in ``rag-quota``.

The usage marker ``M#<msgId>`` is written conditionally in the same transaction
as the per-user and per-tenant usage counters. A redelivery cancels the
transaction on the marker and counts as success; the token-bucket balance that
the BFF reserved at intake is not touched.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from boto3.dynamodb.types import TypeSerializer
from botocore.exceptions import ClientError

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, TransientError

USAGE_PK_PREFIX = "M#"
USER_PK_PREFIX = "U#"
TENANT_PK_PREFIX = "T#"
USAGE_TTL_SECONDS = 86_400
_TRANSACTION_CANCELED = "TransactionCanceledException"


class AnswerUsageRepository:
    def __init__(self, session: AwsSessionFactory, table_name: str) -> None:
        self._session = session
        self._table_name = table_name
        self._serializer = TypeSerializer()

    async def add_usage(  # noqa: PLR0913 - one usage record's explicit fields
        self,
        *,
        tenant: str,
        user_id: str,
        msg_id: str,
        tokens_in: int,
        tokens_out: int,
        cost_usd: float,
        now: datetime,
    ) -> None:
        values = {
            ":tin": self._serializer.serialize(tokens_in),
            ":tout": self._serializer.serialize(tokens_out),
            ":cost": self._serializer.serialize(Decimal(str(cost_usd))),
            ":one": self._serializer.serialize(1),
        }
        update_names = {
            "#tin": "usedTokens",
            "#tout": "usedTokensOut",
            "#cost": "usedCost",
            "#count": "usageCount",
        }
        update_expression = "ADD #tin :tin, #tout :tout, #cost :cost, #count :one"
        marker = {
            "PK": {"S": f"{USAGE_PK_PREFIX}{msg_id}"},
            "tenant": {"S": tenant},
            "userId": {"S": user_id},
            "tokensIn": self._serializer.serialize(tokens_in),
            "tokensOut": self._serializer.serialize(tokens_out),
            "costUsd": self._serializer.serialize(Decimal(str(cost_usd))),
            "createdAt": {"S": now.astimezone(UTC).isoformat()},
            "expiresAt": {"N": str(int(now.timestamp()) + USAGE_TTL_SECONDS)},
        }
        items: list[dict[str, Any]] = [
            {
                "Put": {
                    "TableName": self._table_name,
                    "Item": marker,
                    "ConditionExpression": "attribute_not_exists(PK)",
                }
            }
        ]
        for key in (
            f"{USER_PK_PREFIX}{tenant}#{user_id}",
            f"{TENANT_PK_PREFIX}{tenant}",
        ):
            items.append(
                {
                    "Update": {
                        "TableName": self._table_name,
                        "Key": {"PK": {"S": key}},
                        "UpdateExpression": update_expression,
                        "ExpressionAttributeNames": dict(update_names),
                        "ExpressionAttributeValues": dict(values),
                    }
                }
            )
        try:
            async with self._session.client("dynamodb") as client:
                await client.transact_write_items(TransactItems=items)
        except ClientError as exc:
            if _error_code(exc) == _TRANSACTION_CANCELED:
                return
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "the quota store is unavailable",
                cause=exc,
            ) from exc


def _error_code(exc: ClientError) -> str:
    response: Any = exc.response
    error = response.get("Error", {}) if isinstance(response, dict) else {}
    return str(error.get("Code", ""))
