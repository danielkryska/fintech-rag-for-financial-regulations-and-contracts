# 0001. LLM hosting and selection for answer generation

- **Status:** Proposed
- **Date:** 2026-11-29
- **Deciders:** to be named at acceptance
- **Scope:** Cross-cutting
- **Related:** reranker selection (candidate ADR), FR-05, FR-06, FR-07, NFR-01, NFR-02, NFR-03, NFR-04, NFR-06, NFR-07, NFR-08, EVAL-01, EVAL-02

## Context

Employees of the bank and the insurance group — advisers in Geneva and Zürich, records administrators, and compliance officers — work with tens of thousands of policy PDFs, scanned contracts, and regulatory circulars. An adviser asks a question in natural language ("which documents must a private client sign for a discretionary mandate?") and must receive a **grounded answer with inline citations** to the source passages, because every claim has to be verifiable before it is acted on. The answer must arrive as a **stream** (first token within 3 seconds at P95, never a blocking dump), and every answer must be **reconstructable afterwards** — the compliance officer audits sources, requester, and the exact model and prompt versions that produced it.

In the system, the question flows through the step-3 path the C4 Level 2 drawing shows: web app → API gateway (JWT, rate limit) → BFF (limits, quota, roles, intake audit) → query preparation (PII redaction, risk classification) → retrieve & rerank → context builder → answer worker → model call → PII re-hydration → edge streaming service → browser over SSE. The answer worker is the single place that calls the generative model, which makes it the single integration point for whichever model and hosting this ADR chooses.

This ADR decides **which models serve answer generation and how they are hosted**. It is created now because the choice determines the quality ceiling (EVAL-01/02), the largest single cost line (NFR-07), the private-deployment story (NFR-04), and the fallback behavior when things break — everything downstream (prompts, guardrails, cost accounting, evaluation) builds on top of it.

## Hard requirements

Non-negotiable; the decision must satisfy every one. Derived from [REQUIREMENTS.md](../REQUIREMENTS.md).

| ID | Requirement |
| --- | --- |
| HR-1 | NFR-01 — P95 time-to-first-token ≤ 3 s, with streaming; no blocking dumps |
| HR-2 | FR-05 — grounded answers with inline citations to source passages |
| HR-3 | FR-06 — explicit "confidence: insufficient context" response instead of a plausible guess |
| HR-4 | NFR-03 — PII is redacted before every model call; no personal data leaves the boundary |
| HR-5 | NFR-04 — the design supports private or locally hosted models where data may not leave the institution |
| HR-6 | NFR-06 — the model must support instruction hierarchy and output filtering (prompt-injection defenses) |
| HR-7 | NFR-07 — cheaper models serve low-risk queries; per-query token accounting |
| HR-8 | NFR-08 — context budgets enforced end to end; the model accepts the assembled context without truncating citations |
| HR-9 | FR-07 — model and prompt version are logged with every answer |

## Soft requirements

Desirable, tradeable, evaluated in the benchmark below.

| ID | Requirement |
| --- | --- |
| SR-1 | EVAL-01 — faithfulness ≥ 0.90 on the 100-question golden set |
| SR-2 | EVAL-02 — answer relevancy ≥ 0.85 on the golden set |
| SR-3 | Median cost per answer ≤ $0.02 (unit economics target) |
| SR-4 | Output language: English only, matching the single-language corpus decision (candidate: embedding ADR) |

## Model benchmark (synthetic run)

Evaluation runs executed 2026-11-28 on the **synthetic 100-question golden set** (RAG triad metrics per EVAL-01 to EVAL-03), each model behind the same answer-worker prompt and retrieval configuration. All model names and scores are synthetic showcase data.

| Model | Deployment | Faithfulness (≥ 0.90) | Answer relevancy (≥ 0.85) | Context precision (≥ 0.80) | P95 TTFT | Median cost / answer |
| --- | --- | --- | --- | --- | --- | --- |
| Atlas-70B | hosted API, streaming | **0.94** ✓ | 0.89 ✓ | 0.86 ✓ | 0.9 s | $0.014 |
| Stratus-Large | hosted API, streaming | 0.92 ✓ | 0.87 ✓ | 0.85 ✓ | 1.0 s | $0.012 |
| Meridian-72B | self-hosted, 2× GPU nodes | 0.91 ✓ | 0.86 ✓ | 0.84 ✓ | 1.6 s | $0.011 (at 40% GPU utilization) |
| Atlas-8B | hosted API, streaming | 0.87 ✗ | 0.81 ✗ | 0.80 ~ | 0.4 s | $0.002 |

