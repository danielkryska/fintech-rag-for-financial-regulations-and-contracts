# 0001. LLM hosting and selection for answer generation

- **Status:** Accepted
- **Date:** 2026-11-29
- **Deciders:** Team Lead, Architect, Development Team
- **Contributor:** Daniel Kryska
- **Scope:** Cross-cutting
- **Related:** ADR-0014, FR-05, FR-06, FR-07, NFR-01, NFR-02, NFR-03, NFR-04, NFR-06, NFR-07, NFR-08, EVAL-01, EVAL-02

## Context

Employees ask questions in natural language and need answers they can verify and act on: grounded in source passages, with inline citations, delivered as a stream, and reconstructable afterwards for compliance. Answer generation is performed by a generative model, and the choice of **model and hosting** settles three things everything downstream builds on: the quality ceiling, the largest cost line, and whether the system can run fully private.

This ADR resolves that choice. It is decided now — before prompts, guardrails, tiering logic, and evaluation are built — because switching models later is a prompt- and evaluation-level change, not a configuration change. The problem is scoped to answer generation only: which model serves standard and low-risk questions, how it is hosted, and what happens when it cannot answer.

## Hard requirements

Non-negotiable; the chosen model and hosting must deliver every one. IDs trace to [REQUIREMENTS.md](../REQUIREMENTS.md); the wording here is scoped to this decision.

| ID | Requirement (as it constrains this decision) |
| --- | --- |
| HR-1 | NFR-01 — answers stream; P95 time-to-first-token ≤ 3 s |
| HR-2 | FR-05, FR-06 — grounded answers with inline citations, or an explicit "confidence: insufficient context" response instead of a guess |
| HR-3 | NFR-03 — no PII ever reaches the model; redaction happens before the call |
| HR-4 | NFR-04 — a private or locally hosted model must be possible where data may not leave the institution |
| HR-5 | NFR-06 — the model supports instruction hierarchy and output filtering (prompt-injection defenses) |
| HR-6 | NFR-07 — a cheaper model serves low-risk queries; token accounting per query |
| HR-7 | NFR-08 — the model accepts the assembled context within budget without truncating citations |
| HR-8 | FR-07 — model and prompt version are logged with every answer |

## Soft requirements

Desirable and tradeable; evaluated in the benchmark below.

| ID | Requirement |
| --- | --- |
| SR-1 | EVAL-01 — faithfulness ≥ 0.90 on the 100-question golden set |
| SR-2 | EVAL-02 — answer relevancy ≥ 0.85 on the golden set |
| SR-3 | Median cost per answer ≤ $0.02 |
| SR-4 | Output language: English only, matching the single-language corpus decision (candidate: embedding ADR) |

## Benchmark methodology (synthetic)

How the run was made:

- **Golden set:** 100 synthetic questions written by domain reviewers over 500 synthetic policy and contract documents; every question carries reference passages and an expected answer.
- **Identical pipeline per model:** the same retrieval results, the same prompt template (instruction hierarchy + citation anchors + insufficient-context instruction), the same context budget — only the model behind the call differs.
- **Metrics:** faithfulness, answer relevancy, and context precision per the RAG triad (EVAL-01 to EVAL-03), graded by a judge model against the reference passages; P95 time-to-first-token measured with streaming enabled; cost per answer computed from token counts × list price (self-hosted cost = amortized GPU cost at 40% utilization).
- All model names, scores, prices, and documents are synthetic showcase data.

## Benchmark results (synthetic)

| Model | Deployment | Faithfulness (≥ 0.90) | Answer relevancy (≥ 0.85) | Context precision (≥ 0.80) | P95 TTFT | Median cost / answer |
| --- | --- | --- | --- | --- | --- | --- |
| Atlas-70B | hosted API, streaming | **0.94** ✅ | 0.89 ✅ | 0.86 ✅ | 0.9 s | $0.014 |
| Stratus-Large | hosted API, streaming | 0.92 ✅ | 0.87 ✅ | 0.85 ✅ | 1.0 s | $0.012 |
| Meridian-72B | self-hosted, 2× GPU nodes | 0.91 ✅ | 0.86 ✅ | 0.84 ✅ | 1.6 s | $0.011 (at 40% GPU utilization) |
| Atlas-8B | hosted API, streaming | 0.87 ❌ | 0.81 ❌ | 0.80 ✅ | 0.4 s | $0.002 |

