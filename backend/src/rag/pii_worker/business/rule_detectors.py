"""Deterministic detectors for structured personal identifiers."""

from __future__ import annotations

import re

from rag.pii_worker.business.models import DetectedSpan, EntityType, Layer

RULE_SCORE = 1.0
BIRTH_KEYWORD_DISTANCE = 30
MIN_IBAN_LENGTH = 15
MAX_IBAN_LENGTH = 34
MIN_PHONE_DIGITS = 7
MAX_PHONE_DIGITS = 15
EAN13_LENGTH = 13

_IBAN = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{1,4}){2,8}(?![A-Za-z0-9])")
_AHV = re.compile(r"(?<!\d)756[.\s]?\d{4}[.\s]?\d{4}[.\s]?\d{2}(?!\d)")
_EMAIL = re.compile(
    r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"
    r"(?![A-Za-z0-9.-])"
)
_E164 = re.compile(r"(?<![\d+])\+(?:[0-9][ .-]?){6,14}[0-9](?!\d)")
_INTERNATIONAL_00 = re.compile(r"(?<!\d)00(?:[0-9][ .-]?){7,14}[0-9](?!\d)")
_SWISS_NATIONAL = re.compile(
    r"(?<!\d)0(?:7[5-9]|[1-6]\d|8[1-9]|9[1-9])[ .-]?\d{3}[ .-]?\d{2}[ .-]?\d{2}(?!\d)"
)
_POLISH_NATIONAL = re.compile(r"(?<!\d)(?:5\d{2}|6\d{2}|7\d{2}|8\d{2})[ .-]?\d{3}[ .-]?\d{3}(?!\d)")
_BIRTH_DATE = re.compile(r"(?<!\d)(?:0[1-9]|[12]\d|3[01])\.(?:0[1-9]|1[0-2])\.(?:19|20)\d{2}(?!\d)")
_BIRTH_KEYWORD = re.compile(r"\b(?:born|dob|date\s+of\s+birth)\b", re.IGNORECASE)


def detect_rules(text: str) -> list[DetectedSpan]:
    spans: list[DetectedSpan] = []
    spans.extend(_detect_ibans(text))
    spans.extend(_detect_ahvs(text))
    spans.extend(_detect_emails(text))
    spans.extend(_detect_phones(text))
    spans.extend(_detect_birth_dates(text))
    return spans


def _detect_ibans(text: str) -> list[DetectedSpan]:
    spans: list[DetectedSpan] = []
    for match in _IBAN.finditer(text):
        candidate = match.group().replace(" ", "").upper()
        if MIN_IBAN_LENGTH <= len(candidate) <= MAX_IBAN_LENGTH and _iban_mod97(candidate):
            spans.append(_span(match.start(), match.end(), EntityType.IBAN))
    return spans


def _detect_ahvs(text: str) -> list[DetectedSpan]:
    spans: list[DetectedSpan] = []
    for match in _AHV.finditer(text):
        digits = re.sub(r"\D", "", match.group())
        if digits.startswith("756") and _ean13_valid(digits):
            spans.append(_span(match.start(), match.end(), EntityType.AHV))
    return spans


def _detect_emails(text: str) -> list[DetectedSpan]:
    return [_span(match.start(), match.end(), EntityType.EMAIL) for match in _EMAIL.finditer(text)]


def _detect_phones(text: str) -> list[DetectedSpan]:
    spans: list[DetectedSpan] = []
    for pattern in (_E164, _INTERNATIONAL_00, _SWISS_NATIONAL, _POLISH_NATIONAL):
        for match in pattern.finditer(text):
            digits = re.sub(r"\D", "", match.group())
            if MIN_PHONE_DIGITS <= len(digits) <= MAX_PHONE_DIGITS:
                spans.append(_span(match.start(), match.end(), EntityType.PHONE))
    return spans


def _detect_birth_dates(text: str) -> list[DetectedSpan]:
    keywords = list(_BIRTH_KEYWORD.finditer(text))
    spans: list[DetectedSpan] = []
    for match in _BIRTH_DATE.finditer(text):
        if any(_within_distance(match, keyword) for keyword in keywords):
            spans.append(_span(match.start(), match.end(), EntityType.BIRTH_DATE))
    return spans


def _within_distance(date: re.Match[str], keyword: re.Match[str]) -> bool:
    if keyword.end() <= date.start():
        return date.start() - keyword.end() <= BIRTH_KEYWORD_DISTANCE
    if date.end() <= keyword.start():
        return keyword.start() - date.end() <= BIRTH_KEYWORD_DISTANCE
    return True


def _span(start: int, end: int, entity_type: EntityType) -> DetectedSpan:
    return DetectedSpan(
        start=start,
        end=end,
        type=entity_type,
        score=RULE_SCORE,
        layer=Layer.RULE,
    )


def _iban_mod97(iban: str) -> bool:
    if not iban[:2].isalpha() or not iban[2:4].isdigit():
        return False
    rearranged = iban[4:] + iban[:4]
    if not rearranged.isalnum():
        return False
    digits = "".join(str(int(char, 36)) for char in rearranged)
    return int(digits) % 97 == 1


def _ean13_valid(digits: str) -> bool:
    if len(digits) != EAN13_LENGTH or not digits.isdigit():
        return False
    total = sum(int(digit) * (3 if index % 2 else 1) for index, digit in enumerate(digits[:12]))
    return (10 - total % 10) % 10 == int(digits[12])
