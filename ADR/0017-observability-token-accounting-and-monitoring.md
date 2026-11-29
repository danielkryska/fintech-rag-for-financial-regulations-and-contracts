# 0017. Observability, token accounting, and monitoring

- **Status:** Accepted
- **Date:** 2026-11-29
- **Deciders:** Team Lead, Architect, Development Team
- **Contributor:** Daniel Kryska
- **Scope:** Cross-cutting
- **Related:** ADR-0012, ADR-0016, ADR-0019, NFR-01, NFR-02, NFR-07

## Context

A question crosses a dozen services before its answer arrives. When the P95 drifts, when a tenant's cost spikes, or when a retrieval outage begins, the team must see it in minutes, with one story from intake to answer. The decision is **how the system is observed and what the money metrics look like**: tracing, metrics, token accounting, and the alerts that fire.

It is decided now because every service instruments against this model from its first line — retrofitting correlation IDs means touching every handler.

## Hard requirements

| ID | Requirement (as it constrains this decision) |
| --- | --- |
| HR-1 | One correlation ID per question, carried end to end from intake to answer |
| HR-2 | NFR-07 — per-query token and cost accounting, attributed per user and tenant |
| HR-3 | NFR-01 — latency is measured per stage so the P95 ≤ 3 s budget is attributable |
| HR-4 | Alerts fire on error budgets, quota exhaustion (ADR-0012), and retrieval outages |
| HR-5 | NFR-02 — degradation modes (retrieval-only, reranker fallback) are visible as metrics, not just logs |

## Soft requirements

| ID | Requirement |
| --- | --- |
| SR-1 | Traces, metrics, and logs share one standard (OpenTelemetry-compatible) across all three platforms |
| SR-2 | A question's full story is reconstructable from one trace ID |

## Options considered

&#9989; = satisfies, &#10060; = fails.

| Title | HR-1 correlation ID | HR-2 token accounting | HR-3 per-stage latency | HR-4 alerts | HR-5 degradation metrics |
| --- | --- | --- | --- | --- | --- |
| A — OpenTelemetry traces + metrics + alerts | &#9989; native trace context | &#9989; counters per query | &#9989; spans per stage | &#9989; error budgets + quotas | &#9989; mode counters |
| B — logs only, manual grep | &#10060; no join key discipline | &#10060; best-effort | &#10060; hand-computed | &#10060; none | &#10060; buried in text |
| C — vendor APM, platform-locked | &#9989; vendor tracing | &#9989; vendor tags | &#9989; vendor spans | &#9989; vendor rules | &#9989; vendor metrics |

### Option A — OpenTelemetry-compatible traces, metrics, and alerts

Every service propagates the correlation ID as trace context; spans cover each stage (retrieval, rerank, generation, stream); token and cost counters attach per query; alerts read error budgets, quota exhaustion, and degradation-mode counters. Pros: one standard across AWS, Azure, and K8s (SR-1); per-stage attribution of the latency budget; the same trace ID joins with the audit store. Cons: instrumentation discipline across every service — a non-negotiable, not a burden. Failure mode: tracing backend down → services buffer spans and metrics degrade to the last-known values with a clear alert, never silently.

### Option B — logs only

Log lines, grepped by hand. Pros: zero setup. Cons: correlation IDs live only in discipline; per-stage latency and cost attribution become manual work (HR-1 to HR-5 all fail in practice).

### Option C — vendor APM per platform

Each platform's native APM. Pros: fast setup. Cons: three observability dialects; the portable K8s target gets a fourth; SR-1 fails and the team triages in three consoles.

## Decision

We will adopt **Option A — OpenTelemetry-compatible observability**: correlation-ID traces end to end, per-stage latency spans, per-query token and cost counters, and alerts on error budgets, quota exhaustion, and retrieval outages. Degradation modes are first-class metrics. Reversal: if a platform's managed observability proves strictly superior for its Level 3 drawing, that platform may export OTLP into it — the standard stays.

### Exemplar flow (synthetic data)

A question with correlation ID `q-7712` crosses nine services. The trace shows: intake 4 ms, retrieval 180 ms, rerank 240 ms, generation 900 ms, stream 4.1 s — total well inside budget. The cost counters sum to $0.015. A week later the same trace is reopened from an alert: rerank P95 had drifted to 610 ms — the alert fired on the error budget before any user noticed.

## Well-architected assessment

| Pillar | Impact | Evidence and mitigation |
| --- | --- | --- |
| Operational excellence | positive | One story per question; alerts on budgets before users feel drift |
| Security | neutral | Traces carry IDs and metadata only — no payloads, no PII (messages are ID-only per ADR-0002) |
| Reliability | positive | Degradation modes are measurable; outage detection is automatic |
| Performance efficiency | positive | Per-stage spans attribute the latency budget precisely |
| Cost optimization | positive | Token accounting per query feeds the quota and audit systems |
| Sustainability | neutral | Retention tiers for traces and metrics per platform |

## Simplification check

- Removed: platform APM silos, log-based forensics, hand-rolled correlation.
- Simplest viable option: Option B is simpler to start but fails every HR the first time something drifts.

## Consequences

- **Positive:** end-to-end story per question; attributed latency and cost; automatic alerts.
- **Negative:** instrumentation discipline across services; tracing backend becomes infrastructure to run.
- **Follow-ups:** golden-signal dashboards per step (owner: operations); alert thresholds tuned from step-4 data (owner: online evaluation ADR-0019).

## Neglected

- Distributed profiling (CPU flame graphs per service) — traces cover the stated needs.
- Anomaly detection on answer quality in real time — that is the online evaluation ADR-0019's job.
