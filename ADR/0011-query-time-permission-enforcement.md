# 0011. Query-time permission enforcement

- **Status:** Accepted
- **Date:** 2026-11-29
- **Deciders:** Team Lead, Architect, Development Team
- **Contributor:** Daniel Kryska
- **Scope:** Cross-cutting
- **Related:** ADR-0010, FR-04, NFR-06

> Revised 2026-12 (v1 plan, item A6): the on-behalf-of token transport is recorded — the OBO token travels as the SQS message attribute `Authorization`, audience-bound to the next hop with a 15-minute lifetime; ingestion hops use the `rag-ingest` service identity with the uploader id in the message body; the evaluation runner uses `rag-eval` with role `ci-runner`.

## Context

An adviser in Geneva must never receive Zürich private-banking documents — not through retrieval, not through the model, not through an error message. Permissions therefore cannot be a UI concern or a model instruction; they must be enforced by the retrieval system itself. The decision is **where and how entitlements are resolved and enforced for every query**.

It is decided now because permission enforcement is the single strongest tenant-isolation guarantee in the system, and the enforcement point determines where ACL data must live on every chunk and index entry.

## Hard requirements

| ID | Requirement (as it constrains this decision) |
| --- | --- |
| HR-1 | FR-04 — entitlements are resolved server-side at query time from the identity provider/directory |
| HR-2 | Every retrieval path (keyword, vector, rerank) filters by entitlement before any result leaves the service |
| HR-3 | ACL metadata rides on every chunk and index entry, written at ingestion |
| HR-4 | Client-supplied permission claims are never trusted |
| HR-5 | NFR-06 — tenant isolation holds even when a service fails: an error can never leak another tenant's rows |

## Soft requirements

| ID | Requirement |
| --- | --- |
| SR-1 | Entitlement resolution adds < 50 ms to the query path |
| SR-2 | A revoked entitlement takes effect within one minute |

## Options considered

&#9989; = satisfies, &#10060; = fails.

| Title | HR-1 server-side | HR-2 every path filters | HR-3 ACL on chunks | HR-4 no client claims | HR-5 fail-closed |
| --- | --- | --- | --- | --- | --- |
| A — query-time entitlement filter, fail-closed | &#9989; IDP/directory lookup | &#9989; filter before rerank | &#9989; ingestion writes ACL | &#9989; server-only | &#9989; error = empty result |
| B — pre-filtered per-user indexes | &#9989; built from directory | &#9989; implicit per index | &#10060; ACL only in index copies | &#9989; server-only | &#9989; empty index |
| C — post-generation filtering | &#9989; server-side check | &#10060; model already saw rows | &#10060; ACL on chunks only | &#9989; server-only | &#10060; leak until filtered |

### Option A — query-time entitlement filter, fail-closed

The BFF/query preparation resolves the user's entitlements against the IDP/directory at query time; the resolved set is applied as a mandatory filter in the keyword and vector paths before reranking; any resolution failure returns an empty result, never an unfiltered one. Pros: enforcement at the only place that matters — before data leaves the retrieval services; revocation is instant per query (SR-2). Cons: the directory becomes a query-path dependency (cached with a short TTL). Failure mode: directory outage → queries degrade to "permissions unavailable" — fail-closed, no leak (HR-5).

### Option B — pre-filtered per-user indexes

A dedicated index per user, built from directory data. Pros: simple queries. Cons: an index per user is a storage and consistency explosion; revocation lag is rebuild time, not query time; HR-3 fails (ACL logic lives in copies).

### Option C — post-generation filtering

Filter the answer after the model has seen the passages. Pros: trivial. Cons: the model has already read data outside the user's scope — a leak by design (HR-2/HR-5 fail).

## Decision

We will adopt **Option A — query-time entitlement filtering, fail-closed**: server-side resolution at query time, mandatory ACL filters in every retrieval path before reranking, ACL metadata written with every chunk at ingestion, and empty results on any resolution failure. Reversal: none expected — this is the core of FR-04; refinements (finer attribute resolution) extend it without replacing it.

### On-behalf-of token transport

The permission model needs one identity decision at every hop, recorded here for the Level 3 drawings:

- **On-behalf-of calls.** The OBO token travels as the SQS message attribute `Authorization`. It is audience-bound to the next hop and has a 15-minute lifetime; every consumer validates it before doing work.
- **Ingestion.** Ingestion hops do not carry a user token. They use the `rag-ingest` service identity (client credentials), and the uploader id travels in the message body so every write keeps its provenance.
- **Evaluation.** The evaluation runner uses the `rag-eval` service identity with role `ci-runner` (client credentials).

### Exemplar flow (synthetic data)

A Geneva adviser submits a question. The BFF resolves her entitlements: `tenant: geneva-pb`, `scope: discretionary-mandates`. The hybrid retrieval applies `tenant = geneva-pb` to both queries before fusion; a Zürich clause never enters the candidate set. A directory hiccup on the next query: resolution fails → the query returns "permissions unavailable" and nothing else — no unfiltered fallback.

## Diagram

The enforcement point in the query path:

```mermaid
flowchart TD
    subgraph BE["Backend"]
        BFF["BFF<br/>[service]<br/>entitlement resolution"]
        HYB["Hybrid retrieval<br/>[service]"]
    end
    subgraph EXT["External systems"]
        DIR["Identity provider / directory"]
    end
    subgraph REPOS["Repositories"]
        OS["OpenSearch index<br/>text (BM25) + vectors (k-NN)<br/>ACL metadata"]
    end
    BFF -->|"[https] resolve entitlements"| DIR
    BFF -->|"[http] query + entitlement set"| HYB
    HYB -->|"[https] filtered BM25 query"| OS
    HYB -->|"[https] filtered k-NN query"| OS
    DIR -.->|"failure"| BFF
    BFF -.->|"fail-closed: empty result"| HYB
```

## Well-architected assessment

| Pillar | Impact | Evidence and mitigation |
| --- | --- | --- |
| Operational excellence | positive | One enforcement point with one failure mode; revocation is per-query, not per-rebuild |
| Security | positive | Tenant isolation enforced before any data leaves retrieval; fail-closed on directory errors |
| Reliability | neutral | Directory dependency mitigated by short-TTL caching; outages degrade to empty results, not leaks |
| Performance efficiency | positive | < 50 ms resolution inside the query budget (SR-1) |
| Cost optimization | neutral | No per-user index storage |
| Sustainability | neutral | No meaningful footprint |

## Simplification check

- Removed: per-user indexes, post-generation filters, client-side permission checks.
- Simplest viable option: Option A is the simplest design that holds HR-1 to HR-5.

## Consequences

- **Positive:** the Geneva/Zürich guarantee is structural; instant revocation; one code path to audit.
- **Negative:** the directory is on the query path; ACL metadata must be maintained at ingestion.
- **Follow-ups:** entitlement cache TTL tuning (owner: observability ADR-0017); ingestion ACL schema (owner: retrieval ADR-0010).
- **Local realisation:** see ADR-0023 (local prototype profile). This decision is unchanged.

## Neglected

- Per-document (as opposed to per-tenant) ACLs — chunk-level ACL metadata supports adding them without a redesign.
- Dynamic attribute evaluation at the store level — the filter stays in the retrieval services, not in the DB engine.
