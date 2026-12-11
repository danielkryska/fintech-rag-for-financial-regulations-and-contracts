from __future__ import annotations

import json
from pathlib import Path

from rag.query_prep.business.glossary import (
    GlossarySnapshot,
    acronym_candidates,
    expand_embedding_text,
)
from rag.query_prep.business.search_text import bm25_text, embedding_text

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "glossary.json"


def test_the_fixture_is_versioned_uppercase_entries() -> None:
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))

    assert payload["version"] == 1
    assert payload["entries"]
    assert all(acronym == acronym.upper() for acronym in payload["entries"])
    assert all(
        isinstance(definition, str) and definition for definition in payload["entries"].values()
    )


def test_acronym_candidates_ignore_placeholders_and_ordinary_words() -> None:
    assert acronym_candidates("When is the KYC deadline for <Person_17>?") == ("KYC",)


def test_acronym_candidates_keep_mixed_case_finance_terms() -> None:
    assert acronym_candidates("What does FinIA require under FINMA?") == ("FINIA", "FINMA")


def test_acronym_candidates_are_deduplicated() -> None:
    assert acronym_candidates("KYC for KYC") == ("KYC",)


def test_acronym_candidates_are_empty_without_uppercase_terms() -> None:
    assert acronym_candidates("What is the deadline?") == ()


def test_snapshot_counts_the_expanded_entries() -> None:
    snapshot = GlossarySnapshot(version=1, entries={"LCR": "Liquidity Coverage Ratio"})

    assert snapshot.expanded == 1
    assert snapshot.version == 1


def test_embedding_text_expands_an_acronym_inline() -> None:
    entries = {"LCR": "Liquidity Coverage Ratio"}

    embed = embedding_text("What is the LCR requirement?", entries)

    assert embed == "What is the LCR (Liquidity Coverage Ratio) requirement?"


def test_embedding_text_does_not_expand_twice() -> None:
    entries = {"LCR": "Liquidity Coverage Ratio"}

    text = "The LCR (Liquidity Coverage Ratio) requirement"

    assert embedding_text(text, entries) == text


def test_embedding_text_matches_only_a_whole_acronym() -> None:
    entries = {"LCR": "Liquidity Coverage Ratio"}

    assert embedding_text("KYCX is not LCR", entries) == (
        "KYCX is not LCR (Liquidity Coverage Ratio)"
    )


def test_bm25_text_adds_expansion_terms() -> None:
    entries = {"KYC": "Know Your Customer"}

    assert bm25_text("What is the KYC deadline?", entries) == ("kyc deadline know your customer")


def test_expand_embedding_text_expands_in_a_stable_order() -> None:
    entries = {"FINMA": "Swiss Financial Market Supervisory Authority", "LCR": "Liquidity"}

    expanded = expand_embedding_text("LCR and FINMA", entries)

    assert expanded == ("LCR (Liquidity) and FINMA (Swiss Financial Market Supervisory Authority)")