Atlas-8B fails SR-1/SR-2 and is therefore **not eligible as the primary model**; it stays in the running only for the low-risk tier (HR-6). Atlas-70B is the best-scoring model that passes every gate.

## Options considered

Checks against the hard requirements: &#9989; = satisfies, &#10060; = fails. Each cell carries the minimal reason.

| Title | HR-1 ≤ 3 s stream | HR-2 cited or insufficient | HR-3 PII-free calls | HR-4 private path | HR-5 instruction hierarchy | HR-6 cheap tier | HR-7 context budget | HR-8 version logged |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A — tiered hosted: Atlas-70B primary + Atlas-8B low-risk | &#9989; 0.9 s / 0.4 s | &#9989; 0.94 faithfulness | &#9989; redaction upstream | &#9989; self-hosted escape hatch | &#9989; strong adherence | &#9989; $0.002 tier | &#9989; 128k context | &#9989; per answer |
| B — self-hosted only: Meridian-72B | &#10060; 1.6 s + queue risk | &#9989; 0.91 faithfulness | &#9989; nothing leaves | &#9989; by definition | &#10060; weaker adherence | &#10060; one model, one price | &#9989; 128k context | &#9989; per answer |
| C — single hosted model: Atlas-70B only | &#9989; 0.9 s | &#9989; 0.94 faithfulness | &#9989; redaction upstream | &#10060; no private path | &#9989; strong adherence | &#10060; full price always | &#9989; 128k context | &#9989; per answer |

### Option A — tiered hosted: Atlas-70B primary, Atlas-8B for low-risk, self-hosted escape hatch

One primary hosted model behind the answer worker; low-risk questions route to the cheap model; the Meridian-72B self-hosted deployment serves tenants that require HR-4. Pros: best scores, lowest blended cost, keeps the private path. Cons: two hosted contracts to manage; tiering needs a risk classifier and its own evaluation. Lock-in: none at the C4 level — the answer worker hides the provider behind one interface; switching means a prompt-level regression run. Failure modes: provider outage → fallback to the secondary tier in retrieval-only mode; region failover recorded in the Level 3 drawings.

### Option B — self-hosted only (Meridian-72B)

One self-hosted model for every query. Pros: strongest residency story, no per-token invoice, full control. Cons: GPU fleet to operate and patch, capacity planning at 10× load, P95 risk under queue pressure (HR-1), no cheap tier (HR-6), idle capacity cost when traffic is low. The showcase would demonstrate private-deployment depth but at a materially higher operational burden.

### Option C — single hosted model (Atlas-70B only)

One hosted model, no tiering. Pros: simplest possible. Cons: HR-4 fails (no private path) and HR-6 fails (low-risk questions pay the full price — the $0.014 vs $0.002 gap is the largest cost lever in the system).

## Decision

We will adopt **Option A — tiered hosted**: Atlas-70B as the primary model for standard and high-risk queries, Atlas-8B for low-risk queries, and Meridian-72B self-hosted as the equivalent deployment for tenants that require HR-4. All models sit behind the answer worker's single generate interface; every answer records model and prompt version in the audit store (HR-8).

Rationale: Atlas-70B is the best-scoring model that passes every hard requirement and both evaluation gates; the tier split is the single largest cost lever (SR-3) without sacrificing the private-deployment requirement. What would reverse this: faithfulness on the golden set drops below 0.90 in CI for two consecutive runs, or a provider change invalidates HR-1 — then Stratus-Large (0.92) is the fallback primary.

### Exemplar flow (synthetic data)

A Geneva adviser's question — *"Which documents must a private client sign for a discretionary mandate?"* — arrives at the answer worker already redacted, risk-classified as standard, and carrying its ranked passages and citation anchors.

