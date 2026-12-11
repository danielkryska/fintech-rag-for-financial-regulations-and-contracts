# 0001. LLM hosting and selection for answer generation

- **Status:** Accepted
- **Date:** 2026-11-29
- **Deciders:** Team Lead, Architect, Development Team
- **Contributor:** Daniel Kryska
- **Scope:** Cross-cutting
- **Related:** ADR-0014, ADR-0022, FR-05, FR-06, FR-07, NFR-01, NFR-02, NFR-03, NFR-04, NFR-06, NFR-07, NFR-08, EVAL-01, EVAL-02

> Revised 2026-12 (v1 plan, item A1): the invented models are replaced by the recorded target — one OpenAI-standard chat-completions client against the approved DeepSeek endpoint in the full-system target (`LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`), with the local profile using Ollama through the same client; the benchmark results become target columns; the evaluation judge is a different model family.

## Context

Employees ask questions in natural language and need answers they can verify and act on: grounded in source passages, with inline citations, delivered as a stream, and reconstructable afterwards for compliance. Answer generation is performed by a generative model, and the choice of **model and hosting** settles three things everything downstream builds on: the quality ceiling, the largest cost line, and whether the system can run fully private.

This ADR resolves that choice. It is decided now — before prompts, guardrails, tiering logic, and evaluation are built — because the model identity is carried by the prompt and evaluation contracts, and because access to the LLM endpoints is the documented internet-egress exception in the production network. The problem is scoped to answer generation only: which model serves standard and low-risk questions, how it is reached, and what happens when it cannot answer.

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

Desirable and tradeable; evaluated against the target columns below.

| ID | Requirement |
| --- | --- |
| SR-1 | EVAL-01 — faithfulness ≥ 0.90 on the 100-question golden set |
| SR-2 | EVAL-02 — answer relevancy ≥ 0.85 on the golden set |
| SR-3 | Median cost per answer ≤ $0.02 |
| SR-4 | Output language: English only, matching the single-language corpus decision (ADR-0009) |

## Benchmark methodology (synthetic)

How the run is made:

