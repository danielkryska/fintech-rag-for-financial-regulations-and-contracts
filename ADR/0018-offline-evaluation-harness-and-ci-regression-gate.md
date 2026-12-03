# 0018. Offline evaluation harness and CI regression gate

- **Status:** Accepted
- **Date:** 2026-11-29
- **Deciders:** Team Lead, Architect, Development Team
- **Contributor:** Daniel Kryska
- **Scope:** Cross-cutting
- **Related:** ADR-0001, ADR-0009, ADR-0010, ADR-0014, EVAL-01, EVAL-02, EVAL-03, EVAL-04

## Context

Every prompt change, retrieval tweak, or model swap can silently degrade answer quality. The only defense is measuring quality on a fixed set of questions, on every change, and blocking the change when quality falls. The decision is **how offline evaluation runs: the golden set, the metrics, and the gate that stops regressions from reaching users**.

It is decided now because the gate must exist before the first prompt change — afterwards, regressions ship for free.

## Hard requirements

| ID | Requirement (as it constrains this decision) |
| --- | --- |
| HR-1 | EVAL-04 — evaluation runs in CI on every prompt, retrieval, or model change |
| HR-2 | EVAL-01 to EVAL-03 — faithfulness ≥ 0.90, answer relevancy ≥ 0.85, context precision ≥ 0.80 on the 100-question golden set |
| HR-3 | A failing run blocks the change — the gate is blocking, not advisory |
| HR-4 | A nightly full run covers the whole golden set; CI runs may sample it for speed |
| HR-5 | Every run records the ablation context: model, prompt, retrieval, and rerank versions |

## Soft requirements

| ID | Requirement |
| --- | --- |
| SR-1 | CI sampling keeps the gate under 15 minutes |
| SR-2 | The golden set grows from production feedback without human re-writing |

## Options considered

&#9989; = satisfies, &#10060; = fails.

| Title | HR-1 CI on changes | HR-2 triad gates | HR-3 blocking | HR-4 nightly full run | HR-5 ablation record |
| --- | --- | --- | --- | --- | --- |
| A — blocking CI gate + nightly full run | &#9989; triggered on diff | &#9989; three thresholds | &#9989; merge blocked | &#9989; scheduled | &#9989; versioned manifest |
| B — advisory CI report | &#9989; triggered on diff | &#9989; three thresholds | &#10060; report only | &#9989; scheduled | &#9989; versioned manifest |
| C — manual evaluation runs | &#10060; ad hoc | &#9989; same metrics | &#10060; no gate at all | &#10060; ad hoc | &#10060; ad hoc notes |

### Option A — blocking CI gate with a nightly full run

A CI step runs the sampled golden set on every prompt, retrieval, or model change; any triad metric below threshold blocks the merge. A nightly job runs the full 100 questions and publishes the trend. Pros: regressions never reach users (HR-3); the trend feed drives step-4 dashboards. Cons: CI runtime and evaluation compute to budget (SR-1 keeps it under 15 minutes by sampling). Failure mode: flaky judge → a rerun policy with a stability window before blocking, never a skipped gate.

### Option B — advisory CI report

The same runs, but the report is informational. Pros: no merge friction. Cons: a red report without a block is a suggestion — regressions ship anyway (HR-3 fails).

### Option C — manual runs

Evaluation happens when someone remembers. Pros: zero automation. Cons: no gate, no trend, no reproducibility (HR-1/HR-3/HR-4/HR-5 fail).

## Decision

We will adopt **Option A — blocking CI gate with a nightly full run**: sampled evaluation in CI blocks every prompt, retrieval, or model change on the triad thresholds; the nightly full run publishes the trend; every run records its ablation manifest. Reversal: if CI sampling proves unstable against the nightly numbers, the gate switches to full-set runs before it ever becomes advisory.

### Exemplar flow (synthetic data)

A prompt change lands in a branch: the CI gate samples 30 golden questions, faithfulness drops from 0.94 to 0.88 — below the 0.90 threshold. The merge is blocked; the ablation manifest shows the prompt diff; the author reverts the instruction change; the gate passes at 0.93. The nightly run confirms 0.93 on the full set and extends the trend chart.

## Diagram

The evaluation gate in the change pipeline:

```mermaid
flowchart TD
    subgraph CI["CI pipeline"]
        CHANGE["Prompt / retrieval / model change"]
        SAMPLE["Sampled evaluation<br/>30 questions"]
        GATE{"triad thresholds met?"}
        MERGE["Merge allowed"]
        BLOCK["Merge blocked<br/>ablation manifest"]
    end
    subgraph NIGHT["Nightly"]
        FULL["Full run — 100 questions"]
        TREND["Trend dashboard"]
    end
    CHANGE --> SAMPLE
    SAMPLE --> GATE
    GATE -->|"yes"| MERGE
    GATE -->|"no"| BLOCK
    FULL --> TREND
```

## Well-architected assessment

| Pillar | Impact | Evidence and mitigation |
| --- | --- | --- |
| Operational excellence | positive | One gate with one failure mode; every run versioned and diffable |
| Security | neutral | Golden-set content is synthetic; no production data in evaluation |
| Reliability | positive | Blocking gate prevents the most common silent failure — quality regression |
| Performance efficiency | positive | Sampling keeps CI under 15 minutes (SR-1) |
| Cost optimization | positive | Sampled CI vs full nightly balances gate speed against compute cost |
| Sustainability | neutral | Nightly compute is budgeted and off-peak |

## Simplification check

- Removed: advisory-only reporting, manual runs, per-team gates.
- Simplest viable option: Option A is the simplest design that actually blocks regressions (HR-3).

## Consequences

- **Positive:** regressions are stopped before users; a quality trend exists from day one; ablations are reproducible.
- **Negative:** CI runtime and evaluation compute; flaky-judge rerun policy to maintain.
- **Follow-ups:** golden-set growth from feedback (owner: online evaluation ADR-0019); judge-model calibration (owner: this harness).
- **Local realisation:** see ADR-0023 (local prototype profile). This decision is unchanged.

## Neglected

- Continuous evaluation in production traffic — that is the online evaluation ADR-0019.
- Per-tenant golden sets — one synthetic set until a tenant provides one.
