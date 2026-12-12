from __future__ import annotations

import asyncio
import json

import pytest
from retrieve_fakes import (
    MSG_ID,
    FakeEmbedder,
    FakeRerank,
    FakeRewriter,
    FakeSearch,
    FakeVerify,
    harness,
    hit,
    make_claims,
    make_denied,
    make_entitlements,
    make_prepared,
    message,
    raw_message,
)

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.embedding_worker.repositories.model_adapter import EmbeddingBatch
from rag.retrieve_rerank.repositories.llm import RewriteUsage

C1 = "0000000000000001"
C2 = "0000000000000002"
C3 = "0000000000000003"
C4 = "0000000000000004"
P1 = "000000000000000a"
P2 = "000000000000000b"
P3 = "000000000000000c"


def _run(state, job=None, *, bearer: str | None = "obo-token") -> None:
    asyncio.run(state.service.handle_message(message(job, bearer=bearer)))


def _result(state):
    return state.queue.messages[0].body


def _state_with(bm25=None, dense=None, **kwargs):
    return harness(search=FakeSearch(bm25_hits=bm25, dense_hits=dense), **kwargs)


def test_results_are_fused_selected_and_published() -> None:
    state = _state_with(
        bm25=[hit(C1, P1), hit(C2, P2), hit(C3, P1)],
        dense=[hit(C1, P1), hit(C4, P3)],
    )

    _run(state)

    result = _result(state)
    assert result.outcome == "results"
    assert result.standaloneQuestion == make_prepared().standaloneQuestion
    assert [passage.chunkId for passage in result.passages] == [C1, C2, C4]
    assert [passage.rank for passage in result.passages] == [1, 2, 3]
    assert result.passages[0].foundBy == ["bm25", "dense"]
    assert result.passages[1].foundBy == ["bm25"]
    assert result.passages[2].foundBy == ["dense"]
    assert result.passages[0].score == pytest.approx(2 / 61)
    assert result.search.rerank == "none"
    assert result.search.rewritten is False
    assert result.search.degraded == []
    assert result.search.filters.tenant == "acme"
    assert result.search.filters.aclGroups == ["/acme/geneva"]
    assert result.search.filters.docClass is None
    assert result.search.filters.docIds is None
    assert result.search.top1 == pytest.approx(2 / 61)
    assert result.search.margin == pytest.approx(2 / 61 - 1 / 62)
    assert result.provisionalTier == make_prepared().provisionalTier
    assert result.reasonCode is None


def test_the_entity_boost_lifts_a_shared_entity() -> None:
    state = _state_with(
        bm25=[hit(C1, P1)],
        dense=[hit(C2, P2, entity_ids=("e-17",))],
    )

    _run(state)

    passages = _result(state).passages
    assert [passage.chunkId for passage in passages] == [C2, C1]
    assert passages[0].score == pytest.approx(1 / 61 + 0.01)


def test_the_entity_boost_does_not_count_unshared_entities() -> None:
    state = _state_with(
        bm25=[hit(C1, P1, entity_ids=("other",))],
        dense=[hit(C2, P2, entity_ids=("e-17",))],
    )

    _run(state)

    assert [passage.chunkId for passage in _result(state).passages] == [C2, C1]


def test_retrieve_top_n_cuts_the_selection() -> None:
    state = _state_with(
        bm25=[hit(C1, P1), hit(C2, P2), hit(C3, P3)],
        dense=[],
        top_n=2,
    )

    _run(state)

    assert len(_result(state).passages) == 2


def test_selected_files_filter_is_identical_for_both_queries() -> None:
    state = harness()
    job = make_prepared(fileIds=["doc-a", "doc-b"])

    _run(state, job)

    bm25_filters = state.search.bm25_calls[0]["filters"]
    dense_filters = state.search.dense_calls[0]["filters"]
    assert bm25_filters == dense_filters
    assert bm25_filters.docIds == ["doc-a", "doc-b"]


