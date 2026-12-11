from __future__ import annotations

import pytest
from context_fakes import C1, C2, P1, P2, chunk

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.context_builder.business.passage_assembly import assemble
from rag.contracts.dtos import RankedPassage


def _passage(chunk_id: str = C1, parent_id: str = P1, rank: int = 1) -> RankedPassage:
    return RankedPassage(
        chunkId=chunk_id,
        parentId=parent_id,
        rank=rank,
        score=0.9,
        foundBy=["bm25"],
    )


def test_a_child_and_parent_produce_a_titled_candidate() -> None:
    items = {
        C1: chunk(
            C1, text="Body text", section_path=("1 Intro", "Liability"), page_start=4, page_end=5
        ),
        P1: chunk(P1, parent_id=None, section_path=("1 Intro", "Liability")),
    }

    candidates, dropped = assemble(
        [_passage()],
        items,
        tenant="acme",
        acl_groups=frozenset({"/acme/geneva"}),
    )

    assert dropped == 0
    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.chunk_id == C1
    assert candidate.parent_id == P1
    assert candidate.title == "Liability"
    assert candidate.page_start == 4
    assert candidate.page_end == 5
    assert candidate.text == "Body text"


def test_a_missing_parent_uses_the_child_section_path() -> None:
    items = {C1: chunk(C1, section_path=("1 Intro", "Termination"))}

    candidates, _ = assemble(
        [_passage()],
        items,
        tenant="acme",
        acl_groups=frozenset({"/acme/geneva"}),
    )

    assert candidates[0].title == "Termination"


def test_an_empty_section_path_uses_the_default_title() -> None:
    items = {C1: chunk(C1, section_path=())}

    candidates, _ = assemble(
        [_passage()],
        items,
        tenant="acme",
        acl_groups=frozenset({"/acme/geneva"}),
    )

    assert candidates[0].title == "Document"


def test_a_tenant_mismatch_fails_closed() -> None:
    items = {C1: chunk(C1, tenant="other-tenant")}

    with pytest.raises(PermanentError) as raised:
        assemble([_passage()], items, tenant="acme", acl_groups=frozenset({"/acme/geneva"}))

    assert raised.value.code is ErrorCode.FORBIDDEN


def test_an_acl_mismatch_drops_the_passage() -> None:
    items = {C1: chunk(C1, acl_groups=("/acme/zurich",))}

    candidates, dropped = assemble(
        [_passage()],
        items,
        tenant="acme",
        acl_groups=frozenset({"/acme/geneva"}),
    )

    assert candidates == []
    assert dropped == 1


def test_an_empty_child_text_is_dropped() -> None:
    items = {C1: chunk(C1, text="   ")}

    candidates, dropped = assemble(
        [_passage()],
        items,
        tenant="acme",
        acl_groups=frozenset({"/acme/geneva"}),
    )

    assert candidates == []
    assert dropped == 1


def test_a_missing_child_is_transient() -> None:
    with pytest.raises(TransientError):
        assemble([_passage()], {}, tenant="acme", acl_groups=frozenset({"/acme/geneva"}))


def test_duplicate_parents_keep_the_first_ranked_chunk() -> None:
    items = {C1: chunk(C1), C2: chunk(C2), P1: chunk(P1, parent_id=None)}

    candidates, _ = assemble(
        [_passage(C1, P1, 1), _passage(C2, P1, 2)],
        items,
        tenant="acme",
        acl_groups=frozenset({"/acme/geneva"}),
    )

    assert [candidate.chunk_id for candidate in candidates] == [C1]


def test_passages_are_ordered_by_rank() -> None:
    items = {
        C1: chunk(C1),
        C2: chunk(C2),
        P1: chunk(P1, parent_id=None),
        P2: chunk(P2, parent_id=None),
    }

    candidates, _ = assemble(
        [_passage(C2, P2, 2), _passage(C1, P1, 1)],
        items,
        tenant="acme",
        acl_groups=frozenset({"/acme/geneva"}),
    )

    assert [candidate.chunk_id for candidate in candidates] == [C1, C2]
