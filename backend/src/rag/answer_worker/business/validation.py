"""Deterministic output validation for the structured answer.

A generated answer must cite at least one known numbered passage, may only use
placeholder keys the prompt allowed, and must not contain PII-like strings. The
NLI claim check (ADR-0013) runs after this validator in the service.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from rag.answer_worker.business.answer_schema import AnswerPayload

_CITATION = re.compile(r"\[(\d+)\]")
_PLACEHOLDER = re.compile(r"<[A-Za-z]+_(?:t)?[0-9]+>")
_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,2})?\b")
_AHV = re.compile(r"\b756[.\s]?\d{4}[.\s]?\d{4}[.\s]?\d{2}\b")
_PHONE = re.compile(r"\+?\d[\d\s().-]{7,}\d")
_MIN_PHONE_DIGITS = 9

EMPTY_ANSWER = "EMPTY_ANSWER"
MISSING_CITATION = "MISSING_CITATION"
UNKNOWN_CITATION = "UNKNOWN_CITATION"
UNKNOWN_PLACEHOLDER = "UNKNOWN_PLACEHOLDER"
PII_EMAIL = "PII_EMAIL"
PII_IBAN = "PII_IBAN"
PII_AHV = "PII_AHV"
PII_PHONE = "PII_PHONE"


@dataclass(frozen=True, slots=True)
class ValidationResult:
    ok: bool
    reason: str | None = None


def validate_payload(
    payload: AnswerPayload,
    allowed_keys: Sequence[str],
    citation_map: Mapping[str, str],
) -> ValidationResult:
    text = payload.text.strip()
    if not text:
        return ValidationResult(False, EMPTY_ANSWER)
    inline = [int(value) for value in _CITATION.findall(text)]
    numbers = set(payload.citations) | set(inline)
    if not numbers:
        return ValidationResult(False, MISSING_CITATION)
    if any(number < 1 or str(number) not in citation_map for number in numbers):
        return ValidationResult(False, UNKNOWN_CITATION)
    allowed = set(allowed_keys)
    if any(match.group(0) not in allowed for match in _PLACEHOLDER.finditer(text)):
        return ValidationResult(False, UNKNOWN_PLACEHOLDER)
    pii = _pii_reason(text)
    if pii is not None:
        return ValidationResult(False, pii)
    return ValidationResult(True)


def _pii_reason(text: str) -> str | None:
    if _EMAIL.search(text):
        return PII_EMAIL
    if _IBAN.search(text):
        return PII_IBAN
    if _AHV.search(text):
        return PII_AHV
    if _looks_like_phone(text):
        return PII_PHONE
    return None


def _looks_like_phone(text: str) -> bool:
    for match in _PHONE.finditer(text):
        if len(re.sub(r"\D", "", match.group(0))) >= _MIN_PHONE_DIGITS:
            return True
    return False


__all__ = ["ValidationResult", "validate_payload"]
