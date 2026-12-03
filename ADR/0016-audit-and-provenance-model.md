# 0016. Audit and provenance model

- **Status:** Accepted
- **Date:** 2026-11-29
- **Deciders:** Team Lead, Architect, Development Team
- **Contributor:** Daniel Kryska
- **Scope:** Cross-cutting
- **Related:** ADR-0001, ADR-0006, FR-07, NFR-05

> Revised 2026-12 (v1 plan, item A13): the insert-if-absent requirement is realised as an S3 conditional write — `PutObject` with `If-None-Match: *`; an HTTP 412 response means the record already exists and counts as success.

## Context

A compliance officer must be able to reconstruct any answer afterwards: who asked, what the sources were, which model and prompt versions produced it, and what it cost. That is provenance, and it is a legal requirement, not a logging nicety. The decision is **what every answer records, where the records live, and how they leave the system**.

It is decided now because the audit store is written from the first line of the query path — retrofitting it means replaying history that was never captured.

## Hard requirements

| ID | Requirement (as it constrains this decision) |
| --- | --- |
| HR-1 | FR-07 — every answer logs sources, requester, and model/prompt versions |
| HR-2 | Intake audit at the BFF (question, entitlements, quota) and final audit at the answer worker (answer, citations, tokens, cost) |
| HR-3 | The audit store is append-only with a data lock (WORM, per ADR-0006) — records are never modified or deleted |
| HR-4 | Audit records export to the corporate SIEM continuously |
| HR-5 | NFR-05 — the provenance log is part of the transparency record (model card, notice) |
| HR-6 | Audit reads are role-gated: compliance officer and auditor only |

## Soft requirements

| ID | Requirement |
| --- | --- |
| SR-1 | Audit writes add < 10 ms to the query path |
| SR-2 | Every answer is reconstructable end to end from the audit store alone |

## Options considered

&#9989; = satisfies, &#10060; = fails.

| Title | HR-1 full record | HR-2 two-point audit | HR-3 WORM | HR-4 SIEM export | HR-5 transparency | HR-6 role-gated reads |
| --- | --- | --- | --- | --- | --- | --- |
| A — WORM audit store with SIEM export | &#9989; structured events | &#9989; BFF + answer worker | &#9989; data lock | &#9989; continuous export | &#9989; feeds model card | &#9989; RBAC on reads |
| B — relational rows with retention | &#9989; structured events | &#9989; BFF + answer worker | &#10060; updatable rows | &#9989; batch export | &#9989; feeds model card | &#9989; RBAC on reads |
| C — application log files | &#10060; unstructured | &#9989; both points | &#10060; rotatable files | &#10060; manual shipping | &#10060; not queryable | &#10060; file access only |

### Option A — WORM audit store with continuous SIEM export

Structured audit events per query: intake (who, when, question, entitlements, quota), retrieval (candidate set), generation (model, prompt version, answer, citations, tokens, cost), and stream delivery. The store is append-only with a data lock; a continuous exporter ships events to the corporate SIEM; reads are role-gated. Pros: every HR holds; reconstruction is a single store query (SR-2); tamper-evidence by construction. Cons: WORM storage grows monotonically (already decided in ADR-0006). Failure mode: exporter down → events queue locally and catch up; nothing is dropped, nothing is rewritable.

### Option B — relational rows with retention

Audit rows in a normal relational table, pruned after N months. Pros: familiar. Cons: rows are updatable and prunable — provenance that can be edited or expire is not provenance (HR-3 fails).

### Option C — application log files

Log lines shipped occasionally. Pros: zero design. Cons: unstructured, rotatable, unqueryable — reconstruction becomes archaeology (HR-1/HR-3/HR-5 fail).

## Decision

We will adopt **Option A — WORM audit store with continuous SIEM export**: structured events at intake and at final audit, append-only with a data lock, role-gated reads, and continuous export to the SIEM. The provenance log feeds the transparency record (model card, notice) per NFR-05. Reversal: none — the WORM property is the point; scaling questions go to the data lifecycle ADR-0006, not to a softer store.

### Write mechanism

Every `AuditRepository` writes with an S3 conditional write: `PutObject` with `If-None-Match: *` on the key

`audit/{tenant}/{yyyy}/{mm}/{dd}/{msgId or docId}/{stage}/{seq}.json`.

The object key is the idempotency key. An HTTP 412 response means the record was already written and counts as success, so a retried message never duplicates an audit event and never overwrites one. The repository contract is the same for every writer.

### Exemplar flow (synthetic data)

A Zürich adviser asks a question at 14:02. The BFF writes the intake event `audit.intake{query-id q-7712, user, tenant, entitlements, quota-remaining}`. The answer worker writes `audit.answer{query-id q-7712, model bedrock-claude-standard@v3, prompt ctx-v12, citations [c-101, c-208, c-314], tokens 812, cost $0.013}`. The exporter ships both to the SIEM within a second. Three months later, the compliance officer reconstructs the answer — sources, versions, cost — from the audit store alone.

## Diagram

The audit write points on the question and answer paths:

```mermaid
flowchart TD
    subgraph BE["Backend"]
        BFF["BFF<br/>[service]<br/>intake audit"]
        AW["Answer worker<br/>[worker]<br/>final audit"]
    end
    subgraph REPOS["Repositories"]
        AUDIT["Audit store<br/>[audit store]<br/>WORM · role-gated"]
        EXPORT["SIEM exporter<br/>[service]"]
    end
    subgraph EXT["External systems"]
        SIEM["Corporate SIEM"]
    end
    BFF -->|"[event] audit.intake"| AUDIT
    AW -->|"[event] audit.answer"| AUDIT
    AUDIT -->|"[event stream] continuous export"| EXPORT
    EXPORT -->|"[https] ship events"| SIEM
```

## Well-architected assessment

| Pillar | Impact | Evidence and mitigation |
| --- | --- | --- |
| Operational excellence | positive | Structured events make reconstruction a query, not an investigation |
| Security | positive | WORM + role-gated reads; tamper-evident by construction |
| Reliability | positive | Exporter queues locally and catches up; no event is droppable |
| Performance efficiency | positive | < 10 ms write overhead (SR-1) |
| Cost optimization | neutral | WORM growth budgeted under ADR-0006 |
| Sustainability | neutral | Cold-tier archival applies to audit history |

## Simplification check

- Removed: retention jobs, log shippers, per-service audit silos — one store, one exporter.
- Simplest viable option: Option C is simpler but unqueryable and rotatable (HR-1/HR-3).

## Consequences

- **Positive:** full reconstruction; tamper-evident; transparency record satisfied; SIEM integration.
- **Negative:** WORM growth; the exporter is a new always-on component.
- **Follow-ups:** SIEM schema agreement (owner: security); audit read roles in RBAC catalogue (owner: data lifecycle ADR-0006).

## Neglected

- Cryptographic hashing chains across events — the WORM store plus SIEM copy covers the stated threat model.
- Per-tenant audit partitions — tenant scoping rides in the event fields; physical separation deferred.
