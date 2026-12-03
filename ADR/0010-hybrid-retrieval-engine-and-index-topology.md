# 0010. Hybrid retrieval engine and index topology

- **Status:** Accepted
- **Date:** 2026-11-29
- **Deciders:** Team Lead, Architect, Development Team
- **Contributor:** Daniel Kryska
- **Scope:** Cross-cutting
- **Related:** ADR-0009, ADR-0011, ADR-0014, FR-03, FR-04, NFR-04, NFR-07

> Revised 2026-12 (v1 plan, item A4): the AWS realisation is one OpenSearch index that holds text (BM25) and vectors (k-NN); two queries with identical filters run in parallel and fusion stays in application code (RRF, k = 60); the DynamoDB chunk store remains the text source of truth.

## Context

Questions mix exact regulatory terminology ("Art. 42 FinIA") with paraphrases ("what must clients sign for a mandate?"). Keyword search alone misses the paraphrase; vector search alone fumbles exact terms. The decision is **the retrieval engine and index topology**: which stores exist, how keyword and semantic results fuse, and where permission filtering happens.

It is decided now because the index topology is the physical shape of the whole retrieval system — every later quality improvement builds on it.

## Hard requirements

| ID | Requirement (as it constrains this decision) |
| --- | --- |
| HR-1 | FR-03 — keyword and semantic retrieval are combined before reranking |
| HR-2 | FR-04 — permission filters apply at query time; a Geneva adviser can never retrieve Zürich documents |
| HR-3 | One searchable index holds both BM25 text and k-NN vectors, and the chunk store is the text source of truth |
| HR-4 | NFR-04 — the engine runs on private infrastructure for tenants that require it |
| HR-5 | NFR-07 — index rebuilds reuse cached embeddings; no double embedding cost |

## Soft requirements

| ID | Requirement |
| --- | --- |
| SR-1 | Context precision ≥ 0.80 on the golden set |
| SR-2 | Retrieval completes inside the latency budget before reranking |

## Benchmark methodology (synthetic)

Same 100-question golden set and 500 synthetic documents as ADR-0001; each engine variant runs over the identical chunks and embeddings; context precision and recall@10 measured at the retrieval stage only (before reranking). All numbers synthetic.

## Benchmark results (synthetic)

| Engine | Recall@10 | Context precision (≥ 0.80) | P95 retrieval latency |
| --- | --- | --- | --- |
| Hybrid: BM25 + vector, RRF fusion | **0.91** ✅ | 0.84 ✅ | 180 ms |
| Vector only | 0.82 ❌ | 0.77 ❌ | 210 ms |
| Keyword only + vector re-query | 0.79 ❌ | 0.72 ❌ | 260 ms |

## Options considered

&#9989; = satisfies, &#10060; = fails.

| Title | HR-1 hybrid | HR-2 query-time ACL | HR-3 index and chunk store | HR-4 private infra | HR-5 cached rebuilds |
| --- | --- | --- | --- | --- | --- |
| A — one index (BM25 + k-NN), RRF fusion | &#9989; BM25 + vector | &#9989; filters before rerank | &#9989; OpenSearch + chunk store | &#9989; OSS on K8s | &#9989; hash-keyed |
| B — vector index only | &#10060; exact terms suffer | &#9989; metadata filters | &#10060; no keyword path | &#9989; OSS option | &#9989; hash-keyed |
| C — keyword first, vector re-query | &#9989; two-stage | &#9989; filters both stages | &#9989; OpenSearch + chunk store | &#9989; OSS option | &#9989; hash-keyed |

### Option A — one searchable index with reciprocal-rank fusion

BM25 and k-NN run as two queries with identical ACL filters, in parallel, against the same OpenSearch index; the results are fused by reciprocal-rank in application code (k = 60) before the reranker. The DynamoDB chunk store remains the text source of truth. Pros: best precision; exact terms and paraphrases both covered; one index and one write path keep the two signals consistent. Cons: the index mapping must carry both text and vector fields and be re-created on a model change. Failure mode: the index is unavailable → the path fails closed to the insufficient-context response; no partial signal is served.

