from __future__ import annotations

from rag.context_builder.business.models import PassageCandidate
from rag.context_builder.business.tier import evidence_tier
from rag.contracts.dtos import ProvisionalTier, SearchFilters, SearchInfo


def _low() -> ProvisionalTier:
    return ProvisionalTier(tier="low", reasons=["LOOKUP_INTENT"], confidence=0.82)


def _search(**overrides: object) -> SearchInfo:
    values: dict[str, object] = {
        "filters": SearchFilters(tenant="acme", aclGroups=["/acme/geneva"]),
        "rerank": "applied",
        "rewritten": False,
        "top1": 0.88,
        "margin": 0.21,
        "degraded": [],
    }
    values.update(overrides)
    return SearchInfo.model_validate(values)


def _passage(
    *,
    doc_class: str = "general",
    text: str = "The deadline is 31 March.",
) -> PassageCandidate:
    return PassageCandidate(
        chunk_id="0000000000000001",
        parent_id="000000000000000a",
        title="Deadline",
        page_start=1,
        page_end=1,
        text=text,
        rank=1,
        doc_class=doc_class,
    )


def _tier(search: SearchInfo | None = None, *passages: PassageCandidate):
    return evidence_tier(
        _low(),
        passages or (_passage(),),
        search or _search(),
        min_top_score=0.30,
        min_margin=0.05,
    )


def test_a_general_high_scoring_evidence_keeps_the_low_tier() -> None:
    decision = _tier()

    assert decision.tier == "low"
    assert decision.reasons == ("GENERAL_ONLY",)
    assert decision.promoted is False


def test_a_standard_provisional_tier_is_never_lowered() -> None:
    decision = evidence_tier(
        ProvisionalTier(tier="standard", reasons=["ENTITY_PRESENT"], confidence=0.9),
        [_passage()],
        _search(),
        min_top_score=0.30,
        min_margin=0.05,
    )

    assert decision.tier == "standard"
    assert decision.promoted is False


def test_a_missing_reranker_promotes_the_low_tier() -> None:
    decision = _tier(_search(rerank="none"))

    assert decision.tier == "standard"
    assert "RERANK_NOT_APPLIED" in decision.reasons
    assert decision.promoted is True


def test_a_degraded_retrieval_promotes_the_low_tier() -> None:
    decision = _tier(_search(degraded=["ONE_RETRIEVER"]))

    assert decision.tier == "standard"
    assert "RETRIEVAL_DEGRADED" in decision.reasons


def test_a_low_score_or_margin_promotes_the_low_tier() -> None:
    low_score = _tier(_search(top1=0.2))
    low_margin = _tier(_search(margin=0.01))

    assert low_score.tier == "standard"
    assert "LOW_TOP_SCORE" in low_score.reasons
    assert low_margin.tier == "standard"
    assert "LOW_MARGIN" in low_margin.reasons


def test_a_non_general_passage_promotes_the_low_tier() -> None:
    decision = _tier(_search(), _passage(doc_class="client"))

    assert decision.tier == "standard"
    assert "NON_GENERAL_CLASS" in decision.reasons


def test_a_placeholder_in_a_passage_promotes_the_low_tier() -> None:
    decision = _tier(_search(), _passage(text="<Person_17> must sign."))

    assert decision.tier == "standard"
    assert "PLACEHOLDER_IN_PASSAGE" in decision.reasons


def test_missing_search_metadata_fails_closed() -> None:
    decision = evidence_tier(
        _low(),
        [_passage()],
        None,
        min_top_score=0.30,
        min_margin=0.05,
    )

    assert decision.tier == "standard"
    assert "NO_SEARCH_INFO" in decision.reasons
