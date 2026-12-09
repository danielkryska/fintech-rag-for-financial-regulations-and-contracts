"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from rag.contracts.dtos.entitlements import Entitlements
from rag.contracts.dtos.provisional_tier import ProvisionalTier
from rag.contracts.dtos.ranked_passage import RankedPassage
from rag.contracts.dtos.search_info import SearchInfo


class ContextRequested(BaseModel):
    """Output of retrieval on context.requested. A results outcome carries fused passages and the
    filters used; insufficientContext and denied outcomes carry a reason code and skip the
    search result.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    outcome: Literal["results", "insufficientContext", "denied"]
    msgId: str = Field(min_length=1, max_length=64)
    userId: str = Field(min_length=1, max_length=128)
    tenant: str = Field(pattern="^[a-z0-9][a-z0-9-]{0,62}$")
    mode: Literal["normal", "retrievalOnly"]
    evaluation: bool
    entitlements: Entitlements
    piiBlock: str = Field(max_length=65536)
    provisionalTier: ProvisionalTier | None = None
    standaloneQuestion: str | None = Field(default=None, min_length=1, max_length=2000)
    passages: list[RankedPassage] | None = Field(default=None, min_length=1, max_length=20)
    search: SearchInfo | None = None
    reasonCode: str | None = Field(default=None, max_length=64, pattern="^[A-Z][A-Z0-9_]*$")
    hint: str | None = Field(default=None, min_length=1, max_length=256)
