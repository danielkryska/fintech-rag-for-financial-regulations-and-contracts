"""The audit entry collected by a unit of work.

Audit entries carry ids, stages, outcomes, and counts only. They have no field
for question text, chunk text, PII values, prompts, or answers.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Literal

from pydantic import ConfigDict, Field, field_validator

from rag.commons.messaging import CamelModel, to_camel
from rag.commons.telemetry import is_denied_field

_REASON_CODE = re.compile(r"^[A-Z][A-Z0-9_]*$")
_VERSION_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
MAX_REASON_CODE_CHARS = 64
MAX_VERSION_CHARS = 64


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
    reason_codes: list[str] = Field(default_factory=list, max_length=16)
    classifier_versions: dict[str, str] = Field(default_factory=dict)
    counts: dict[str, int] = Field(default_factory=dict)
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("reason_codes")
    @classmethod
    def _reason_codes_are_safe(cls, value: list[str]) -> list[str]:
        for code in value:
            if len(code) > MAX_REASON_CODE_CHARS or not _REASON_CODE.fullmatch(code):
                raise ValueError(f"invalid audit reason code: {code}")
            if is_denied_field(code):
                raise ValueError(f"deny-listed audit reason code: {code}")
        return value

    @field_validator("classifier_versions")
    @classmethod
    def _versions_are_safe(cls, value: dict[str, str]) -> dict[str, str]:
        for name, version in value.items():
            if not _VERSION_NAME.fullmatch(name) or not version or len(version) > MAX_VERSION_CHARS:
                raise ValueError(f"invalid classifier version entry: {name}")
        return value

    @field_validator("counts")
    @classmethod
    def _counts_are_safe(cls, value: dict[str, int]) -> dict[str, int]:
        for key, count in value.items():
            if is_denied_field(key):
                raise ValueError(f"deny-listed audit field: {key}")
            if count < 0:
                raise ValueError(f"audit count must be non-negative: {key}")
        return value
