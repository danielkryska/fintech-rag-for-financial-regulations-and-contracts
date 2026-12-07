# 0009. Embedding model and dimension policy

- **Status:** Accepted
- **Date:** 2026-11-29
- **Deciders:** Team Lead, Architect, Development Team
- **Contributor:** Daniel Kryska
- **Scope:** Cross-cutting
- **Related:** ADR-0005, ADR-0010, FR-02, FR-04, NFR-03, NFR-04, NFR-07

> Revised 2026-12 (v1 plan, item A2): the invented embedding model is replaced by the recorded targets — `amazon.titan-embed-text-v2:0` at 1024 dimensions on AWS and `bge-m3` at 1024 dimensions in the local prototype profile; vectors from different models are never mixed, and each environment builds its own index.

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

## Target model per profile

Both targets produce 1024-dimensional vectors; the dimension policy is identical and the vectors are not interchangeable.

| Profile | Model | Dimensions | Same in both |
| --- | --- | --- | --- |
| AWS production | `amazon.titan-embed-text-v2:0` | 1024 | Redacted input only, content-hash cache, versioned re-embedding runbook |
| Local prototype (ADR-0023) | `bge-m3` served by Ollama | 1024 | The same interface, cache, and index mapping |

Vectors from different models are **never mixed**. Each environment builds its own index, and switching a profile's model is a full re-embedding run under HR-5. Model quality is re-benchmarked per profile against SR-1; the local profile's measurements validate the method and are not production quality results (ADR-0023).

## Options considered

&#9989; = satisfies, &#10060; = fails.

| Title | HR-1 English-only | HR-2 redacted input | HR-3 private path | HR-4 hash cache | HR-5 re-embed run |
| --- | --- | --- | --- | --- | --- |
| A — Titan v2 (1024d) on AWS, bge-m3 (1024d) locally | &#9989; English-capable models | &#9989; upstream redaction | &#9989; both profiles | &#9989; keyed by hash | &#9989; versioned runbook |
| B — 768-dimension hosted-only model | &#9989; | &#9989; upstream redaction | &#10060; no self-host | &#9989; keyed by hash | &#9989; versioned runbook |
| C — 2048-dimension self-hosted-only model | &#9989; | &#9989; upstream redaction | &#9989; by definition | &#9989; keyed by hash | &#9989; versioned runbook |

### Option A — Titan v2 on AWS, bge-m3 locally, 1024 dimensions

Titan v2 is the managed Bedrock embedding target and matches the 1024-dimension policy; bge-m3 is the local stand-in of ADR-0023, also at 1024 dimensions, so the index mapping is identical across profiles. Pros: one dimension policy, both deployment modes (HR-3), the same cache and re-embedding rules. Cons: the two models produce different vectors, so vectors are never shared between profiles and each environment builds its own index. Failure mode: provider outage → the recorded self-hosted path serves, and cached embeddings mean no re-embedding storm.

### Option B — 768-dimension hosted-only model

Slightly lower cost per chunk and a smaller index, but no private path — HR-3 fails for tenants that forbid data egress.

### Option C — 2048-dimension self-hosted-only model

Strongest residency, but it doubles the index size and has no managed hosted path, so it fails the default hosted target.

## Decision

We will adopt **Option A — `amazon.titan-embed-text-v2:0` at 1024 dimensions on AWS, and `bge-m3` at 1024 dimensions in the local prototype profile (ADR-0023)**. Embeddings are cached by content hash in the chunk store; a model change runs the documented full re-embedding. Vectors from different models are never mixed; each environment builds its own index. Reversal: if recall@10 drops below 0.85 in CI on a new corpus sample, re-benchmark the alternatives as the fallback.

### Exemplar flow (synthetic data)

A chunk (ID `c-4412`, content hash `h9f2…`) enters step 2. The indexing coordinator checks the cache: hash absent → the embedding worker sends the redacted text to the profile's embedding model, receives a 1024d vector, writes it with the hash key. A later re-run of the same document hits the hash and pays nothing (HR-4).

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
        EMB["amazon.titan-embed-text-v2:0<br/>AWS production"]
        EMBL["bge-m3<br/>local prototype profile"]
    end
    COORD -->|"[http] chunk{id}"| CACHE
    CACHE -->|"miss"| WORKER
    CACHE -->|"hit: no cost"| COORD
    WORKER -->|"[https] redacted text"| EMB
    WORKER -.->|"[http] local profile"| EMBL
    WORKER -->|"[http] vector + hash key"| CACHE
```

## Well-architected assessment

| Pillar | Impact | Evidence and mitigation |
| --- | --- | --- |
| Operational excellence | positive | Versioned re-embedding runbook; cache makes re-runs free; one dimension policy across profiles |
| Security | positive | Only redacted text is embedded (HR-2); private path for NFR-04 tenants |
| Reliability | positive | A self-hosted path exists per profile, and the cache shields against provider outages |
| Performance efficiency | positive | 1024 dimensions keep vector math within the retrieval latency budget; per-chunk latency is measured per profile |
| Cost optimization | positive | Hash cache eliminates repeat embedding cost; the hosted target is metered per token |
| Sustainability | neutral | Hosted inference offloads utilization; self-hosted tenants bear idle cost |

## Simplification check

- Removed: multilingual support, per-document models, 2048d index.
- Simplest viable option: Option B is simpler but fails HR-3; Option A adds only the second profile target, which reuses the same dimension policy.
- Why the chosen option is no more complex than necessary: one dimension policy and one cache key survive both profiles; only the model endpoint differs.

## Consequences

- **Positive:** one dimension policy; a managed AWS target and a self-hosted local target; cached by hash; single-language discipline matches the corpus.
- **Negative:** 1024d index storage; a re-embedding run is a corpus-wide operation to plan; vectors are never shared between profiles.
- **Follow-ups:** vector index sizing per platform (owner: retrieval ADR-0010); re-embedding drill (owner: operations); per-profile re-benchmark against SR-1 (owner: evaluation harness).
- **Local realisation:** see ADR-0023 (local prototype profile). This decision is unchanged.
- **Illustrative flow:** the exemplar flow and diagram above are superseded by ADR-0024 (embedding cache ownership); the model and dimension decision is unchanged.

## Neglected

- Multilingual embeddings and cross-lingual search — English-only by decision.
- Matryoshka (truncatable) embeddings — deferred until index size becomes the constraint.
