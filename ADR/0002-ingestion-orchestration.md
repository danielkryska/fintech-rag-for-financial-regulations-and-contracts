# 0002. Ingestion orchestration: workflow engine vs custom orchestration service

- **Status:** Accepted
- **Date:** 2026-11-29
- **Deciders:** Team Lead, Architect, Development Team
- **Contributor:** Daniel Kryska
- **Scope:** Cross-cutting
- **Related:** FR-01, NFR-02, NFR-03, NFR-07

> Revised 2026-12 (v1 plan, item A5): the AWS realisation is an event-driven Lambda orchestrator whose processing state lives in `rag-temp-meta`, with retries and dead-letter handling from SQS. This is the production choice for v1, on its own merits; Step Functions is recorded as the rejected option.

## Context

Documents arrive as uploads and must be transformed into searchable, citable content: parse, OCR fallback, chunking, redaction, registration, and hand-off to indexing. That is a long-running, multi-stage pipeline that fails in the middle, must retry without duplicating work, and must never lose a document. The decision is **how the pipeline steps are orchestrated**: a managed workflow engine that coordinates workers, versus a custom orchestration service written for this system.

This ADR settles it now because the orchestrator is the backbone of step 1 — every later step (embedding, indexing, evaluation) receives its events — and because a wrong choice here is a rewrite of the pipeline's control plane, the most costly component to change later.

## Hard requirements

| ID | Requirement (as it constrains this decision) |
| --- | --- |
| HR-1 | FR-01 — every uploaded document is registered once; re-running a pipeline never duplicates the file or the chunks |
| HR-2 | NFR-02 — retries with dead-letter handling; a failing stage retries without losing the document |
| HR-3 | Long-running pipelines (large PDFs, OCR) may outlive any single request or process |
| HR-4 | Events between stages carry only IDs — payload data stays in the stores and is fetched by pointer |
| HR-5 | Pipeline state is observable: every stage's start, end, and failure is visible and traceable |
| HR-6 | NFR-03 — pipeline code runs inside the data boundary (EU/Swiss residency) |

## Soft requirements

| ID | Requirement |
| --- | --- |
| SR-1 | Pipeline definitions are readable workflow definitions, not application code |
| SR-2 | One orchestration interface across the three deployment targets (AWS, Azure, Kubernetes) |
| SR-3 | NFR-07 — idle cost near zero: no always-on orchestration server |

## Options considered

&#9989; = satisfies, &#10060; = fails.

| Title | HR-1 idempotent | HR-2 retries + DLQ | HR-3 long-running | HR-4 ID-only messages | HR-5 observable | HR-6 in-boundary |
| --- | --- | --- | --- | --- | --- | --- |
| A — managed workflow engine per platform | &#9989; exactly-once semantics | &#9989; built-in retries + DLQ | &#9989; days-long runs | &#9989; events carry IDs | &#9989; per-execution history | &#9989; runs in-region |
| B — custom orchestration service | &#10060; must be built carefully | &#10060; hand-written state machine | &#10060; checkpointing to build | &#9989; own message format | &#9989; own metrics | &#9989; own deploy |
| C — monolith orchestrator (one process) | &#10060; fragile on restarts | &#10060; in-memory retries | &#10060; bounded by process | &#10060; shared memory, no pointers | &#10060; logs only | &#9989; own deploy |

### Option A — managed workflow engine per platform

Step Functions on AWS, Durable Functions on Azure, an equivalent coordinator on Kubernetes. The pipeline is expressed as workflow definitions; workers stay stateless. Pros: retries, DLQ, history, and idempotency come from the platform; near-zero idle cost (SR-3). Cons: per-platform definition dialect; the K8s target needs an operator-grade coordinator. Failure mode: workflow service outage — documents stay in the raw store, workflows resume from history.

The AWS v1 realisation is an event-driven Lambda orchestrator that keeps its processing state in the `rag-temp-meta` table, with the queue supplying retries and the dead-letter path. It is chosen as the production design, not as a local shortcut: it removes the per-platform workflow dialect, keeps every stage in application code and in the same handlers that run in both profiles, and has no idle cost. SR-1 is traded deliberately for v1 — the pipeline is application code rather than a readable workflow definition. A managed workflow engine restores SR-1 when a step needs long-running, compensated, or independently auditable execution.

### Option B — custom orchestration service

