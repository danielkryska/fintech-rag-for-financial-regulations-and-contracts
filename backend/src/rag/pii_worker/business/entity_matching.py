"""Typed lookup keys and candidate narrowing for the entity registry."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from enum import StrEnum

from rag.pii_worker.business.models import NAME_TYPES, EntityType, Mention
from rag.pii_worker.business.name_parts import name_stems, normalize
from rag.pii_worker.repositories.registry import RegistryEntity

SWISS_NATIONAL_DIGITS = 10
POLISH_NATIONAL_DIGITS = 9


class MatchDecision(StrEnum):
    MATCHED = "matched"
    NEW = "new"
    AMBIGUOUS = "ambiguous"


def mention_keys(mention: Mention) -> frozenset[str]:
    if mention.type in NAME_TYPES:
        stems = name_stems(mention.text) or (normalize(mention.text),)
        return frozenset(_typed_key(mention.type, stem) for stem in stems if stem)
    # Structured identifiers are hashed for the lookup index, so GSI1 never holds
    # the plaintext value; the reversible form lives only in the AES-GCM ciphertext.
    return frozenset({_hashed_key(mention.type, _identifier_value(mention))})


def narrow(
    keys: frozenset[str],
    candidates: Sequence[RegistryEntity],
) -> tuple[MatchDecision, RegistryEntity | None]:
    top = _top_candidates(keys, candidates)
    if not top:
        return MatchDecision.NEW, None
    if len(top) == 1:
        return MatchDecision.MATCHED, top[0]
    return MatchDecision.AMBIGUOUS, None


def ambiguous_candidates(
    keys: frozenset[str],
    candidates: Sequence[RegistryEntity],
) -> list[RegistryEntity]:
    """All candidates tied at the best overlap score; none is chosen."""
    top = _top_candidates(keys, candidates)
    return top if len(top) > 1 else []


def _top_candidates(
    keys: frozenset[str],
    candidates: Sequence[RegistryEntity],
) -> list[RegistryEntity]:
    scored = [
        (len(candidate.keys & keys), candidate) for candidate in candidates if candidate.keys & keys
    ]
    if not scored:
        return []
    best = max(score for score, _ in scored)
    return [candidate for score, candidate in scored if score == best]


def _typed_key(entity_type: EntityType, value: str) -> str:
    return f"{entity_type.value.casefold()}:{value}"


def _hashed_key(entity_type: EntityType, value: str) -> str:
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()
    return _typed_key(entity_type, digest)


def _identifier_value(mention: Mention) -> str:
    text = mention.text
    if mention.type is EntityType.IBAN:
        return text.replace(" ", "").upper()
    if mention.type is EntityType.AHV:
        return re.sub(r"\D", "", text)
    if mention.type is EntityType.EMAIL:
        return text.casefold()
    if mention.type is EntityType.PHONE:
        return _phone_value(text)
    if mention.type is EntityType.BIRTH_DATE:
        day, month, year = text.split(".")
        return f"{year}-{month}-{day}"
    return normalize(text)


def _phone_value(text: str) -> str:
    digits = re.sub(r"\D", "", text)
    stripped = text.strip()
    if stripped.startswith("+"):
        return f"+{digits}"
    if digits.startswith("00"):
        return f"+{digits[2:]}"
    if len(digits) == SWISS_NATIONAL_DIGITS and digits.startswith("0"):
        return f"+41{digits[1:]}"
    if len(digits) == POLISH_NATIONAL_DIGITS:
        return f"+48{digits}"
    return f"+{digits}"