def test_dense_only_skips_bm25_and_keeps_the_raw_dense_order() -> None:
    state = harness(
        search=FakeSearch(
            bm25_hits=[hit(C1, P1)],
            dense_hits=[
                hit(C2, P2, score=0.4),
                hit(C1, P1, score=0.9),
            ],
        ),
        dense_only=True,
    )

    _run(state)

    result = _result(state)
    assert state.search.bm25_calls == []
    assert len(state.search.dense_calls) == 1
    assert [passage.chunkId for passage in result.passages] == [C1, C2]
    assert result.passages[0].score == 0.9
    assert result.passages[0].foundBy == ["dense"]
    assert result.search.top1 == 0.9
    assert result.search.degraded == []
    entry = state.audit.entries[0]
    assert entry.counts["bm25Hits"] == 0
    assert entry.counts["denseHits"] == 2


def test_dense_only_failure_is_raised_and_not_degraded() -> None:
    state = harness(
        search=FakeSearch(
            dense_error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "dense down"),
        ),
        dense_only=True,
    )

    with pytest.raises(TransientError):
        _run(state)

    assert state.queue.messages == []


def test_the_reranker_reorders_the_candidates_and_reports_applied() -> None:
    rerank = FakeRerank([0.2, 0.8])
    state = harness(
        search=FakeSearch(
            bm25_hits=[hit(C1, P1, text="first"), hit(C2, P2, text="second")],
        ),
        rerank=rerank,
    )

    _run(state)

    result = _result(state)
    assert [passage.chunkId for passage in result.passages] == [C2, C1]
    assert result.search.rerank == "applied"
    assert result.search.top1 == 0.8
    assert result.search.margin == pytest.approx(0.6)
    assert result.search.degraded == []
    assert rerank.calls[0][0] == make_prepared().standaloneQuestion
    assert rerank.calls[0][1] == ["first", "second"]
    assert state.audit.entries[0].counts["rerankApplied"] == 1
    assert state.audit.entries[0].counts["rerankFallback"] == 0


def test_a_reranker_timeout_keeps_the_fused_order() -> None:
    state = harness(
        search=FakeSearch(bm25_hits=[hit(C1, P1)]),
        rerank=FakeRerank(error=TimeoutError()),
    )

    _run(state)

    result = _result(state)
    assert [passage.chunkId for passage in result.passages] == [C1]
    assert result.search.rerank == "fallback"
    assert result.search.degraded == ["RERANK_FALLBACK"]
    assert state.audit.entries[0].counts["rerankFallback"] == 1
    assert state.audit.entries[0].counts["rerankApplied"] == 0


def test_a_reranker_outage_keeps_the_fused_order() -> None:
    state = harness(
        search=FakeSearch(bm25_hits=[hit(C1, P1)]),
        rerank=FakeRerank(
            error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "down"),
        ),
    )

    _run(state)

    result = _result(state)
    assert result.outcome == "results"
    assert result.search.rerank == "fallback"
    assert result.search.degraded == ["RERANK_FALLBACK"]


def test_a_rerank_fallback_does_not_gate_on_thresholds() -> None:
    state = harness(
        search=FakeSearch(bm25_hits=[hit(C1, P1, score=0.01)]),
        rerank=FakeRerank(error=TimeoutError()),
    )

    _run(state)

    assert _result(state).outcome == "results"


def test_below_thresholds_rewrites_once_and_searches_again() -> None:
    rerank = FakeRerank(scores_by_call=[[0.1, 0.05], [0.8, 0.9]])
    rewriter = FakeRewriter("better query")
    state = harness(
        search=FakeSearch(bm25_hits=[hit(C1, P1), hit(C2, P2)]),
        rerank=rerank,
        rewriter=rewriter,
    )

    _run(state)

    result = _result(state)
    assert result.outcome == "results"
    assert result.search.rewritten is True
    assert result.search.rerank == "applied"
    assert [passage.chunkId for passage in result.passages] == [C2, C1]
    assert rewriter.calls == ["When is the supplier not liable?"]
    assert [call["query"] for call in state.search.bm25_calls] == [
        "supplier liable",
        "better query",
    ]
    assert state.embedder.texts == [
        ["When is the supplier not liable?"],
        ["better query"],
    ]
    assert len(rerank.calls) == 2
    counts = state.audit.entries[0].counts
    assert counts["rewriteTokensIn"] == 7
    assert counts["rewriteTokensOut"] == 3
    assert counts["rewriteCostUsdMicros"] == 0
    assert counts["rewriteUsageReported"] == 1