Atlas-8B fails SR-1/SR-2 and is therefore **not eligible as the primary model**; it stays in the running only for the low-risk tier (HR-7). Atlas-70B is the best-scoring model that passes every gate.

## Options considered

Each option is scored against the hard requirements. ✓ = satisfies, ✗ = fails, ~ = partial (details in the option text).

| Hard requirement | A — tiered hosted (Atlas-70B primary + Atlas-8B low-risk) | B — self-hosted only (Meridian-72B) | C — single hosted model (Atlas-70B only) |
| --- | --- | --- | --- |
| HR-1 TTFT ≤ 3 s | ✓ (0.9 s primary, 0.4 s low-risk) | ~ (1.6 s, GPU queue can push P95 over budget) | ✓ (0.9 s) |
| HR-2 grounded citations | ✓ (0.94 faithfulness) | ✓ (0.91) | ✓ |
| HR-3 insufficient-context | ✓ (calibrated instruction hierarchy) | ✓ | ✓ |
| HR-4 PII redacted pre-call | ✓ (redaction upstream, model never sees PII) | ✓ | ✓ |
| HR-5 private deployment possible | ~ (hosted default; private tenants get option B path) | ✓ | ✗ (no private path at all) |
| HR-6 instruction hierarchy | ✓ (0.94 + strong adherence) | ~ (72B adheres weaker) | ✓ |
| HR-7 cheap model for low-risk | ✓ (Atlas-8B, $0.002) | ✗ (one model for everything) | ✗ |
| HR-8 context budgets | ✓ (128k context) | ✓ | ✓ |
| HR-9 version logged | ✓ | ✓ | ✓ |

### Option A — tiered hosted: Atlas-70B primary, Atlas-8B for low-risk, self-hosted escape hatch

One primary hosted model behind the answer worker; query preparation classifies risk and routes low-risk questions to the cheap model; the Meridian-72B self-hosted deployment serves tenants that require NFR-04. Pros: best scores, lowest median cost, keeps the private path. Cons: two hosted contracts to manage; tiering needs a risk classifier and its own evaluation. Lock-in: none at the C4 level — the answer worker hides the provider behind one interface; switching means a prompt-level regression run. Failure modes: provider outage → fallback to the secondary tier in retrieval-only mode; region failover recorded in the Level 3 drawings.

### Option B — self-hosted only (Meridian-72B)

One self-hosted model for every query. Pros: strongest residency story, no per-token invoice, full control. Cons: GPU fleet to operate and patch, capacity planning at 10× load, P95 risk under queue pressure (HR-1 ~), no cheap tier (HR-7 ✗), idle capacity cost when traffic is low. The showcase would demonstrate private-deployment depth but at a materially higher operational burden.

### Option C — single hosted model (Atlas-70B only)

One hosted model, no tiering. Pros: simplest possible. Cons: HR-5 ✗ (no private path) and HR-7 ✗ (low-risk questions pay the full price — the $0.014 vs $0.002 gap is the largest cost lever in the system).

## Decision

We will adopt **Option A — tiered hosted**: Atlas-70B as the primary model for standard and high-risk queries, Atlas-8B for low-risk queries classified at query preparation, and Meridian-72B self-hosted as the equivalent deployment for tenants that require NFR-04. All models sit behind the answer worker's single generate interface; every answer records model and prompt version in the audit store (FR-07).

Rationale: Atlas-70B is the best-scoring model that passes every hard requirement and both evaluation gates; the tier split is the single largest cost lever (SR-3) without sacrificing the private-deployment requirement. What would reverse this: faithfulness on the golden set drops below 0.90 in CI for two consecutive runs, or a provider change invalidates HR-1 — then Stratus-Large (0.92) is the fallback primary.

### Exemplar flow (synthetic data)

A Geneva adviser asks: *"Which documents must a private client sign for a discretionary mandate?"* (12 tokens).

1. Query preparation redacts names, classifies the question **standard-risk**, resolves the adviser's entitlements.
2. Retrieve & rerank returns the top-8 passages from the policy corpus, ACL-filtered to the Geneva private-banking scope.
3. Context builder assembles a 6,000-token prompt: instruction hierarchy, passages with citation anchors, and the insufficient-context instruction.
4. The answer worker routes to **Atlas-70B** (standard-risk tier) and streams. First token at 0.8 s.
5. Tokens flow: answer worker → PII re-hydration → edge streaming service → browser over SSE; citations render inline.
6. The audit store records: question ID, model `atlas-70b@v3`, prompt version `ctx-v12`, sources, tokens, cost $0.013.

