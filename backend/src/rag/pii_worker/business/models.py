from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum


class EntityType(StrEnum):
    PERSON = "Person"
    ORGANIZATION = "Organization"
    ADDRESS = "Address"
    IBAN = "Iban"
    AHV = "Ahv"
    EMAIL = "Email"
    PHONE = "Phone"
    BIRTH_DATE = "BirthDate"


NAME_TYPES: frozenset[EntityType] = frozenset(
    {EntityType.PERSON, EntityType.ORGANIZATION, EntityType.ADDRESS}
)


class Layer(StrEnum):
    RULE = "rule"
    NER = "ner"


@dataclass(frozen=True, slots=True)
class DetectedSpan:
    start: int
    end: int
    type: EntityType
    score: float
    layer: Layer


@dataclass(frozen=True, slots=True)
class Mention:
    start: int
    end: int
    type: EntityType
    text: str
    score: float
    layer: Layer


@dataclass(frozen=True, slots=True)
class RedactionResult:
    counts: Mapping[str, int]
    in_review: int