def test_a_rewrite_without_provider_usage_records_the_cut() -> None:
    rerank = FakeRerank(scores_by_call=[[0.1, 0.05], [0.8, 0.9]])
    rewriter = FakeRewriter(
        "better query",
        usage=RewriteUsage(tokens_in=11, tokens_out=4, cost_usd=0.0025, reported=False),
    )
    state = harness(
        search=FakeSearch(bm25_hits=[hit(C1, P1), hit(C2, P2)]),
        rerank=rerank,
        rewriter=rewriter,
    )

    _run(state)

    counts = state.audit.entries[0].counts
    assert counts["rewriteTokensIn"] == 11
    assert counts["rewriteTokensOut"] == 4
    assert counts["rewriteCostUsdMicros"] == 2500
    assert counts["rewriteUsageReported"] == 0


def test_no_rewrite_records_no_rewrite_usage() -> None:
    state = _state_with(bm25=[hit(C1, P1)])

    _run(state)

    counts = state.audit.entries[0].counts
    assert "rewriteTokensIn" not in counts
    assert "rewriteUsageReported" not in counts


def test_below_thresholds_after_one_rewrite_return_insufficient_context() -> None:
    rerank = FakeRerank(scores_by_call=[[0.1, 0.05], [0.2, 0.1]])
    rewriter = FakeRewriter("better query")
    state = harness(
        search=FakeSearch(bm25_hits=[hit(C1, P1), hit(C2, P2)]),
        rerank=rerank,
        rewriter=rewriter,
    )

    _run(state)

    result = _result(state)
    assert result.outcome == "insufficientContext"
    assert result.reasonCode == "LOW_SCORE"
    assert result.passages is None
    assert len(rewriter.calls) == 1
    assert len(state.search.bm25_calls) == 2
    assert state.audit.entries[0].reason_code == "LOW_SCORE"


def test_below_thresholds_without_a_rewriter_return_insufficient_context() -> None:
    state = harness(
        search=FakeSearch(bm25_hits=[hit(C1, P1)]),
        rerank=FakeRerank([0.1]),
    )

    _run(state)

    assert _result(state).reasonCode == "LOW_SCORE"
    assert len(state.search.bm25_calls) == 1


def test_dense_only_skips_the_reranker() -> None:
    state = harness(
        search=FakeSearch(dense_hits=[hit(C1, P1)]),
        rerank=FakeRerank([0.9]),
        dense_only=True,
    )

    _run(state)

    assert state.rerank is not None
    assert state.rerank.calls == []
    assert _result(state).search.rerank == "none"


def test_the_reranker_scores_the_top_twenty_candidates() -> None:
    hits = [hit(f"00000000000000{index:02x}", f"00000000000001{index:02x}") for index in range(25)]
    state = harness(
        search=FakeSearch(bm25_hits=hits),
        rerank=FakeRerank([0.9 - index * 0.001 for index in range(20)]),
        top_n=2,
        min_top_score=0.0,
        min_margin=0.0,
    )

    _run(state)

    assert state.rerank is not None
    assert len(state.rerank.calls[0][1]) == 20
    assert state.audit.entries[0].counts["candidates"] == 20


def test_a_single_entitled_class_sets_the_class_filter() -> None:
    state = harness()
    job = make_prepared(entitlements=make_entitlements(classes=["general"]))

    _run(state, job)

    bm25_filters = state.search.bm25_calls[0]["filters"]
    dense_filters = state.search.dense_calls[0]["filters"]
    assert bm25_filters.docClass == "general"
    assert dense_filters.docClass == "general"


def test_a_multi_class_caller_never_sees_a_disallowed_class() -> None:
    state = _state_with(
        bm25=[hit(C1, P1, doc_class="general"), hit(C2, P2, doc_class="regulated")],
        dense=[hit(C3, P3, doc_class="client")],
    )
    job = make_prepared(entitlements=make_entitlements(classes=["general", "client"]))

    _run(state, job)

    result = _result(state)
    assert result.search.filters.docClass is None
    assert [passage.chunkId for passage in result.passages] == [C1, C3]
    assert result.outcome == "results"


