# 0024. Embedding cache ownership and placement

- **Status:** Accepted
- **Date:** 2026-12-06
- **Deciders:** Team Lead, Architect, Development Team
- **Contributor:** Daniel Kryska
- **Scope:** Cross-cutting
- **Related:** ADR-0002, ADR-0006, ADR-0007, ADR-0009, ADR-0010, ADR-0011, ADR-0020, ADR-0021, ADR-0023; REQUIREMENTS.md NFR-03, NFR-06, NFR-07

## Context

ADR-0009 decides that embeddings are cached by content hash so identical text never pays twice. The embed-and-index flow has two stages that could own the cache: an indexing coordinator that turns a processed document version into embedding work, and an embedding worker that calls the model. A third container, the index writer, reads the cached vector by content hash to write the search index. ADR-0009's exemplar flow and inline sketch show the coordinator reading the cache, while the confirmed Level 2 drawing and the v1 message contracts keep vectors out of inter-stage messages and place the lookup in the embedding worker.

Two stages cannot both own the cache. The lookup result decides whether a model call happens; a second reader either duplicates the lookup or forces vectors into messages, and a message carrying vectors would duplicate the chunk store's role as the text source of truth (ADR-0010).

The forces are: the cache exists to avoid repeat model spend (NFR-07); only redacted text is embedded and cached (NFR-03); one model serves each environment and vectors from different models are never mixed (ADR-0009); inter-stage messages carry ids only; and derived indexes stay rebuildable from the processed store. The v1 walking skeleton needs one clear owner.

## Options considered

### Option A — Embedding worker owns the cache lookup and write

The coordinator fans out chunk ids; the embedding worker reads the chunks and each chunk's content hash (or recomputes the embedding-text hash), looks up the cache, embeds misses, writes new vectors, then hands ids to the index writer. Pros: one stage owns model access and its cache; messages stay ids-only; the coordinator remains a pure fan-out; the confirmed Level 2 drawing and the v1 contracts already match. Cons: the coordinator cannot suppress work for cache hits, so a re-ingestion still sends jobs and pays a lookup; duplicate text scheduled in one fan-out is looked up twice. Cost and operations: no new component, and the worker already holds the cache client. Lock-in and residency: none; the cache stays in-boundary.

### Option B — Indexing coordinator checks the cache

The coordinator reads chunk hashes and the cache, and sends only misses to the worker; the worker embeds and writes. Pros: fewer worker invocations and early skipping. Cons: the coordinator needs chunk text or hashes and a cache client, which turns a fan-out stage into an embedding stage; the worker still needs the cache for its writes and for the index writer's vector lookup, so the cache has two readers; alternatively vectors must flow in messages, contradicting ids-only and the chunk store's role. Cost and operations: an extra dependency on the coordinator and a second lookup path. Lock-in and residency: none, but a coordination concern crosses into embedding.

### Option C — A separate embedding-cache service in front of the model

A small service owns lookup and the model call; both stages call it. Pros: one owner, reusable by other embedding paths. Cons: a new component with its own availability, identity, scaling, and cost; unnecessary at v1 scale; duplicates the embedding worker's role. Cost and operations: the highest operational surface of the three. Lock-in and residency: an in-boundary service.

## Decision

We will adopt **Option A**: the embedding worker is the single owner and writer of the content-hash embedding cache. It reads the cache, embeds only misses, and writes each new vector keyed by embedding model and content hash; the index writer is a read-only consumer of the cache; the indexing coordinator fans out chunk ids only and never reads vectors. ADR-0009's model and dimension decision, and its hash-cache requirement, stand; on acceptance, its exemplar flow and inline sketch are superseded by this placement, and ADR-0009 records the pointer. Rationale: the stage that calls the model owns the cache for that model, messages stay ids-only, and the coordinator stays a pure fan-out. What would reverse this: measured duplicate-scheduling cost large enough to justify cache-aware fan-out, or the introduction of a shared embedding service.

## Well-architected assessment

| Pillar | Impact | Evidence and mitigation |
| --- | --- | --- |
| Operational excellence | positive | One owner for lookup, model call, and write; the coordinator stays a pure fan-out; fewer failure modes to reason about. Cache hit rate, embedding calls, latency, and cost are emitted as metrics (ADR-0017); re-embedding and rollback follow the ADR-0009 runbook |
| Security | positive | Only redacted text is embedded and cached (NFR-03); the cache stays in-boundary and encrypted at rest (ADR-0007, ADR-0020); no vectors travel in messages. Grants are least-privilege: the embedding worker reads and writes the cache, the index writer reads it, and no other role has access. The key carries no tenant, so identical redacted text shares one vector across tenants; the cache holds vectors, never text, and tenant isolation continues to apply to text, metadata, and retrieval filters (NFR-06, ADR-0011) |
| Reliability | neutral | A cache outage fails the batch and is retried, as a model outage would; the cache is a derived index, rebuilt from the processed store rather than restored, and the stores inherit ADR-0021 backup and RTO/RPO |
| Performance efficiency | neutral | One key-value read per chunk on the asynchronous ingestion path (NFR-01 is not on this path); the bottleneck stays the model call, and a hit avoids it entirely |
| Cost optimization | positive | The dominant cost is per-token model inference; the hit path never calls the model, so re-ingesting unchanged text costs no model spend (NFR-07). The hit rate is measured per environment |
| Sustainability | neutral | Hits avoid hosted inference, and no extra always-on component is added |

## Simplification check

- Components removed, merged, or deferred: no separate cache service; no cache access in the coordinator; no vectors in messages.
- Simplest viable option considered: Option B reduces worker calls but moves embedding logic into the coordinator and duplicates the lookup path; Option C adds the most components.
- Why the chosen option is no more complex than necessary: one stage, one cache client, ids-only messages, and the model and cache share a lifecycle.

## Consequences

- **Positive:** one clear owner; ids-only messages; the cache is reused by every embedding path; re-runs are free.
- **Negative:** the coordinator cannot skip embedding work up front; duplicate text within one fan-out is looked up twice, though the second lookup is a hit.
- **Follow-ups:** the pointer in ADR-0009 is added with this ADR (Major; owner: architecture, resolved on acceptance); the index writer reads cached vectors by content hash (Minor; owner: retrieval); measure the duplicate-scheduling rate to confirm the reversal trigger (Minor; owner: evaluation).
- **Local realisation:** see ADR-0023 (local prototype profile). This decision is unchanged.

## Diagram

The placement is shown in the confirmed Level 2 drawing [step2_lvl2_v6_embed-and-index.drawio](../architecture/c4/step2_lvl2_v6_embed-and-index.drawio): the indexing coordinator hands ids to the embedding worker, the embedding worker reads and writes the embedding cache, and the index writer reads the cached vector by content hash.