### Option B — vector index only

One index and metadata filters for keywords. Pros: one system. Cons: exact regulatory terms and IDs rank poorly (HR-1 fails); no keyword path.

### Option C — keyword first, vector re-query

Sequential: keyword results, then vector re-query. Pros: no fusion logic. Cons: slowest and lowest precision — the vector stage only ever sees keyword survivors (HR-1 partial, SR-1 fails).

## Decision

We will adopt **Option A — hybrid retrieval over one OpenSearch index plus the chunk store**: the index holds text (BM25) and vectors (k-NN); two queries with identical filters run in parallel; fusion stays in application code as reciprocal-rank fusion with k = 60; ACL filtering applies in both queries; the DynamoDB chunk store is the text source of truth; rebuilds are hash-keyed and reuse cached embeddings. Reversal: if fusion latency ever breaches the budget on the golden set, switch the fusion weight first; only if that fails, revisit the topology.

### Exemplar flow (synthetic data)

A Geneva adviser asks: "What must a client sign for a discretionary mandate?" Both queries fire against the same index: BM25 matches "discretionary mandate" in four policy clauses; k-NN finds two paraphrase passages. Application-side RRF merges seven unique chunks; the ACL filter removes one Zürich-only document; the reranker ranks the remaining six; the context builder receives the top three with citations.

## Diagram

The retrieval segment of the step-3 flow:

```mermaid
flowchart TD
    subgraph BE["Backend"]
        QPREP["Query preparation<br/>[service]<br/>entitlements resolved"]
        HYB["Hybrid retrieval<br/>[service]<br/>RRF fusion, k = 60"]
        RERANK["Reranker<br/>[service]"]
    end
    subgraph REPOS["Repositories"]
        OS["OpenSearch index<br/>text (BM25) + vectors (k-NN)"]
        CHUNK["DynamoDB chunk store<br/>text source of truth"]
    end
    QPREP -->|"[http] query + ACL filters"| HYB
    HYB -->|"[https] BM25 query"| OS
    HYB -->|"[https] k-NN query"| OS
    HYB -->|"[http] fetch text"| CHUNK
    HYB -->|"[http] fused candidates"| RERANK
```

## Well-architected assessment

| Pillar | Impact | Evidence and mitigation |
| --- | --- | --- |
| Operational excellence | positive | One index and one write path to keep consistent; rebuilds are hash-keyed |
| Security | positive | ACL filters apply at query time in both queries (HR-2) |
| Reliability | positive | The index is a single dependency that fails closed to the insufficient-context response rather than serving partial results |
| Performance efficiency | positive | Two parallel queries complete inside the pre-rerank budget |
| Cost optimization | positive | Cached embeddings make rebuilds free of model cost (HR-5); one index serves both signals |
| Sustainability | neutral | Index footprint per platform recorded in Level 3 |

## Simplification check

- Removed: a separate keyword index, the sequential re-query stage, and a custom fusion service (RRF is a formula, not a service).
- Simplest viable option: Option B is simpler but fails exact-term retrieval (HR-1).
- Why the chosen option is no more complex than necessary: one index and one chunk store replace three stores, and fusion is a function in the retrieval service.

## Consequences

- **Positive:** best measured precision; one index to operate; single text source of truth.
- **Negative:** the index mapping must carry both fields and is rebuilt on a model change; RRF weights need tuning per corpus changes.
- **Follow-ups:** RRF weight tuning in the evaluation loop (owner: offline evaluation ADR-0018); index consistency monitoring (owner: observability ADR-0017).

## Neglected

- Learned fusion models (cross-encoder fusion) — the reranker (ADR-0014) already covers ranking; fusion stays a formula.
- Sparse-dense hybrid models — deferred until keyword+vector shows a real gap.