def test_empty_groups_fail_closed_before_any_search() -> None:
    state = harness()
    job = make_prepared(entitlements=make_entitlements(groups=[]))

    with pytest.raises(PermanentError) as raised:
        _run(state, job)

    assert raised.value.code is ErrorCode.ENTITLEMENT_MISSING
    assert state.embedder.texts == []
    assert state.search.bm25_calls == []
    assert state.search.dense_calls == []
    assert state.queue.messages == []


def test_empty_classes_fail_closed_before_any_search() -> None:
    state = harness()
    job = make_prepared(entitlements=make_entitlements(classes=[]))

    with pytest.raises(PermanentError) as raised:
        _run(state, job)

    assert raised.value.code is ErrorCode.ENTITLEMENT_MISSING
    assert state.search.bm25_calls == []


def test_no_hits_produce_insufficient_context() -> None:
    state = _state_with(bm25=[], dense=[])

    _run(state)

    result = _result(state)
    assert result.outcome == "insufficientContext"
    assert result.reasonCode == "NO_PASSAGES"
    assert result.standaloneQuestion is None
    assert result.passages is None
    assert result.search is None
    assert result.provisionalTier is not None
    entry = state.audit.entries[0]
    assert entry.outcome == "skipped"
    assert entry.reason_code == "NO_PASSAGES"
    assert entry.counts["passages"] == 0


def test_one_retriever_failure_degrades_to_the_other() -> None:
    state = harness(
        search=FakeSearch(
            bm25_hits=[hit(C1, P1)],
            dense_error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "dense down"),
        )
    )

    _run(state)

    result = _result(state)
    assert result.outcome == "results"
    assert result.search.degraded == ["ONE_RETRIEVER"]
    assert [passage.chunkId for passage in result.passages] == [C1]
    assert state.audit.entries[0].counts["denseHits"] == 0


def test_a_permanent_retriever_failure_is_not_degraded() -> None:
    state = harness(
        search=FakeSearch(
            bm25_error=PermanentError(ErrorCode.CONFIGURATION, "bad query"),
        )
    )

    with pytest.raises(PermanentError):
        _run(state)

    assert state.queue.messages == []


def test_a_permanent_failure_wins_when_both_retrievers_fail() -> None:
    state = harness(
        search=FakeSearch(
            bm25_error=PermanentError(ErrorCode.CONFIGURATION, "bad query"),
            dense_error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "down"),
        )
    )

    with pytest.raises(PermanentError):
        _run(state)

    assert state.queue.messages == []


def test_an_invalid_index_id_is_a_permanent_error() -> None:
    state = _state_with(bm25=[hit("not-a-hex-id", P1)])

    with pytest.raises(PermanentError) as raised:
        _run(state)

    assert raised.value.code is ErrorCode.VALIDATION_FAILED
    assert state.queue.messages == []


def test_both_retriever_failures_are_transient() -> None:
    state = harness(
        search=FakeSearch(
            bm25_error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "bm25 down"),
            dense_error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "dense down"),
        )
    )

    with pytest.raises(TransientError):
        _run(state)

    assert state.queue.messages == []


def test_an_embedding_failure_stops_before_search() -> None:
    state = harness(
        embedder=FakeEmbedder(error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "down"))
    )

    with pytest.raises(TransientError):
        _run(state)

    assert state.search.bm25_calls == []
    assert state.search.dense_calls == []


def test_an_empty_embedding_batch_is_transient() -> None:
    class EmptyEmbedder(FakeEmbedder):
        async def embed(self, texts: list[str]) -> EmbeddingBatch:
            self.texts.append(list(texts))
            return EmbeddingBatch(vectors=())

    state = harness(embedder=EmptyEmbedder())

    with pytest.raises(TransientError):
        _run(state)

    assert state.search.bm25_calls == []


