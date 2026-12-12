# 0012. Budget, quota, and graceful degradation

- **Status:** Accepted
- **Date:** 2026-11-29
- **Deciders:** Team Lead, Architect, Development Team
- **Contributor:** Daniel Kryska
- **Scope:** Cross-cutting
- **Related:** ADR-0001, ADR-0015, NFR-02, NFR-07

> Revised 2026-12 (v1 plan, cross-reference fix required by item A1): the exemplar names the configured standard-tier model from ADR-0001 instead of the removed invented model; no decision here changes.

## Context

Model calls are the dominant cost, and demand can spike. The system must throttle fairly, account for every token, and — when the budget is exhausted — keep serving answers instead of failing. The decision is **how budgets and quotas are enforced and what degradation looks like**.

It is decided now because quota checks sit at the entry and the exit of the question path, and every cost metric downstream (audit, monitoring, evaluation) reads from this mechanism.

## Hard requirements

| ID | Requirement (as it constrains this decision) |
| --- | --- |
| HR-1 | NFR-02 — token-bucket throttling on model calls, per user and per tenant |
| HR-2 | Quota is checked at intake (BFF) and again at the streaming edge before tokens flow |
| HR-3 | When the budget is exhausted the system degrades to retrieval-only answers — never hard failure |
| HR-4 | NFR-07 — every query's token and cost accounting is attributed per user and tenant |
| HR-5 | Quota events are recorded for audit and monitoring |

## Soft requirements

| ID | Requirement |
| --- | --- |
| SR-1 | Quota checks add < 20 ms to the query path |
| SR-2 | Bursts within the token-bucket depth are absorbed without user-visible throttling |

## Options considered

&#9989; = satisfies, &#10060; = fails.

| Title | HR-1 token bucket | HR-2 dual check | HR-3 retrieval-only | HR-4 attribution | HR-5 quota events |
| --- | --- | --- | --- | --- | --- |
| A — quota service, retrieval-only degradation | &#9989; per user + tenant | &#9989; BFF + edge | &#9989; documented mode | &#9989; per query | &#9989; audit + metrics |
| B — hard cutoff at the BFF | &#9989; simple limit | &#9989; BFF only | &#10060; user sees errors | &#9989; per query | &#9989; audit |
| C — overage with alerts only | &#10060; no throttle | &#9989; BFF only | &#10060; unlimited spend | &#9989; after the fact | &#9989; alerts |

### Option A — quota service with retrieval-only degradation

A quota service holds per-user and per-tenant token buckets; the BFF checks at intake, the edge streaming service checks again before the first token; when a bucket is exhausted the query path switches to retrieval-only mode — the system answers with retrieved passages and an explicit "budget exhausted" note, no model call. Pros: every HR holds; users always get an answer; spend is provably bounded. Cons: one more service on the hot path (mitigated by a local cache). Failure mode: quota service down → fail-closed to retrieval-only until it recovers (spend never exceeds budget by accident).

### Option B — hard cutoff at the BFF

Once over quota, requests are rejected. Pros: simplest. Cons: rejection is not degradation — the user gets an error, not an answer (HR-3 fails).

### Option C — overage with alerts

No throttling; alerts after the fact. Pros: nothing on the path. Cons: budget exhaustion is reactive; spend is unbounded between alert and action (HR-1/HR-3 fail).

## Decision

We will adopt **Option A — quota service with retrieval-only degradation**: token buckets per user and tenant, checked at BFF intake and again at the streaming edge, degrading to retrieval-only answers when exhausted. Quota and cost events flow to the audit store and monitoring. Reversal: if retrieval-only answers prove misleading in user testing, the degraded mode becomes "retrieval plus explicit budget notice" — the mechanism itself stays.

### Exemplar flow (synthetic data)

A tenant's monthly token budget is 90% consumed. A Zürich adviser submits a question: the BFF check passes (bucket not empty), the answer worker calls the configured standard-tier model (ADR-0001), the edge service checks again before streaming — bucket empty mid-answer? No: the check happens before the first token, and the answer is already committed. The next question finds the bucket exhausted: the path switches to retrieval-only, the answer shows the top passages with the note "budget exhausted — showing retrieved sources only", and the audit store records `quota.degraded{tenant, user, tokens-saved}`.

## Diagram

The quota checkpoints on the question path:

```mermaid
flowchart TD
    subgraph BE["Backend"]
        BFF["BFF<br/>[service]<br/>intake quota check"]
        AW["Answer worker<br/>[worker]"]
        EDGE["Edge streaming service<br/>[service]<br/>pre-stream quota check"]
    end
    subgraph REPOS["Repositories"]
        QUOTA["Quota service<br/>token buckets"]
        AUDIT["Audit store"]
    end
    BFF -->|"[http] check + reserve"| QUOTA
    BFF -->|"ok"| AW
    BFF -.->|"exhausted: retrieval-only"| AW
    EDGE -->|"[http] check before first token"| QUOTA
    QUOTA -->|"[event] quota events"| AUDIT
```

## Well-architected assessment

| Pillar | Impact | Evidence and mitigation |
| --- | --- | --- |
| Operational excellence | positive | One degradation mode, documented and runbooked; quota state observable per tenant |
| Security | neutral | Quota data is tenant-scoped; no cross-tenant state |
| Reliability | positive | Fail-closed to retrieval-only; users always receive an answer |
| Performance efficiency | positive | < 20 ms checks with local caching (SR-1) |
| Cost optimization | positive | Spend is provably bounded; token accounting feeds every cost metric |
| Sustainability | neutral | Retrieval-only mode is near-zero energy per query |

## Simplification check

- Removed: per-model quota stacks, hard cutoffs, post-hoc alerting.
- Simplest viable option: Option B is simpler but rejects users instead of degrading (HR-3).

## Consequences

- **Positive:** bounded spend; fair throttling; users keep getting answers; complete attribution.
- **Negative:** quota service is on the hot path — mitigated by caching and fail-closed mode.
- **Follow-ups:** bucket sizing per role (owner: online evaluation ADR-0019); degradation UX wording (owner: product).

## Neglected

- Pre-purchase / reserved capacity tiers per tenant — buckets are soft quotas, not billing.
- Cross-tenant pooled budgets — each tenant's bucket is independent.
