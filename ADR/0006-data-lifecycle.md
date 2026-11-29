# 0006. Data lifecycle: archival, immutability, and access control

- **Status:** Accepted
- **Date:** 2026-11-29
- **Deciders:** Team Lead, Architect, Development Team
- **Contributor:** Daniel Kryska
- **Scope:** Cross-cutting
- **Related:** ADR-0003, ADR-0007, ADR-0016, FR-07, NFR-06

## Context

Regulated documents are evidence. A compliance officer must be able to reconstruct any answer months later, and nobody — not even an engineer with production access — may make a document silently disappear. The decision is **how data lives and dies**: deletion policy (there is none), archival, immutability, and the access-control model layered on top of every store.

It is decided now because every store built from here on inherits these rules, and retrofitting them later means migrating data that must never be moved carelessly.

## Hard requirements

| ID | Requirement (as it constrains this decision) |
| --- | --- |
| HR-1 | Documents and data are never deleted at any point — archiving replaces deletion |
| HR-2 | Moving data between stores is allowed (raw → processed → archived) and is audited |
| HR-3 | Processed and audit data carry a data lock (WORM): once written, records cannot be modified |
| HR-4 | Row-level security on every tenant table — a tenant row is invisible to others by construction |
| HR-5 | RBAC on the system level: fixed roles (records administrator, compliance officer, engineer) with least privilege |
| HR-6 | ABAC in code: attribute rules such as `engineer → [can move data, can re-index]` are expressed and versioned in code |

## Soft requirements

| ID | Requirement |
| --- | --- |
| SR-1 | Archived data remains retrievable within one business day |
| SR-2 | Access-control rules are reviewable as code, not configuration buried in a console |

## Options considered

&#9989; = satisfies, &#10060; = fails.

| Title | HR-1 no deletion | HR-2 audited moves | HR-3 data lock | HR-4 row-level | HR-5 system RBAC | HR-6 ABAC in code |
| --- | --- | --- | --- | --- | --- | --- |
| A — append-only stores + archival + RLS/RBAC/ABAC | &#9989; archive-only | &#9989; move events | &#9989; WORM on processed/audit | &#9989; tenant columns | &#9989; fixed roles | &#9989; policy-as-code |
| B — soft delete with purge jobs | &#10060; purge exists | &#9989; soft-delete flag | &#10060; updatable rows | &#9989; tenant columns | &#9989; fixed roles | &#10060; ad-hoc rules |
| C — per-tenant retention with deletion | &#10060; scheduled deletion | &#9989; tenant tooling | &#10060; none | &#9989; tenant columns | &#9989; fixed roles | &#10060; ad-hoc rules |

### Option A — append-only stores, archival, row-level security, RBAC + ABAC

No store supports physical deletion; documents that leave the active path move to an archived store with an audit event. Processed and audit stores are WORM. Every tenant table enforces row-level security; fixed system roles carry least privilege; attribute rules live in code and are reviewed like any other change. Pros: every HR holds by construction; the compliance story is provable. Cons: storage grows monotonically; archival tiering must be managed per platform. Failure mode: a wrong ABAC rule — found in code review, rolled back like any code change, with the audit trail intact.

### Option B — soft delete with purge jobs

Rows get a deleted flag; a job purges them later. Pros: familiar. Cons: purge is deletion (HR-1 fails); WORM is absent (HR-3 fails).

### Option C — per-tenant retention with deletion

Each tenant sets retention, then data is deleted on schedule. Pros: flexible for tenants. Cons: deletion by design (HR-1 fails) — for a regulated-finance showcase this is the exact behavior the system exists to prevent.

## Decision

We will adopt **Option A**: append-only stores everywhere, archival instead of deletion, WORM data lock on processed and audit stores, row-level security on tenant tables, system-level RBAC, and ABAC rules in code. Data may move between stores but never disappear. Reversal: none expected — this is a compliance-shaped constraint, and any exception requires a regulatory argument recorded in a superseding ADR.

### Exemplar flow (synthetic data)

A superseded policy document `policy-2019-07.pdf` is no longer active. The records administrator triggers archival: the file moves from the processed store to the archived store, and the audit store records `document.archived{id, by: ra-keller, at: …}`. An engineer later runs a re-indexing job — allowed by the ABAC rule `engineer → [can re-index]`, denied for `engineer → [can delete]` because that rule does not exist.

## Diagram

Where the lifecycle rules attach across the stores:

```mermaid
flowchart TD
    subgraph REPOS["Repositories"]
        RAW["Raw store<br/>append-only"]
        PROC["Processed store<br/>WORM"]
        ARCH["Archived store<br/>cold tier"]
        AUDIT["Audit store<br/>WORM"]
    end
    subgraph CTRL["Access control"]
        RBAC["RBAC roles<br/>records admin · compliance · engineer"]
        ABAC["ABAC rules in code<br/>engineer → [can move data, can re-index]"]
        RLS["Row-level security<br/>per tenant table"]
    end
    RAW -->|"[event] move (audited)"| PROC
    PROC -->|"[event] archive (audited)"| ARCH
    PROC -.->|"[event] audit event"| AUDIT
    RBAC -->|"grants"| RAW
    RBAC -->|"grants"| PROC
    ABAC -->|"constrains"| PROC
    RLS -->|"filters"| PROC
```

## Well-architected assessment

| Pillar | Impact | Evidence and mitigation |
| --- | --- | --- |
| Operational excellence | positive | Access rules reviewed as code; archival is a routine, audited operation |
| Security | positive | No deletion path exists at all; RLS by construction; RBAC/ABAC layered least privilege |
| Reliability | positive | WORM stores cannot be corrupted by accident or by a bad deploy |
| Performance efficiency | neutral | Cold-tier archival keeps active stores small |
| Cost optimization | neutral | Archival to cold tiers caps storage cost growth |
| Sustainability | neutral | Cold tiers reduce energy footprint vs hot storage |

## Simplification check

- Removed: purge jobs, per-tenant retention engines, custom access middleware — platform RLS and code-level ABAC cover it.
- Simplest viable option: Options B/C are simpler to operate but reintroduce deletion, which the requirement forbids.

## Consequences

- **Positive:** provable no-deletion; auditable moves; code-reviewed access rules; compliance reconstruction guaranteed.
- **Negative:** monotonic storage growth must be budgeted; WORM limits schema corrections on processed data.
- **Follow-ups:** archival tier selection per platform (owner: platform architects, Level 3); ABAC rule catalogue (owner: security review).

## Neglected

- Legal-hold workflows per tenant — a tenant-specific hold flag can be added later without changing the model.
- Cryptographic time-stamping of archive entries — deferred until a regulator asks for it.
