"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class DocumentUpdateRequest(BaseModel):
    """Body of PATCH /documents/{docId}. At least one field must be present; records-admin only."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    filename: str | None = Field(default=None, min_length=1, max_length=255)
    docClass: Literal["general", "regulated", "client"] | None = None
    aclGroups: list[str] | None = Field(default=None, min_length=1, max_length=16)

    @model_validator(mode="after")
    def _require_one_field(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("at least one field must be provided")
        return self
