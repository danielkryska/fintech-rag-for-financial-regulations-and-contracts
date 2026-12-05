from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from rag.pii_worker.business.name_parts import name_stems, normalize, stem_token


def test_stems_are_lowercase_and_strip_diacritics() -> None:
    assert name_stems("Zürich") == ("zurich",)
    assert name_stems("Müller") == ("mull",)


def test_polish_diacritics_are_transliterated() -> None:
    assert name_stems("Łukasz") == ("lukasz",)


def test_inflected_polish_name_parts_share_a_stem() -> None:
    assert name_stems("Kowalski") == name_stems("Kowalskiego") == ("kowal",)


def test_polish_plural_genitive_shares_a_stem() -> None:
    assert name_stems("Kowalów") == name_stems("Kowalski") == ("kowal",)


def test_french_plural_shares_a_stem() -> None:
    assert name_stems("Molières") == name_stems("Molière") == ("mol",)


def test_german_and_french_inflections_share_a_stem() -> None:
    assert name_stems("Meier") == name_stems("Meiers")
    assert name_stems("Marie") == name_stems("Maria")


def test_italian_inflections_share_a_stem() -> None:
    assert name_stems("Rossi") == name_stems("Rosso") == name_stems("Rossa")


def test_single_letter_initials_are_ignored() -> None:
    assert name_stems("J. Kowalski") == ("kowal",)
    assert "kowal" in name_stems("Jan Kowalski")


def test_multiple_name_parts_are_deterministic() -> None:
    assert name_stems("Anna Maria Meier") == ("ann", "mar", "mei")


def test_empty_text_has_no_stems() -> None:
    assert name_stems("") == ()
    assert name_stems("! ? .") == ()


@given(st.text(max_size=40))
def test_stem_token_is_idempotent(value: str) -> None:
    stem = stem_token(normalize(value))

    assert stem_token(stem) == stem


@pytest.mark.parametrize(
    "value",
    ["000AYYYY", "Meier", "Kowalskiego", "Kowalów", "Molières", "Müller", "Rossi", "Warszawie"],
)
def test_stem_token_is_a_fixed_point(value: str) -> None:
    stem = stem_token(normalize(value))

    assert stem_token(stem) == stem


def test_a_long_suffix_chain_stems_to_a_fixed_point() -> None:
    assert stem_token("000AYYYY") == "000"
    assert stem_token("000") == "000"
