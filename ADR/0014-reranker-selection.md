# 0014. Reranker selection

- **Status:** Accepted
- **Date:** 2026-11-29
- **Deciders:** Team Lead, Architect, Development Team
- **Contributor:** Daniel Kryska
- **Scope:** Cross-cutting
- **Related:** ADR-0001, ADR-0010, FR-03, NFR-01, NFR-02

> Revised 2026-12 (v1 plan, item A3): the invented reranker is replaced by the recorded targets — Bedrock Rerank `amazon.rerank-v1:0` on AWS and `BAAI/bge-reranker-v2-m3` on Text Embeddings Inference in the local prototype profile; the 300 ms timeout stays the AWS value and becomes the setting `RERANK_TIMEOUT_MS` (local default 2000).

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

## Target reranker per profile

| Profile | Reranker | Timeout | On timeout or outage |
| --- | --- | --- | --- |
| AWS production | Bedrock Rerank `amazon.rerank-v1:0` | 300 ms (`RERANK_TIMEOUT_MS`) | Fall back to retrieval order |
| Local prototype (ADR-0023) | Text Embeddings Inference serving `BAAI/bge-reranker-v2-m3` | `RERANK_TIMEOUT_MS` default 2000 | Fall back to retrieval order |

The 300 ms value is the AWS target and stays the production budget; the local default is higher because the local reranker runs on CPU. The timeout is a setting, not a hard-coded value. The SR-1 gain is measured per profile; the local profile validates the method and is not a production quality result (ADR-0023).

## Options considered

&#9989; = satisfies, &#10060; = fails.

| Title | HR-1 rerank exists | HR-2 budget fit | HR-3 degrade path | HR-4 redacted only | HR-5 reproducible |
| --- | --- | --- | --- | --- | --- |
| A — cross-encoder with timeout fallback | &#9989; top-N | &#9989; inside 300 ms on AWS | &#9989; timeout → retrieval order | &#9989; redacted passages | &#9989; deterministic scores |
| B — bi-encoder re-scorer | &#9989; top-N | &#9989; lower cost | &#9989; lower-cost fallback | &#9989; redacted passages | &#9989; deterministic |
| C — no reranker | &#10060; none | &#9989; zero | &#9989; nothing to fail | &#9989; n/a | &#9989; retrieval order |

### Option A — cross-encoder with timeout fallback

A cross-encoder scores question–passage pairs jointly — the strongest signal of the three. A strict timeout and an outage policy degrade to retrieval order, so HR-3 holds even though the model is the slowest option. The production realisation is Bedrock Rerank `amazon.rerank-v1:0`; the local profile realises it with TEI and `BAAI/bge-reranker-v2-m3` behind the same interface. Pros: best quality signal; the degradation path keeps availability. Cons: highest cost and latency of the three — inside the budget with room on AWS (HR-2).

### Option B — bi-encoder re-scorer

Faster and lower cost, but a weaker quality gain than A. Viable as the fallback ranker if A is down.

### Option C — no reranker

Zero cost, but no quality margin at the EVAL-01 boundary (HR-1 fails, SR-1 fails).

## Decision

We will adopt **Option A — a cross-encoder with timeout fallback**: Bedrock Rerank `amazon.rerank-v1:0` over the top-20 hybrid candidates on AWS with a 300 ms timeout (`RERANK_TIMEOUT_MS`), and `BAAI/bge-reranker-v2-m3` on Text Embeddings Inference in the local prototype profile with the same interface and a local timeout default of 2000 ms. On timeout or outage the path falls back to retrieval order, and a bi-encoder re-scorer is the next fallback if A is unavailable for a full window. Reversal: if the golden-set gain ever drops below +0.03, re-benchmark B before changing anything else.

### Exemplar flow (synthetic data)

Six fused candidates arrive from hybrid retrieval. The reranker scores each against the question: the two paraphrase passages rank above the exact-term matches this time. The context builder receives the top three with citations. Mid-afternoon the reranker times out once: the path serves retrieval order with the reranker miss logged — the answer still arrives, quality slightly lower, nothing failed.

## Diagram

The rerank stage on the query path:

```mermaid
flowchart TD
    subgraph BE["Backend"]
        HYB["Hybrid retrieval<br/>[service]"]
        RERANK["Cross-encoder reranker<br/>[reranker]<br/>RERANK_TIMEOUT_MS"]
        CTX["Context builder<br/>[service]"]
    end
    HYB -->|"[http] top-20 candidates"| RERANK
    RERANK -->|"[http] top-3 + scores"| CTX
    RERANK -.->|"timeout / outage: retrieval order"| CTX
```

## Well-architected assessment

| Pillar | Impact | Evidence and mitigation |
| --- | --- | --- |
| Operational excellence | positive | Deterministic scores; timeout behavior runbooked; reranker version tracked per answer; one setting across profiles |
| Security | neutral | Redacted passages only (HR-4) |
| Reliability | positive | Degrades to retrieval order — the strongest availability guarantee on the path |
| Performance efficiency | positive | 300 ms on AWS inside the end-to-end budget (HR-2); the local timeout is tuned for CPU |
| Cost optimization | positive | One small rerank call per query, a high leverage against the answer cost |
| Sustainability | neutral | One small hosted call per query |

## Simplification check

- Removed: learned fusion models, per-tenant rerankers, retry logic (timeout → fallback, no retries).
- Simplest viable option: Option C is simplest but has no quality margin; A's fallback keeps it as simple as a reranker can be.
- Why the chosen option is no more complex than necessary: both profiles use the same repository interface and the same fallback, and only the endpoint and timeout value differ.

## Consequences

- **Positive:** the strongest quality lever on the retrieval path; availability via fallback; one interface across profiles.
- **Negative:** a second hosted dependency on the hot path; timeout tuning needs monitoring; the local timeout default differs from production.
- **Follow-ups:** timeout and top-N tuning in the evaluation loop (owner: offline evaluation ADR-0018); reranker latency tracking (owner: observability ADR-0017); per-profile SR-1 measurement (owner: evaluation harness).
- **Local realisation:** see ADR-0023 (local prototype profile). This decision is unchanged.

## Neglected

- LLM-as-reranker (generative reranking) — cross-encoder is lower cost and more deterministic for this corpus size.
- Per-tenant rerank models — one model until tenant needs diverge.
