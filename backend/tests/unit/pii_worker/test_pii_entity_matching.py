from __future__ import annotations

from rag.pii_worker.business.entity_matching import MatchDecision, mention_keys, narrow
from rag.pii_worker.business.models import EntityType, Layer, Mention
from rag.pii_worker.repositories.registry import RegistryEntity


def _mention(text: str, entity_type: EntityType) -> Mention:
    return Mention(
        start=0,
        end=len(text),
        type=entity_type,
        text=text,
        score=1.0,
        layer=Layer.NER,
    )


def test_person_keys_use_the_stem_index() -> None:
    keys = mention_keys(_mention("Anna Meier", EntityType.PERSON))

    assert keys == frozenset({"person:ann", "person:mei"})


def test_phone_formats_share_one_typed_key() -> None:
    international = mention_keys(_mention("+41 79 123 45 67", EntityType.PHONE))
    national = mention_keys(_mention("079 123 45 67", EntityType.PHONE))

    assert international == national == frozenset({"phone:+41791234567"})


def test_email_keys_are_case_insensitive() -> None:
    keys = mention_keys(_mention("Anna.Meier@Example.CH", EntityType.EMAIL))

    assert keys == frozenset({"email:anna.meier@example.ch"})


def test_birth_date_keys_use_iso_order() -> None:
    keys = mention_keys(_mention("01.02.1980", EntityType.BIRTH_DATE))

    assert keys == frozenset({"birthdate:1980-02-01"})


def test_a_unique_candidate_matches() -> None:
    candidate = RegistryEntity(
        entity_id="e1",
        placeholder="Person_1",
        keys=frozenset({"person:ann", "person:mei"}),
    )

    decision, matched = narrow(
        frozenset({"person:ann", "person:mei"}),
        [candidate],
    )

    assert decision is MatchDecision.MATCHED
    assert matched is candidate


def test_the_candidate_with_the_largest_overlap_wins() -> None:
    exact = RegistryEntity("e1", "Person_1", frozenset({"person:ann", "person:mei"}))
    partial = RegistryEntity("e2", "Person_2", frozenset({"person:ann", "person:schm"}))

    decision, matched = narrow(frozenset({"person:ann", "person:mei"}), [partial, exact])

    assert decision is MatchDecision.MATCHED
    assert matched is exact


def test_a_tie_is_ambiguous() -> None:
    left = RegistryEntity("e1", "Person_1", frozenset({"person:ann"}))
    right = RegistryEntity("e2", "Person_2", frozenset({"person:ann"}))

    decision, matched = narrow(frozenset({"person:ann", "person:mei"}), [left, right])

    assert decision is MatchDecision.AMBIGUOUS
    assert matched is None


def test_no_candidate_is_a_new_entity() -> None:
    decision, matched = narrow(frozenset({"person:ann"}), [])

    assert decision is MatchDecision.NEW
    assert matched is None
