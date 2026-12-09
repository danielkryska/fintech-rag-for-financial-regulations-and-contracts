"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from rag.contracts.dtos.search_filters import SearchFilters


class SearchInfo(BaseModel):
    """Search metadata attached to the ranked passages so the context builder and the audit trail
    can see the filters used and any degradation.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    filters: SearchFilters
    rerank: Literal["applied", "fallback", "none"]
    rewritten: bool
    top1: float = Field(ge=0)
    margin: float = Field(ge=0)
    degraded: list[Literal["RERANK_FALLBACK", "RERANK_DOWN", "ONE_RETRIEVER"]] | None = None