1. The answer worker routes the call to **Atlas-70B** (standard-risk tier) and streams. First token at 0.8 s.
2. Tokens arrive at the browser as they are generated; citations render inline.
3. The audit store records: question ID, model `atlas-70b@v3`, prompt version `ctx-v12`, sources, tokens, cost $0.013.

A low-risk question — *"What is the deadline for submitting KYC documents?"* — takes the same call but routes to **Atlas-8B** ($0.002, first token 0.3 s).

## Diagram

Source drawing: [step3_lvl2_v10_retrieve-generate-stream.drawio](../architecture/c4/step3_lvl2_v10_retrieve-generate-stream.drawio) (Draft — to be confirmed via `/create-c4`). The mermaid below shows only the generation segment this decision covers:

```mermaid
flowchart TD
    subgraph UI["Web app UI"]
        BROWSER["Browser<br/>streamed answer + citations"]
    end
    subgraph BE["Backend"]
        AW["Answer worker<br/>[worker]<br/>tier routing · final audit"]
        EDGE["Edge streaming service<br/>[service]"]
    end
    subgraph EXT["External systems"]
        ATLAS70["Atlas-70B<br/>primary (hosted)"]
        ATLAS8["Atlas-8B<br/>low-risk (hosted)"]
        MERIDIAN["Meridian-72B<br/>private tenants (self-hosted)"]
    end
    AW -->|"1. [https] generate (streaming)"| ATLAS70
    AW -->|"1b. [https] low-risk"| ATLAS8
    AW -.->|"1c. [https] NFR-04 tenants"| MERIDIAN
    ATLAS70 -.->|"2. [SSE] token stream"| EDGE
    ATLAS8 -.->|"2. [SSE] token stream"| EDGE
    MERIDIAN -.->|"2. [SSE] token stream"| EDGE
    EDGE -.->|"3. [SSE] answer + inline citations"| BROWSER
```

## Well-architected assessment

| Pillar | Impact | Evidence and mitigation |
| --- | --- | --- |
| Operational excellence | positive | One generate interface in the answer worker; model switches are prompt-level changes gated by CI; provider outage runbook degrades to the secondary tier |
| Security | neutral | PII redacted before every call (HR-3); hosted calls leave the boundary, so the private path (Meridian-72B) exists for tenants that forbid it |
| Reliability | positive | Two hosted tiers plus retrieval-only degradation (NFR-02); TTFT headroom (0.9 s vs 3 s budget) absorbs retries |
| Performance efficiency | positive | Tiering sends low-risk traffic to a 0.4 s model; 128k context avoids chunk-truncation penalties (HR-7) |
| Cost optimization | positive | Median cost $0.009 blended vs $0.014 single-model; the cheap tier is the largest cost lever (SR-3) |
| Sustainability | neutral | Hosted inference offloads GPU utilization to the provider; self-hosted tenants bear idle-capacity cost — recorded per platform in Level 3 |

## Simplification check

- Removed: self-built model router — tier routing is a configuration table in the answer worker, not a new service.
- Removed: fine-tuning of an in-house model (deferred; reconsidered if faithfulness falls below gate).
- Simplest viable option: Option C was simplest but fails HR-4/HR-6; Option A adds only the risk-classification flag the decision already assumes.

## Consequences

- **Positive:** best-scoring model behind one interface; low-risk tier cuts median cost ~36%; private deployment requirement satisfied; model version auditable per answer.
- **Negative:** two hosted providers to manage; the risk classifier becomes a quality-critical component with its own evaluation; hosted inference means the default path sends data to a third party (mitigated by redaction, HR-3).
- **Follow-ups:** benchmark re-run monthly in CI (owner: evaluation harness); risk-tier classifier accuracy tracked in step 4 (owner: online evaluation); Stratus-Large kept warm as fallback primary.
- **Local realisation:** see ADR-0023 (local prototype profile). This decision is unchanged.

## Neglected

- Multilingual answer generation — the system answers in English only (SR-4, single-language corpus).
- Per-tenant model choice — tenants pick the deployment mode (hosted vs self-hosted), not the model.
- In-house fine-tuning and model distillation — deferred until the golden set shows a persistent quality gap.
- GPU fleet operation for the default path — only NFR-04 tenants run self-hosted inference.
