"""The camelCase base model used by worker input and output DTOs."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

__all__ = ["CamelModel", "to_camel"]


class CamelModel(BaseModel):
    """Base DTO: camelCase on the wire, snake_case in Python, unknown keys fail."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        extra="forbid",
    )
