"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from rag.contracts.dtos.entitlements import Entitlements
from rag.contracts.dtos.guard_result import GuardResult
from rag.contracts.dtos.provisional_tier import ProvisionalTier


class PreparedQueryMessage(BaseModel):
    """Output of query preparation on query.prepared. A prepared outcome carries the standalone
    question, the search texts, and the provisional tier; a denied outcome carries a reason
    code and skips retrieval.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    outcome: Literal["prepared", "denied"]
    msgId: str = Field(min_length=1, max_length=64)
    userId: str = Field(min_length=1, max_length=128)
    tenant: str = Field(pattern="^[a-z0-9][a-z0-9-]{0,62}$")
    entitlements: Entitlements
    mode: Literal["normal", "retrievalOnly"]
    evaluation: bool
    piiBlock: str = Field(max_length=65536)
    fileIds: list[str] | None = None
    standaloneQuestion: str | None = Field(default=None, min_length=1, max_length=2000)
    bm25Query: str | None = Field(default=None, min_length=1, max_length=4000)
    embeddingText: str | None = Field(default=None, min_length=1, max_length=4000)
    entityIds: list[str] | None = Field(default=None, max_length=128)
    glossaryVersion: int | None = Field(default=None, ge=1)
    provisionalTier: ProvisionalTier | None = None
    guard: GuardResult | None = None
    reasonCode: str | None = Field(default=None, max_length=64, pattern="^[A-Z][A-Z0-9_]*$")
    hint: str | None = Field(default=None, min_length=1, max_length=256)