- **Golden set:** 100 synthetic questions written by domain reviewers over 500 synthetic policy and contract documents; every question carries reference passages and an expected answer.
- **Identical pipeline per tier:** the same endpoint, client, retrieval results, prompt template (instruction hierarchy + citation anchors + insufficient-context instruction), and context budget — only the model id in the routing table differs.
- **Metrics:** faithfulness, answer relevancy, and context precision per the RAG triad (EVAL-01 to EVAL-03), graded by a judge model of a different family against the reference passages; P95 time-to-first-token measured with streaming enabled; cost per answer computed from token counts × list price (an in-boundary deployment's cost = amortized GPU cost at 40% utilization).
- All model names, scores, prices, and documents in this ADR are synthetic showcase data.

## Benchmark targets (synthetic)

The benchmark is a **target profile**, not a set of measured results: the approved DeepSeek model ids and their scores are confirmed by the C7 evaluation run once the endpoint credentials exist. These columns are the gates the configured deployment must meet; until they are measured, the v1 pipeline is exercised against the local profile, whose numbers validate the method and are not production quality results (ADR-0023).

| Tier | Deployment | Faithfulness (target ≥ 0.90) | Answer relevancy (target ≥ 0.85) | Context precision (target ≥ 0.80) | P95 TTFT (target ≤ 3 s) | Median cost (target ≤ $0.02) |
| --- | --- | --- | --- | --- | --- | --- |
| Primary — standard and high-risk | Approved DeepSeek endpoint, standard-tier model id | gate to pass at acceptance | gate to pass at acceptance | gate to pass at acceptance | gate to pass at acceptance | gate to pass at acceptance |
| Low-risk | Same endpoint and client, low-tier model id from the routing table (ADR-0022) | measured on the low-risk slice | measured on the low-risk slice | measured on the low-risk slice | gate to pass at acceptance | below the primary tier |

The evaluation judge (C7) calls a model of a different family through the same OpenAI-standard protocol, so a model's family does not grade itself. The endpoint is an approved, fixed choice; the open question the benchmark answers is whether the configured model meets the gates, not which vendor to buy. The client keeps a different model family swappable by configuration if a gate fails.

## Options considered

Checks against the hard requirements: &#9989; = satisfies, &#10060; = fails. Each cell carries the minimal reason.

| Title | HR-1 ≤ 3 s stream | HR-2 cited or insufficient | HR-3 PII-free calls | HR-4 private path | HR-5 instruction hierarchy | HR-6 cheap tier | HR-7 context budget | HR-8 version logged |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A — one OpenAI-standard client, approved DeepSeek endpoint, tiered model ids | &#9989; streaming chat completions | &#9989; structured output validated against citations | &#9989; redaction upstream | &#9989; same client against an in-boundary endpoint | &#9989; instruction hierarchy in the prompt | &#9989; low-tier model id | &#9989; context assembled to budget | &#9989; per answer |
| B — self-hosted only: one in-boundary large model | &#10060; 1.6 s + queue risk | &#9989; cited output validated | &#9989; nothing leaves | &#9989; by definition | &#10060; weaker adherence | &#10060; one model, one price | &#9989; context assembled to budget | &#9989; per answer |
| C — single model, hosted only, no tier split | &#9989; streaming | &#9989; cited output validated | &#9989; redaction upstream | &#10060; no in-boundary path | &#9989; instruction hierarchy | &#10060; full price always | &#9989; context assembled to budget | &#9989; per answer |

### Option A — one OpenAI-standard client: approved DeepSeek endpoint, tiered model ids, in-boundary escape hatch

One chat-completions client speaks a single OpenAI-standard protocol. In the full-system target it points at the approved DeepSeek endpoint (`LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`); the routing table picks the standard-tier or low-tier model id (ADR-0022). Tenants that require HR-4 point the same client at an in-boundary OpenAI-compatible deployment. Pros: one protocol and one client for every profile and target; the model choice is configuration; best target scores; the tier split keeps the cost lever; the private path is the same contract. Cons: the endpoint is a single dependency and part of the documented LLM API egress exception; tiering needs the risk classifier and its own evaluation. Lock-in: none at the client boundary — switching model family means changing configuration and running the prompt-level regression gate. Failure modes: endpoint outage → retrieval-only degradation; a failed gate → the routing table selects a different model id on the same protocol.

### Option B — self-hosted only (one in-boundary large model)

One self-hosted model for every query. Pros: strongest residency, no per-token invoice, full control. Cons: GPU fleet to operate and patch, capacity planning at 10× load, P95 risk under queue pressure (HR-1), no cheap tier (HR-6), idle capacity cost when traffic is low. The showcase would demonstrate private-deployment depth but at a materially higher operational burden.

### Option C — single model, hosted only, no tier split

One hosted model, no tiering and no in-boundary path. Pros: simplest possible. Cons: HR-4 fails, and HR-6 fails — low-risk questions pay the full price, the largest cost lever in the system.

## Decision

We will adopt **Option A — one OpenAI-standard chat-completions client against the approved DeepSeek endpoint**, configured by `LLM_BASE_URL`, `LLM_API_KEY`, and `LLM_MODEL`. The standard-tier model serves standard and high-risk questions; the low-tier model id selected by the ADR-0022 routing table serves low-risk questions through the same client. Tenants that require NFR-04 point the same client at an in-boundary OpenAI-compatible deployment. No provider-specific SDK or hosting integration is part of the answer path: the client speaks the OpenAI-standard protocol against whichever OpenAI-compatible endpoint the profile configures. Every answer records the model id and prompt version in the audit store (HR-8). The evaluation judge (C7) is a model of a different family, reached through the same protocol.

Rationale: one client contract makes the model choice configuration rather than code, keeps both profiles on the same path (ADR-0023), satisfies the private-deployment requirement with the same contract, and preserves the tier split, the single largest cost lever (SR-3). What would reverse this: faithfulness on the golden set drops below 0.90 in CI for two consecutive runs, or the approved endpoint invalidates HR-1 — then the routing table selects a different model family behind the same client, with a prompt-level regression run.

### Exemplar flow (synthetic data)

A Geneva adviser's question — *"Which documents must a private client sign for a discretionary mandate?"* — arrives at the answer worker already redacted, risk-classified as standard (ADR-0022), and carrying its ranked passages and citation anchors.

1. The answer worker routes the call to the configured standard-tier model through the OpenAI-standard client and streams. The first token arrives within the 3 s budget.
2. Tokens arrive at the browser as they are generated; citations render inline.
3. The audit store records: question ID, model id and prompt version, sources, tokens, and cost (HR-8).

A low-risk question — *"What is the deadline for submitting KYC documents?"* — takes the same call through the same client, with the model id the routing table selected for the low tier.

## Diagram

Source drawing: [step3_lvl2_v10_retrieve-generate-stream.drawio](../architecture/c4/step3_lvl2_v10_retrieve-generate-stream.drawio) (Confirmed). The mermaid below shows only the generation segment this decision covers:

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
        LLM["Approved DeepSeek endpoint<br/>OpenAI-standard chat completions"]
        PRIVATE["In-boundary OpenAI-compatible deployment<br/>NFR-04 tenants"]
    end
    AW -->|"1. [https] generate (streaming), standard or low-tier model"| LLM
    AW -.->|"1b. [https] private deployment, same client"| PRIVATE
    LLM -.->|"2. [SSE] token stream"| EDGE
    PRIVATE -.->|"2. [SSE] token stream"| EDGE
    EDGE -.->|"3. [SSE] answer + inline citations"| BROWSER
```

## Well-architected assessment

| Pillar | Impact | Evidence and mitigation |
| --- | --- | --- |
| Operational excellence | positive | One client contract for every profile; the endpoint differs by profile; a model change is configuration plus a CI regression run, not a code change; the LLM egress path has one owner and one runbook |
| Security | neutral | PII redacted before every call (HR-3); the answer and judge endpoints are reached only through the dedicated egress proxy, the documented LLM API egress exception; NFR-04 tenants use an in-boundary endpoint through the same client |
| Reliability | positive | Streaming keeps TTFT headroom (target 3 s); an endpoint outage degrades to retrieval-only (NFR-02); a model id can be switched in the routing table without redeploying code |
| Performance efficiency | positive | The tier split sends low-risk traffic to the smaller model; streaming chat completions; context assembled to the budget (HR-7) |
| Cost optimization | positive | The tier split is the largest cost lever (SR-3); per-query token accounting (NFR-07); prices are confirmed against the target columns once the endpoint is configured |
| Sustainability | neutral | Hosted inference offloads GPU utilization to the endpoint operator; an in-boundary deployment bears idle-capacity cost — recorded per platform in Level 3 |

## Simplification check

- Components removed, merged, or deferred: provider-specific SDKs and self-hosted model fleets are removed; one OpenAI-standard client and protocol remain. The vendor benchmark of invented models is replaced by target columns for the approved endpoint.
- Simplest viable option considered: Option C (one model) is simplest but fails HR-4 and HR-6.
- Why the chosen option is no more complex than necessary: Option A adds only the routing-table row ADR-0022 already assumes and the second model id it needs; both are configuration in the existing client.

## Consequences

- **Positive:** one client contract across the local profile and the full-system target; the model choice is configuration, not code; the low-risk tier keeps the cost lever; the private deployment path uses the same client.
- **Negative:** the approved endpoint is a single dependency and part of the documented LLM API egress exception; the risk classifier becomes a quality-critical component with its own evaluation; production model identity, quality, and prices are not measured until C7 has endpoint credentials.
- **Follow-ups:** **Major, owner: evaluation harness** — C7 measures the target columns and records the judge model; **Minor, owner: platform** — the evaluation runbook's production model-id placeholders are filled when the endpoint is configured; **Minor, owner: platform** — an in-boundary deployment is exercised only by the local profile in v1; **Minor, owner: evaluation harness** — monthly benchmark re-run in CI; **Minor, owner: online evaluation** — risk-tier classifier accuracy tracked in step 4.
- **Local realisation:** see ADR-0023 (local prototype profile). This decision is unchanged.

## Neglected

- Multilingual answer generation — the system answers in English only (SR-4, single-language corpus).
- Per-tenant model choice — tenants pick the deployment mode (approved endpoint vs in-boundary), not the model.
- In-house fine-tuning and model distillation — deferred until the golden set shows a persistent quality gap.
- GPU fleet operation for the default path — only NFR-04 tenants run an in-boundary deployment.
