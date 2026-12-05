"""HTTP client for the private NER provider.

The provider receives unredacted chunk text, so this repository never logs a
request or a response body. Connection failures, non-2xx responses, and
malformed payloads are transient: a redelivery may succeed.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Annotated, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from rag.commons.errors import ErrorCode, TransientError
from rag.pii_worker.business.models import DetectedSpan, EntityType, Layer

_NER_LABELS: dict[str, EntityType] = {
    "PER": EntityType.PERSON,
    "ORG": EntityType.ORGANIZATION,
    "LOC": EntityType.ADDRESS,
}


class _NerSpan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    start: Annotated[int, Field(ge=0)]
    end: Annotated[int, Field(ge=0)]
    type: Literal["PER", "ORG", "LOC"]
    score: float

    @model_validator(mode="after")
    def _ordered(self) -> _NerSpan:
        if self.end < self.start:
            raise ValueError("span end precedes start")
        return self


class _NerResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    spans: list[_NerSpan]


class _NerResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    results: list[_NerResult]


class NerRepository:
    def __init__(
        self,
        base_url: str,
        *,
        timeout_seconds: float = 10.0,
        batch_size: int = 64,
    ) -> None:
        if not base_url:
            raise ValueError("the NER URL is not configured")
        if batch_size < 1:
            raise ValueError("the NER batch size must be positive")
        self._url = f"{base_url.rstrip('/')}/detect"
        self._timeout_seconds = timeout_seconds
        self._batch_size = batch_size

    async def detect(self, texts: Sequence[str]) -> list[list[DetectedSpan]]:
        if not texts:
            return []
        results: list[list[DetectedSpan]] = []
        async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
            for start in range(0, len(texts), self._batch_size):
                batch = texts[start : start + self._batch_size]
                results.extend(await self._detect(client, batch))
        return results

    async def _detect(
        self,
        client: httpx.AsyncClient,
        texts: Sequence[str],
    ) -> list[list[DetectedSpan]]:
        try:
            response = await client.post(self._url, json={"texts": list(texts)})
        except httpx.HTTPError as exc:
            raise _unavailable(exc) from exc
        if response.is_error:
            raise _unavailable()
        try:
            payload = _NerResponse.model_validate(response.json())
        except (ValueError, ValidationError) as exc:
            raise _unavailable(exc) from exc
        if len(payload.results) != len(texts):
            raise _unavailable()
        return [
            [
                DetectedSpan(
                    start=span.start,
                    end=span.end,
                    type=_NER_LABELS[span.type],
                    score=span.score,
                    layer=Layer.NER,
                )
                for span in result.spans
            ]
            for result in payload.results
        ]


def _unavailable(cause: BaseException | None = None) -> TransientError:
    return TransientError(
        ErrorCode.DEPENDENCY_UNAVAILABLE,
        "the NER provider is unavailable",
        cause=cause,
    )