def test_a_denied_preparation_result_is_passed_through_without_search() -> None:
    state = harness()
    job = make_denied()

    _run(state, job)

    result = _result(state)
    assert result.outcome == "denied"
    assert result.reasonCode == "INJECTION_BLOCKED"
    assert result.hint == "Remove the instruction and ask again."
    assert result.standaloneQuestion is None
    assert result.provisionalTier is None
    assert result.passages is None
    assert result.search is None
    assert state.embedder.texts == []
    assert state.search.bm25_calls == []
    entry = state.audit.entries[0]
    assert entry.outcome == "denied"
    assert entry.reason_code == "INJECTION_BLOCKED"


def test_a_denied_result_without_a_reason_is_permanent() -> None:
    state = harness()
    job = make_denied(reasonCode=None)

    with pytest.raises(PermanentError) as raised:
        _run(state, job)

    assert raised.value.code is ErrorCode.VALIDATION_FAILED


def test_missing_obo_token_is_invalid_token() -> None:
    state = harness()

    with pytest.raises(PermanentError) as raised:
        _run(state, bearer=None)

    assert raised.value.code is ErrorCode.INVALID_TOKEN
    assert state.queue.messages == []


def test_token_for_another_user_is_forbidden() -> None:
    state = harness(verify=FakeVerify(make_claims(sub="someone-else")))

    with pytest.raises(PermanentError) as raised:
        _run(state)

    assert raised.value.code is ErrorCode.FORBIDDEN


def test_token_for_another_tenant_is_forbidden() -> None:
    state = harness(verify=FakeVerify(make_claims(tenant="other-tenant")))

    with pytest.raises(PermanentError) as raised:
        _run(state)

    assert raised.value.code is ErrorCode.FORBIDDEN


def test_the_queue_hop_uses_the_exchanged_token_and_message_id() -> None:
    state = _state_with(bm25=[hit(C1, P1)])

    _run(state)

    queue_message = state.queue.messages[0]
    assert queue_message.queue == "rag-context-builder.fifo"
    assert queue_message.group_id == MSG_ID
    assert queue_message.dedup_id == MSG_ID
    assert queue_message.attributes["Authorization"] == "Bearer context-token"
    assert state.exchange.calls == ["obo-token"]
    assert state.verify.calls == ["obo-token"]


def test_the_audit_entry_is_counts_only() -> None:
    state = _state_with(bm25=[hit(C1, P1)])

    _run(state)

    entry = state.audit.entries[0]
    assert entry.stage == "retrieval"
    assert entry.msg_id == MSG_ID
    assert entry.counts == {
        "bm25Hits": 1,
        "denseHits": 0,
        "candidates": 1,
        "passages": 1,
        "rerankApplied": 0,
        "rerankFallback": 0,
    }
    rendered = entry.model_dump_json()
    assert "supplier" not in rendered
    assert "OPAQUE" not in rendered


def test_a_prepared_result_without_a_search_text_is_permanent() -> None:
    state = harness()
    job = make_prepared(bm25Query=None)

    with pytest.raises(PermanentError) as raised:
        _run(state, job)

    assert raised.value.code is ErrorCode.VALIDATION_FAILED
    assert state.search.bm25_calls == []


def test_a_prepared_result_without_a_standalone_question_is_permanent() -> None:
    state = harness()
    job = make_prepared(standaloneQuestion=None)

    with pytest.raises(PermanentError) as raised:
        _run(state, job)

    assert raised.value.code is ErrorCode.VALIDATION_FAILED
    assert state.search.bm25_calls == []


def test_an_invalid_message_is_rejected_at_parse() -> None:
    payload = make_prepared().model_dump(by_alias=True)
    payload.pop("tenant")
    state = harness()

    with pytest.raises(PermanentError) as raised:
        asyncio.run(state.service.handle_message(raw_message(payload)))

    assert raised.value.code is ErrorCode.VALIDATION_FAILED
    assert state.queue.messages == []


def test_the_published_body_is_valid_json() -> None:
    state = _state_with(bm25=[hit(C1, P1)])

    _run(state)

    payload = json.loads(state.queue.messages[0].body_json())
    assert payload["outcome"] == "results"
    assert payload["search"]["rerank"] == "none"
    assert payload["passages"][0]["chunkId"] == C1
