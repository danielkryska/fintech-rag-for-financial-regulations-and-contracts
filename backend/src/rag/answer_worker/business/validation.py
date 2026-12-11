"""Deterministic output validation for the low-tier escalation gate.

A low-tier answer must cite at least one numbered passage and may only use
placeholder keys the prompt allowed. The NLI claim check (ADR-0013) lands with
the answer worker in step 6 behind the same validator seam.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

_CITATION = re.compile(r"\[(\d+)\]")
_PLACEHOLDER = re.compile(r"<[A-Za-z]+_(?:t)?[0-9]+>")

EMPTY_ANSWER = "EMPTY_ANSWER"
MISSING_CITATION = "MISSING_CITATION"
UNKNOWN_CITATION = "UNKNOWN_CITATION"
UNKNOWN_PLACEHOLDER = "UNKNOWN_PLACEHOLDER"


@dataclass(frozen=True, slots=True)
class ValidationResult:
    ok: bool
    reason: str | None = None


def validate_answer(
    raw_answer: str,
    allowed_keys: Sequence[str],
    citation_map: Mapping[str, str],
) -> ValidationResult:
    text = raw_answer.strip()
    if not text:
        return ValidationResult(False, EMPTY_ANSWER)
    citations = [int(value) for value in _CITATION.findall(text)]
    if not citations:
        return ValidationResult(False, MISSING_CITATION)
    if any(str(number) not in citation_map for number in citations):
        return ValidationResult(False, UNKNOWN_CITATION)
    allowed = set(allowed_keys)
    if any(match.group(0) not in allowed for match in _PLACEHOLDER.finditer(text)):
        return ValidationResult(False, UNKNOWN_PLACEHOLDER)
    return ValidationResult(True)


__all__ = ["ValidationResult", "validate_answer"]