A low-risk question — *"What is the deadline for submitting KYC documents?"* — takes the same path but step 4 routes to **Atlas-8B** ($0.002, first token 0.3 s).

## Diagram

Source drawing: [step3_lvl2_v7_retrieve-generate-stream.drawio](../c4-architecture/step3_lvl2_v7_retrieve-generate-stream.drawio) (Draft — to be confirmed via `/create-c4`). The mermaid below shows only the generation segment this decision covers (C4 Level 2 slice, part of the whole):

```mermaid
flowchart TD
    subgraph UI["Web app UI"]
        BROWSER["Browser<br/>employee question, streamed answer"]
    end
    subgraph BE["Backend"]
        QPREP["Query preparation<br/>[service]<br/>PII redaction · risk tier · entitlements"]
        RETR["Retrieve &amp; rerank<br/>[service]<br/>top-N passages + citations"]
        CTX["Context builder<br/>[service]<br/>prompt + budget + citation anchors"]
        AW["Answer worker<br/>[worker]<br/>tier routing · final audit"]
        EDGE["Edge streaming service<br/>[service]<br/>JWT check · quota check"]
    end
    subgraph EXT["External systems"]
        ATLAS70["Atlas-70B<br/>primary (hosted)"]
        ATLAS8["Atlas-8B<br/>low-risk (hosted)"]
        MERIDIAN["Meridian-72B<br/>private tenants (self-hosted)"]
    end
    BROWSER -->|"1. [http] submit question"| QPREP
    QPREP -->|"2. [http] candidate chunks"| RETR
    RETR -->|"3. [http] ranked passages + citations"| CTX
    CTX -->|"4. [queue message] prompt job"| AW
    AW -->|"5a. [https] standard/high-risk, streaming"| ATLAS70
    AW -->|"5b. [https] low-risk"| ATLAS8
    AW -.->|"5c. [https] NFR-04 tenants"| MERIDIAN
    ATLAS70 -.->|"6. [SSE] token stream"| EDGE
    ATLAS8 -.->|"6. [SSE] token stream"| EDGE
    MERIDIAN -.->|"6. [SSE] token stream"| EDGE
    EDGE -.->|"7. [SSE] answer + inline citations"| BROWSER
```

## Well-architected assessment

| Pillar | Impact | Evidence and mitigation |
| --- | --- | --- |
| Operational excellence | positive | One generate interface in the answer worker; model switches are prompt-level changes gated by CI; provider outage runbook degrades to the secondary tier |
| Security | neutral | PII redacted before every call (HR-4); hosted calls leave the boundary, so the private path (Meridian-72B) exists for tenants that forbid it |
| Reliability | positive | Two hosted tiers plus retrieval-only degradation (NFR-02); TTFT headroom (0.9 s vs 3 s budget) absorbs retries |
| Performance efficiency | positive | Tiering sends low-risk traffic to a 0.4 s model; 128k context avoids chunk-truncation penalties (HR-8) |
| Cost optimization | positive | Median cost $0.009 blended vs $0.014 single-model; the cheap tier is the largest cost lever (SR-3) |
| Sustainability | neutral | Hosted inference offloads GPU utilization to the provider; self-hosted tenants bear idle-capacity cost — recorded per platform in Level 3 |

## Simplification check

- Removed: self-built model router — tier routing is a configuration table in the answer worker, not a new service.
- Removed: fine-tuning of an in-house model (deferred; reconsidered if faithfulness falls below gate).
- Simplest viable option: Option C was simplest but fails HR-5/HR-7; Option A adds only the risk-classification flag the step-3 drawing already assumes.

## Consequences

- **Positive:** best-scoring model behind one interface; low-risk tier cuts median cost ~36%; private deployment requirement satisfied; model version auditable per answer.
- **Negative:** two hosted providers to manage; the risk classifier becomes a quality-critical component with its own evaluation; hosted inference means the default path sends data to a third party (mitigated by redaction, HR-4).
- **Follow-ups:** benchmark re-run monthly in CI (owner: evaluation harness); risk-tier classifier accuracy tracked in step 4 (owner: online evaluation); Stratus-Large kept warm as fallback primary.

## Neglected

- Multilingual answer generation — the system answers in English only (SR-4, single-language corpus).
- Per-tenant model choice — tenants pick the deployment mode (hosted vs self-hosted), not the model.
- In-house fine-tuning and model distillation — deferred until the golden set shows a persistent quality gap.
- GPU fleet operation for the default path — only NFR-04 tenants run self-hosted inference.
