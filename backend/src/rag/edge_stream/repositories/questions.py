"""Strongly consistent read of the asker's question record."""

from __future__ import annotations

from dataclasses import dataclass

from botocore.exceptions import ClientError

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, TransientError

TABLE_PK = "PK"


@dataclass(frozen=True, slots=True)
class QuestionRecord:
    msg_id: str
    user_id: str
    tenant: str
    status: str


class QuestionRepository:
    def __init__(self, session: AwsSessionFactory, table_name: str) -> None:
        self._session = session
        self._table_name = table_name

    async def get(self, msg_id: str) -> QuestionRecord | None:
        try:
            async with self._session.client("dynamodb") as client:
                response = await client.get_item(
                    TableName=self._table_name,
                    Key={TABLE_PK: {"S": msg_id}},
                    ConsistentRead=True,
                )
        except ClientError as exc:
            raise _store_unavailable(exc) from exc
        item = response.get("Item")
        if not isinstance(item, dict):
            return None
        try:
            return QuestionRecord(
                msg_id=str(item["PK"]["S"]),
                user_id=str(item["userId"]["S"]),
                tenant=str(item["tenant"]["S"]),
                status=str(item["status"]["S"]),
            )
        except (KeyError, TypeError) as exc:
            raise _store_unavailable(exc) from exc


def _store_unavailable(cause: BaseException | None = None) -> TransientError:
    return TransientError(
        ErrorCode.DEPENDENCY_UNAVAILABLE,
        "the questions store is unavailable",
        cause=cause,
    )
