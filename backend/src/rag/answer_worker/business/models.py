from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from pydantic import ConfigDict, Field

from rag.commons.messaging import CamelModel, to_camel


@dataclass(frozen=True, slots=True)
class ChatUsage:
    tokens_in: int
    tokens_out: int
    model: str
    cost_usd: float
    cancelled: bool = False

    def with_cancelled(self, *, cancelled: bool) -> ChatUsage:
        return ChatUsage(
            tokens_in=self.tokens_in,
            tokens_out=self.tokens_out,
            model=self.model,
            cost_usd=self.cost_usd,
            cancelled=cancelled,
        )


class AnswerAuditRecord(CamelModel):
    """Final answer audit: ids, counts, and codes only; no prompt or answer text."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        extra="forbid",
        frozen=True,
    )

    tenant: str = Field(min_length=1)
    stage: Literal["answer"] = "answer"
    outcome: Literal["ok", "denied", "skipped", "failed"]
    msg_id: str = Field(min_length=1, max_length=64)
    actor_id: str = Field(min_length=1, max_length=128)
    model: str = Field(min_length=1, max_length=128)
    prompt_version: str = Field(min_length=1, max_length=64)
    sources: list[str] = Field(default_factory=list, max_length=20)
    tokens_in: int = Field(ge=0)
    tokens_out: int = Field(ge=0)
    cost_usd: float | None = Field(default=None, ge=0)
    risk_tier: Literal["low", "standard"]
    risk_reasons: list[str] = Field(default_factory=list, max_length=16)
    classifier_version: str | None = Field(default=None, min_length=1, max_length=64)
    evidence_version: str | None = Field(default=None, min_length=1, max_length=64)
    rehydrated: int = Field(ge=0)
    unknown_keys: int = Field(default=0, ge=0)
    escalated: int = Field(default=0, ge=0)
    evaluation: bool = False
    reason_code: str | None = Field(default=None, max_length=64, pattern="^[A-Z][A-Z0-9_]*$")
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