A service we build: state machine, checkpointing, retries, DLQ. Pros: one codebase across targets. Cons: we own a distributed-state problem for no product value; exactly-once semantics are famously hard to get right; it becomes the most costly component to maintain.

### Option C — monolith orchestrator

One process drives the pipeline. Simplest possible, but fails HR-1 to HR-3: a restart loses state, long OCR runs block the process, and horizontal scaling is not possible.

## Decision

We will adopt **Option A**: a managed workflow engine per platform, with stateless workers on a shared queue. Events between stages carry only IDs; consumers fetch payloads from the stores by pointer (HR-4). For v1 on AWS, the production realisation is an **event-driven Lambda orchestrator** with its processing state in `rag-temp-meta` and retries and dead-letter handling from SQS: the workflow-engine dialect is deferred until a stage needs long-running or compensated execution. Step Functions is the recorded alternative for that stage. Reversal: if a pipeline stage needs long-running, compensated, or independently auditable execution, or the three targets drift in capabilities, re-evaluate with a portable workflow definition.

### Exemplar flow (synthetic data)

A records administrator uploads `policy-2026-11.pdf`. The orchestrator registers the file (ID `f-8841`), writes the processing record to `rag-temp-meta`, and emits `document.uploaded{id: f-8841}`. The pdf worker fetches `f-8841`, extracts text, and emits `document.parsed{id: f-8841}`. A crash mid-OCR returns the message to the queue; three failed receives move it to the DLQ; no file is processed twice. The pipeline ends by emitting `document.processed{id: f-8841}` — the hand-off event to step 2.

## Diagram

The orchestration segment of the step-1 flow:

```mermaid
flowchart TD
    subgraph BE["Backend"]
        WF["Ingestion orchestrator<br/>[orchestrator]<br/>processing state in rag-temp-meta<br/>retries and DLQ from SQS"]
        WORKERS["Workers<br/>[worker]<br/>pdf · docx · html · text · ocr"]
        REG["File registration<br/>[service]"]
    end
    subgraph REPOS["Repositories"]
        RAW["Raw store"]
        META["Metadata DB"]
        PROC["Processed store"]
    end
    REG -->|"1. [http] register file"| META
    REG -->|"2. [event] document.uploaded{id}"| WF
    WF -->|"3. [queue message] stage job{id}"| WORKERS
    WORKERS -->|"4. [http] fetch by id"| RAW
    WORKERS -->|"5. [http] write result"| PROC
    WORKERS -->|"6. [event] document.processed{id}"| WF
```

## Well-architected assessment

| Pillar | Impact | Evidence and mitigation |
| --- | --- | --- |
| Operational excellence | positive | Platform history and retries replace hand-written state machines; the orchestrator is small and definition-driven |
| Security | neutral | Workers run in-boundary with least-privilege store access; messages carry no payload data (HR-4) |
| Reliability | positive | Exactly-once registration with a processing record; SQS retries and a DLQ after three receives; resumes from stored state after outages |
| Performance efficiency | neutral | Orchestration overhead is per-event, negligible against OCR and parsing cost |
| Cost optimization | positive | Serverless orchestration: near-zero idle cost (SR-3) |
| Sustainability | positive | No always-on orchestration servers |

## Simplification check

- Removed: custom state machine, checkpoint store, retry logic — provided by the processing record, SQS, and the DLQ.
- Simplest viable option: Option C is simplest but fails HR-1 to HR-3; Option A adds only the orchestrator and the queue topology.
- Why the chosen option is no more complex than necessary: on AWS the orchestrator is one Lambda function plus an SQS queue; no workflow runtime is operated in v1.

## Consequences

- **Positive:** idempotent ingestion; retries and DLQ without our own state machine; the orchestrator stays small and reviewable.
- **Negative:** per-platform workflow dialects remain a maintenance cost; the K8s coordinator is the weakest link to evaluate early; the AWS workflow-engine realisation stays unproven until a stage needs it.
- **Follow-ups:** pick and spike the K8s coordinator (owner: architect-k8s); define the event schema (owner: worker model ADR-0003); revisit Step Functions when a stage needs long-running, compensated, or independently auditable execution (owner: infrastructure).

## Neglected

- Portable cross-platform workflow abstraction — deferred until the three targets show a real drift.
- Human-approval steps in the pipeline (e.g., manual quarantine review) — deferred to the data lifecycle ADR-0006.
