"""DynamoDB access to the versioned static glossary.

The table is keyed by ``version`` and ``acronym``. Reads batch-get only the
candidate acronyms and cache the answers for a short time; a request for an
acronym not seen yet triggers one more batch read, so a warm worker does not
read the table per message.
"""

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from typing import Any

from botocore.exceptions import ClientError

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, TransientError

DEFAULT_CACHE_SECONDS = 300
MAX_BATCH_KEYS = 100


class GlossaryRepository:
    def __init__(
        self,
        session: AwsSessionFactory,
        table_name: str,
        *,
        version: int,
        ttl_seconds: int = DEFAULT_CACHE_SECONDS,
    ) -> None:
        self._session = session
        self._table = table_name
        self._version = version
        self._ttl_seconds = ttl_seconds
        self._entries: dict[str, str] = {}
        self._known: set[str] = set()
        self._expires_at = 0.0

    @property
    def version(self) -> int:
        return self._version

    async def get_entries(self, acronyms: Sequence[str]) -> dict[str, str]:
        requested = sorted({acronym.upper() for acronym in acronyms if acronym})
        if not requested:
            return {}
        now = time.monotonic()
        if now >= self._expires_at:
            self._entries.clear()
            self._known.clear()
        missing = [acronym for acronym in requested if acronym not in self._known]
        if missing:
            await self._read(missing)
            self._expires_at = now + self._ttl_seconds
        return {
            acronym: self._entries[acronym] for acronym in requested if acronym in self._entries
        }

    async def put_entries(self, entries: Mapping[str, str]) -> int:
        if not entries:
            return 0
        try:
            async with self._session.client("dynamodb") as client:
                for acronym in sorted(entries):
                    await client.put_item(
                        TableName=self._table,
                        Item=glossary_item(self._version, acronym, entries[acronym]),
                    )
        except ClientError as exc:
            raise _store_unavailable(exc) from exc
        return len(entries)

    async def _read(self, acronyms: Sequence[str]) -> None:
        for start in range(0, len(acronyms), MAX_BATCH_KEYS):
            chunk = acronyms[start : start + MAX_BATCH_KEYS]
            await self._read_chunk(chunk)

    async def _read_chunk(self, acronyms: Sequence[str]) -> None:
        try:
            async with self._session.client("dynamodb") as client:
                response = await client.batch_get_item(
                    RequestItems={
                        self._table: {
                            "Keys": glossary_keys(self._version, acronyms),
                            "ConsistentRead": True,
                        }
                    }
                )
        except ClientError as exc:
            raise _store_unavailable(exc) from exc
        if response.get("UnprocessedKeys"):
            raise _store_unavailable()
        try:
            for item in response.get("Responses", {}).get(self._table, []):
                self._entries[str(item["acronym"]["S"])] = str(item["definition"]["S"])
        except (KeyError, TypeError) as exc:
            raise _store_unavailable(exc) from exc
        self._known.update(acronyms)


def glossary_keys(version: int, acronyms: Sequence[str]) -> list[dict[str, dict[str, str]]]:
    return [{"version": {"N": str(version)}, "acronym": {"S": acronym}} for acronym in acronyms]


def glossary_item(version: int, acronym: str, definition: str) -> dict[str, Any]:
    return {
        "version": {"N": str(version)},
        "acronym": {"S": acronym},
        "definition": {"S": definition},
    }


def _store_unavailable(cause: BaseException | None = None) -> TransientError:
    return TransientError(
        ErrorCode.DEPENDENCY_UNAVAILABLE,
        "the glossary store is unavailable",
        cause=cause,
    )
