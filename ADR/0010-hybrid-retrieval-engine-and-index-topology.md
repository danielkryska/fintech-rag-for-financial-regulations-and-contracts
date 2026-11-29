# 0010. Hybrid retrieval engine and index topology

- **Status:** Accepted
- **Date:** 2026-11-29
- **Deciders:** Team Lead, Architect, Development Team
- **Contributor:** Daniel Kryska
- **Scope:** Cross-cutting
- **Related:** ADR-0009, ADR-0011, ADR-0014, FR-03, FR-04, NFR-04, NFR-07

## Context

Questions mix exact regulatory terminology ("Art. 42 FinIA") with paraphrases ("what must clients sign for a mandate?"). Keyword search alone misses the paraphrase; vector search alone fumbles exact terms. The decision is **the retrieval engine and index topology**: which stores exist, how keyword and semantic results fuse, and where permission filtering happens.

It is decided now because the index topology is the physical shape of the whole retrieval system — every later quality improvement builds on it.

## Hard requirements

| ID | Requirement (as it constrains this decision) |
| --- | --- |
| HR-1 | FR-03 — keyword and semantic retrieval are combined before reranking |
| HR-2 | FR-04 — permission filters apply at query time; a Geneva adviser can never retrieve Zürich documents |
| HR-3 | Three stores: vector DB, keyword index, chunk store as the text source of truth |
| HR-4 | NFR-04 — the engine runs on private infrastructure for tenants that require it |
| HR-5 | NFR-07 — index rebuilds reuse cached embeddings; no double embedding cost |

## Soft requirements

| ID | Requirement |
| --- | --- |
| SR-1 | Context precision ≥ 0.80 on the golden set |
| SR-2 | Retrieval completes inside the latency budget before reranking |

## Benchmark methodology (synthetic)

Same 100-question golden set and 500 synthetic documents as ADR-0001/0009; each engine variant runs over the identical chunks and embeddings; context precision and recall@10 measured at the retrieval stage only (before reranking). All numbers synthetic.

## Benchmark results (synthetic)

| Engine | Recall@10 | Context precision (≥ 0.80) | P95 retrieval latency |
| --- | --- | --- | --- |
| Hybrid: BM25 + vector, RRF fusion | **0.91** ✅ | 0.84 ✅ | 180 ms |
| Vector only | 0.82 ❌ | 0.77 ❌ | 210 ms |
| Keyword only + vector re-query | 0.79 ❌ | 0.72 ❌ | 260 ms |

## Options considered

&#9989; = satisfies, &#10060; = fails.

| Title | HR-1 hybrid | HR-2 query-time ACL | HR-3 three stores | HR-4 private infra | HR-5 cached rebuilds |
| --- | --- | --- | --- | --- | --- |
| A — three stores, RRF fusion | &#9989; BM25 + vector | &#9989; filters before rerank | &#9989; exactly | &#9989; OSS on K8s | &#9989; hash-keyed |
| B — vector DB only | &#10060; exact terms suffer | &#9989; metadata filters | &#10060; two stores | &#9989; OSS option | &#9989; hash-keyed |
| C — keyword first, vector re-query | &#9989; two-stage | &#9989; filters both stages | &#9989; three stores | &#9989; OSS option | &#9989; hash-keyed |

### Option A — three stores with reciprocal-rank fusion

BM25 keyword search and vector search run in parallel over the same query, fused by reciprocal-rank before the reranker; ACL filters apply in both paths at query time. Pros: best precision (0.84); exact terms and paraphrases both covered; the chunk store remains the text source of truth. Cons: two indexes to keep consistent. Failure mode: vector store down → keyword-only results still answer (degraded, not dead).

### Option B — vector DB only

One store, metadata filters for keywords. Pros: one system. Cons: exact regulatory terms and IDs rank poorly (recall 0.82, HR-1 fails); no graceful keyword fallback.

### Option C — keyword first, vector re-query

Sequential: keyword results, then vector re-ranking. Pros: no fusion logic. Cons: slowest (260 ms) and lowest precision — the vector stage only ever sees keyword survivors (HR-1 partial, SR-1 fails).

## Decision

We will adopt **Option A — hybrid retrieval over three stores**: parallel BM25 + vector search with reciprocal-rank fusion, query-time ACL filtering in both paths, chunk store as the text source of truth, and hash-keyed rebuilds that reuse cached embeddings. Reversal: if fusion latency ever breaches the budget on the golden set, switch the fusion weight first; only if that fails, revisit the topology.

### Exemplar flow (synthetic data)

A Geneva adviser asks: "What must a client sign for a discretionary mandate?" Both paths fire: BM25 matches "discretionary mandate" in four policy clauses; vector search finds two paraphrase passages. RRF merges seven unique chunks; the ACL filter removes one Zürich-only document; the reranker ranks the remaining six; the context builder receives the top three with citations.

## Diagram

The retrieval segment of the step-3 flow:

```mermaid
flowchart TD
    subgraph BE["Backend"]
        QPREP["Query preparation<br/>[service]<br/>entitlements resolved"]
        HYB["Hybrid retrieval<br/>[service]<br/>RRF fusion"]
        RERANK["Reranker<br/>[service]"]
    end
    subgraph REPOS["Repositories"]
        VEC["Vector DB"]
        KW["Keyword index"]
        CHUNK["Chunk store"]
    end
    QPREP -->|"[http] query + ACL filters"| HYB
    HYB -->|"[sql] BM25 search"| KW
    HYB -->|"[vector] similarity search"| VEC
    HYB -->|"[http] fetch text"| CHUNK
    HYB -->|"[http] fused candidates"| RERANK
```

## Well-architected assessment

| Pillar | Impact | Evidence and mitigation |
| --- | --- | --- |
| Operational excellence | positive | Two query paths are independently deployable and observable; rebuilds are hash-keyed |
| Security | positive | ACL filters apply at query time in both paths (HR-2) |
| Reliability | positive | One index down degrades to the other — answers remain possible |
| Performance efficiency | positive | Parallel search at 180 ms fits the pre-rerank budget |
| Cost optimization | positive | Cached embeddings make rebuilds free of model cost (HR-5) |
| Sustainability | neutral | Index footprints per platform recorded in Level 3 |

## Simplification check

- Removed: sequential re-query stage, custom fusion service (RRF is a formula, not a service).
- Simplest viable option: Option B is simpler but fails exact-term retrieval (HR-1).

## Consequences

- **Positive:** best measured precision; per-path degradation; single text source of truth.
- **Negative:** two indexes to keep consistent; RRF weights need tuning per corpus changes.
- **Follow-ups:** RRF weight tuning in the evaluation loop (owner: offline evaluation ADR-0018); index consistency monitoring (owner: observability ADR-0017).

## Neglected

- Learned fusion models (cross-encoder fusion) — the reranker (ADR-0014) already covers ranking; fusion stays a formula.
- Sparse-dense hybrid models — deferred until keyword+vector shows a real gap.
