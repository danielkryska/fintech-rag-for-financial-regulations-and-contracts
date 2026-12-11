"""The audit entry collected by a unit of work.

Audit entries carry ids, stages, outcomes, and counts only. They have no field
for question text, chunk text, PII values, prompts, or answers.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import ConfigDict, Field, field_validator

from rag.commons.messaging import CamelModel, to_camel
from rag.commons.telemetry import is_denied_field


class AuditEntry(CamelModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        extra="forbid",
        frozen=True,
    )

    tenant: str = Field(min_length=1)
    stage: str = Field(min_length=1)
    outcome: Literal["ok", "failed", "denied", "skipped", "rejected"] = "ok"
    doc_id: str | None = None
    doc_version: int | None = Field(default=None, ge=1)
    glossary_version: int | None = Field(default=None, ge=1)
    classifier_version: str | None = Field(default=None, min_length=1, max_length=64)
    msg_id: str | None = None
    actor_id: str | None = None
    trace_id: str | None = None
    reason_code: str | None = Field(default=None, max_length=64, pattern="^[A-Z][A-Z0-9_]*$")
    counts: dict[str, int] = Field(default_factory=dict)
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("counts")
    @classmethod
    def _counts_are_safe(cls, value: dict[str, int]) -> dict[str, int]:
        for key, count in value.items():
            if is_denied_field(key):
                raise ValueError(f"deny-listed audit field: {key}")
            if count < 0:
                raise ValueError(f"audit count must be non-negative: {key}")
        return value
