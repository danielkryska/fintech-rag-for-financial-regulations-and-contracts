"""Structured answer output: the per-message JSON contract.

The model returns one JSON object with the answer split into segments and the
numbered citations it used. The Pydantic model rejects extra fields and bounds
the lists; the semantic checks (allowed placeholders, known citations, PII-like
strings) live in ``validation.py``.
"""

from __future__ import annotations

import json
from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict, Field, ValidationError

MAX_SEGMENTS = 20
MAX_CITATIONS = 20


class AnswerPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    segments: list[str] = Field(min_length=1, max_length=MAX_SEGMENTS)
    citations: list[int] = Field(min_length=1, max_length=MAX_CITATIONS)

    @property
    def text(self) -> str:
        return " ".join(self.segments)


def parse_answer_payload(raw: str) -> AnswerPayload | None:
    try:
        payload: object = json.loads(_json_body(raw))
    except ValueError:
        return None
    if not isinstance(payload, dict):
        return None
    try:
        return AnswerPayload.model_validate(payload)
    except ValidationError:
        return None


def structured_output_instruction(allowed_keys: Sequence[str]) -> str:
    keys = ", ".join(allowed_keys) if allowed_keys else "none"
    return (
        "Return one JSON object only, with no markdown and no surrounding text: "
        '{"segments": ["answer text"], "citations": [1]}. '
        "Every citation number must refer to a passage number above, and every [n] "
        "in the text must also appear in citations. Copy placeholders exactly and "
        f"use only these keys: {keys}."
    )


def _json_body(raw: str) -> str:
    text = raw.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1]
        text = text.rsplit("```", 1)[0].strip()
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end < start:
        return text
    return text[start : end + 1]


__all__ = [
    "AnswerPayload",
    "parse_answer_payload",
    "structured_output_instruction",
]
