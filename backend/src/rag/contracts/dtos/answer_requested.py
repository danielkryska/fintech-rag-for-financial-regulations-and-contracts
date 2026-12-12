"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from rag.contracts.dtos.answer_prompt import AnswerPrompt


class AnswerRequested(BaseModel):
    """Output of the context builder on answer.requested. A ready outcome carries the numbered
    prompt, the citation map, the resolved PII block, and the tier; insufficientContext and
    denied outcomes skip the model call.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    outcome: Literal["ready", "insufficientContext", "denied"]
    msgId: str = Field(min_length=1, max_length=64)
    userId: str = Field(min_length=1, max_length=128)
    tenant: str = Field(pattern="^[a-z0-9][a-z0-9-]{0,62}$")
    mode: Literal["normal", "retrievalOnly"]
    evaluation: bool = False
    riskTier: Literal["low", "standard"]
    riskReasons: list[str] | None = Field(default=None, max_length=16)
    classifierVersion: str | None = Field(default=None, min_length=1, max_length=64)
    evidenceVersion: str | None = Field(default=None, min_length=1, max_length=64)
    privateTenant: bool
    prompt: AnswerPrompt | None = None
    citationMap: dict[str, str] | None = None
    piiBlock: dict[str, str] | None = None
    reasonCode: str | None = Field(default=None, max_length=64, pattern="^[A-Z][A-Z0-9_]*$")
    hint: str | None = Field(default=None, min_length=1, max_length=256)
