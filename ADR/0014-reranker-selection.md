# 0014. Reranker selection

- **Status:** Accepted
- **Date:** 2026-11-29
- **Deciders:** Team Lead, Architect, Development Team
- **Contributor:** Daniel Kryska
- **Scope:** Cross-cutting
- **Related:** ADR-0001, ADR-0010, FR-03, NFR-01, NFR-02

## Context

Hybrid retrieval returns more candidates than the context budget can hold, in an order that is good but not final. A reranker picks the passages that actually answer the question — this stage is where retrieval quality is won or lost. The decision is **which reranker serves the query path, and what happens when it is slow or down**.

It is decided now because the reranker sits between retrieval and generation on the hot path: its latency budget and failure behavior shape both.

## Hard requirements

| ID | Requirement (as it constrains this decision) |
| --- | --- |
| HR-1 | FR-03 — rerank the top-N hybrid candidates before context assembly |
| HR-2 | NFR-01 — reranking fits inside the P95 ≤ 3 s end-to-end budget |
| HR-3 | NFR-02 — a reranker timeout or outage degrades to retrieval order; answers remain possible |
| HR-4 | The reranker sees only redacted text and never PII |
| HR-5 | Rerank scoring is reproducible for the evaluation loop |

## Soft requirements

| ID | Requirement |
| --- | --- |
| SR-1 | Faithfulness gain over no-rerank ≥ +0.03 on the golden set |
| SR-2 | Rerank cost below 10% of the per-query budget |

## Benchmark methodology (synthetic)

Same golden set and retrieval output as ADR-0010; each reranker variant ranks the same top-20 candidate sets; faithfulness of the final answer measured with Atlas-70B (ADR-0001) holding everything else fixed. All numbers synthetic.

## Benchmark results (synthetic)

| Reranker | Faithfulness | Gain vs no-rerank | P95 latency | Cost / query |
| --- | --- | --- | --- | --- |
| Cross-encoder (Nova-rerank-v2) | **0.94** ✅ | +0.05 | 240 ms | $0.001 |
| Bi-encoder re-scorer | 0.91 ✅ | +0.02 | 90 ms | $0.0003 |
| No reranker (retrieval order) | 0.89 ❌ | — | 0 ms | $0 |

## Options considered

&#9989; = satisfies, &#10060; = fails.

| Title | HR-1 rerank exists | HR-2 budget fit | HR-3 degrade path | HR-4 redacted only | HR-5 reproducible |
| --- | --- | --- | --- | --- | --- |
| A — cross-encoder with timeout fallback | &#9989; top-N | &#9989; 240 ms | &#9989; timeout → retrieval order | &#9989; redacted passages | &#9989; deterministic scores |
| B — bi-encoder re-scorer | &#9989; top-N | &#9989; 90 ms | &#9989; cheap fallback | &#9989; redacted passages | &#9989; deterministic |
| C — no reranker | &#10060; none | &#9989; zero | &#9989; nothing to fail | &#9989; n/a | &#9989; retrieval order |

### Option A — cross-encoder (Nova-rerank-v2) with timeout fallback

A cross-encoder scores question–passage pairs jointly — the strongest signal, +0.05 faithfulness. A strict timeout (300 ms) and an outage policy degrade to retrieval order, so HR-3 holds even though the model is the slowest option. Pros: best measured quality; the degradation path keeps availability. Cons: highest cost and latency of the three — inside the budget with room (HR-2).

### Option B — bi-encoder re-scorer

Faster and cheaper, but +0.02 — less than half the quality gain of A. Viable as the fallback ranker if A is down.

### Option C — no reranker

Zero cost, but faithfulness 0.89 sits at the EVAL-01 boundary with no margin (HR-1 fails, SR-1 fails).

## Decision

We will adopt **Option A — Nova-rerank-v2 cross-encoder** over the top-20 hybrid candidates with a 300 ms timeout; on timeout or outage the path falls back to retrieval order, and a bi-encoder re-scorer is the next fallback if A is unavailable for a full window. Reversal: if the golden-set gain ever drops below +0.03, re-benchmark B before changing anything else.

### Exemplar flow (synthetic data)

Six fused candidates arrive from hybrid retrieval. Nova-rerank-v2 scores each against the question: the two paraphrase passages rank above the exact-term matches this time. The context builder receives the top three with citations. Mid-afternoon the reranker times out once (290 ms budget): the path serves retrieval order with the reranker miss logged — the answer still arrives, quality slightly lower, nothing failed.

## Diagram

The rerank stage on the query path:

```mermaid
flowchart TD
    subgraph BE["Backend"]
        HYB["Hybrid retrieval<br/>[service]"]
        RERANK["Nova-rerank-v2<br/>[reranker]<br/>300 ms timeout"]
        CTX["Context builder<br/>[service]"]
    end
    HYB -->|"[http] top-20 candidates"| RERANK
    RERANK -->|"[http] top-3 + scores"| CTX
    RERANK -.->|"timeout / outage: retrieval order"| CTX
```

## Well-architected assessment

| Pillar | Impact | Evidence and mitigation |
| --- | --- | --- |
| Operational excellence | positive | Deterministic scores; timeout behavior runbooked; reranker version tracked per answer |
| Security | neutral | Redacted passages only (HR-4) |
| Reliability | positive | Degrades to retrieval order — the strongest availability guarantee on the path |
| Performance efficiency | positive | 240 ms inside the end-to-end budget (HR-2) |
| Cost optimization | positive | $0.001 per query against a $0.014 answer — high leverage for the cost |
| Sustainability | neutral | One small hosted call per query |

## Simplification check

- Removed: learned fusion models, per-tenant rerankers, retry logic (timeout → fallback, no retries).
- Simplest viable option: Option C is simplest but has no quality margin; A's fallback keeps it as simple as a reranker can be.

## Consequences

- **Positive:** +0.05 faithfulness — the largest single quality lever measured so far; availability via fallback.
- **Negative:** a second hosted dependency on the hot path; timeout tuning needs monitoring.
- **Follow-ups:** timeout and top-N tuning in the evaluation loop (owner: offline evaluation ADR-0018); reranker latency tracking (owner: observability ADR-0017).
- **Local realisation:** see ADR-0023 (local prototype profile). This decision is unchanged.

## Neglected

- LLM-as-reranker (generative reranking) — cross-encoder is cheaper and more deterministic for this corpus size.
- Per-tenant rerank models — one model until tenant needs diverge.
