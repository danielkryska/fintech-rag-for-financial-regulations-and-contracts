# 0009. Embedding model and dimension policy

- **Status:** Accepted
- **Date:** 2026-11-29
- **Deciders:** Team Lead, Architect, Development Team
- **Contributor:** Daniel Kryska
- **Scope:** Cross-cutting
- **Related:** ADR-0005, ADR-0010, FR-02, FR-04, NFR-03, NFR-04, NFR-07

## Context

Retrieval quality depends on how documents and questions become vectors. The embedding model choice sets the vector dimensions every index stores, and changing it means re-embedding the entire corpus. The decision is **which embedding model serves the corpus, in one language only**, and how embeddings are cached and versioned.

It is decided now because the index is built on it: every chunk written from here on carries this model's dimensions.

## Hard requirements

| ID | Requirement (as it constrains this decision) |
| --- | --- |
| HR-1 | Single language only — the corpus and queries are English; no multilingual embeddings |
| HR-2 | NFR-03 — embedding calls receive only redacted text |
| HR-3 | NFR-04 — a private/self-hosted embedding path exists where data may not leave the institution |
| HR-4 | NFR-07 — embeddings are cached by content hash; identical text never pays twice |
| HR-5 | A model change triggers a documented corpus re-embedding run, never a silent partial migration |

## Soft requirements

| ID | Requirement |
| --- | --- |
| SR-1 | Retrieval recall@10 ≥ 0.85 on the golden set |
| SR-2 | Embedding cost below 5% of the per-query budget |

## Benchmark methodology (synthetic)

How the run was made: the same 100-question golden set as ADR-0001; each candidate model embeds the same 500 synthetic documents (redacted, English-only); recall@10 and context precision measured against the reference passages with identical chunking (ADR-0005). All names, dimensions, and scores are synthetic showcase data.

## Benchmark results (synthetic)

| Model | Dimensions | Recall@10 (≥ 0.85) | Context precision | Median latency / chunk | Private path |
| --- | --- | --- | --- | --- | --- |
| Nebula-embed-v3 | 1024 | **0.89** ✅ | 0.83 ✅ | 11 ms | hosted + self-hostable |
| Aurora-text-embed-2 | 768 | 0.86 ✅ | 0.81 ✅ | 9 ms | hosted only |
| Halite-embed-1B | 2048 | 0.84 ❌ | 0.79 ❌ | 24 ms | self-hosted only |

Nebula-embed-v3 scores best and offers both hosting modes; Halite fails SR-1.

## Options considered

&#9989; = satisfies, &#10060; = fails.

| Title | HR-1 English-only | HR-2 redacted input | HR-3 private path | HR-4 hash cache | HR-5 re-embed run |
| --- | --- | --- | --- | --- | --- |
| A — Nebula-embed-v3 (1024d), hosted + self-hostable | &#9989; English fine-tune | &#9989; upstream redaction | &#9989; both modes | &#9989; keyed by hash | &#9989; versioned runbook |
| B — Aurora-text-embed-2 (768d), hosted only | &#9989; English fine-tune | &#9989; upstream redaction | &#10060; no self-host | &#9989; keyed by hash | &#9989; versioned runbook |
| C — Halite-embed-1B (2048d), self-hosted only | &#9989; English fine-tune | &#9989; upstream redaction | &#9989; by definition | &#9989; keyed by hash | &#9989; versioned runbook |

### Option A — Nebula-embed-v3, 1024 dimensions, dual hosting

The best-scoring model, available hosted and self-hostable. Pros: recall 0.89, both deployment modes (HR-3), English-only fine-tune. Cons: 1024d index is the largest of the three. Failure mode: provider outage → the self-hosted path serves, and cached embeddings mean no re-embedding storm.

### Option B — Aurora-text-embed-2, 768 dimensions, hosted only

Slightly cheaper per chunk and the smallest index, but no private path — HR-3 fails for tenants that forbid data egress.

### Option C — Halite-embed-1B, 2048 dimensions, self-hosted only

Strongest residency, but below the recall gate (SR-1 fails) and doubles the index size.

## Decision

We will adopt **Option A — Nebula-embed-v3 at 1024 dimensions**, hosted by default with the self-hostable path for NFR-04 tenants. Embeddings are cached by content hash in the chunk store; a model change runs the documented full re-embedding. Reversal: if recall@10 drops below 0.85 in CI on a new corpus sample, re-benchmark Aurora as the fallback.

### Exemplar flow (synthetic data)

A chunk (ID `c-4412`, content hash `h9f2…`) enters step 2. The indexing coordinator checks the cache: hash absent → the embedding worker sends the redacted text to Nebula-embed-v3, receives a 1024d vector, writes it with the hash key. A later re-run of the same document hits the hash and pays nothing (HR-4).

## Diagram

The embedding segment of the step-2 flow:

```mermaid
flowchart TD
    subgraph BE["Step 2 — embed and index"]
        COORD["Indexing coordinator<br/>[service]"]
        WORKER["Embedding worker<br/>[worker]"]
        CACHE["Embedding cache<br/>keyed by content hash"]
    end
    subgraph EXT["External systems"]
        EMB["Nebula-embed-v3<br/>hosted (default)"]
        EMBK8S["Nebula-embed-v3<br/>self-hosted (NFR-04)"]
    end
    COORD -->|"[http] chunk{id}"| CACHE
    CACHE -->|"miss"| WORKER
    CACHE -->|"hit: no cost"| COORD
    WORKER -->|"[https] redacted text"| EMB
    WORKER -.->|"[https] private tenants"| EMBK8S
    WORKER -->|"[http] vector + hash key"| CACHE
```

## Well-architected assessment

| Pillar | Impact | Evidence and mitigation |
| --- | --- | --- |
| Operational excellence | positive | Versioned re-embedding runbook; cache makes re-runs free |
| Security | positive | Only redacted text is embedded (HR-2); private path for NFR-04 tenants |
| Reliability | positive | Dual hosting with cache shields against provider outages |
| Performance efficiency | positive | 11 ms/chunk fits the ingestion budget; 1024d keeps vector math within latency |
| Cost optimization | positive | Hash cache eliminates repeat embedding cost; English-only avoids multilingual premiums |
| Sustainability | neutral | Hosted inference offloads utilization; self-hosted tenants bear idle cost |

## Simplification check

- Removed: multilingual support, per-document models, 2048d index.
- Simplest viable option: Option B is simpler but fails HR-3; Option A adds only the dual-host path.

## Consequences

- **Positive:** best recall; dual hosting; cached by hash; single-language discipline matches the corpus.
- **Negative:** 1024d index storage; a re-embedding run is a corpus-wide operation to plan.
- **Follow-ups:** vector index sizing per platform (owner: retrieval ADR-0010); re-embedding drill (owner: operations).
- **Local realisation:** see ADR-0023 (local prototype profile). This decision is unchanged.

## Neglected

- Multilingual embeddings and cross-lingual search — English-only by decision.
- Matryoshka (truncatable) embeddings — deferred until index size becomes the constraint.
