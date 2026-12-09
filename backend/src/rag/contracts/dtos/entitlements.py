"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Entitlements(BaseModel):
    """Entitlements resolved at query time from the caller's token. Every list may be empty, but
    an empty entitlement set makes the pipeline fail closed before any retrieval call.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    roles: list[str] = Field(max_length=32)
    scopes: list[str] = Field(max_length=32)
    groups: list[str] = Field(max_length=64)
    classes: list[Literal["general", "regulated", "client"]] = Field(max_length=3)
