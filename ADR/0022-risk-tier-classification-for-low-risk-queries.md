# 0022. Risk-tier classification for low-risk queries

- **Status:** Proposed
- **Date:** 2026-11-29
- **Deciders:** Team Lead, Architect, Development Team
- **Contributor:** Daniel Kryska
- **Scope:** Cross-cutting
- **Related:** ADR-0001, ADR-0004, ADR-0005, ADR-0010, ADR-0013, ADR-0014, ADR-0018, ADR-0019, NFR-07, EVAL-01, EVAL-05

> Revised 2026-12 (v1 plan, item A17): v1 implements the two-stage classification — stage-1 rules with the small classifier, and the stage-2 evidence check; `docClass` (general, regulated, client) is added to the document record, chunk metadata, and the OpenSearch index; model references follow the ADR-0001 tiers. Status stays Proposed until EVAL-05 is measured.

## Context

ADR-0001 routes low-risk questions to the low-tier model and everything else to the primary model. The low tier fails the EVAL-01 gate when used for everything, so it is only safe on questions where a smaller model is enough. ADR-0001 assumes "a risk classifier" but does not say what low-risk means, where the decision is made, or what happens when it is wrong. The decision is **how a question is recognized as low-risk, at which points in the question path, and how a wrong call is caught**.

It is decided now because the tier split is the largest cost lever in the system, and a misrouted question is a quality failure on exactly the answers nobody double-checks.

## Hard requirements

| ID | Requirement (as it constrains this decision) |
| --- | --- |
| HR-1 | NFR-07 — low-risk questions go to the low-tier model (ADR-0001) |
| HR-2 | EVAL-01 — answers on the low tier still meet faithfulness ≥ 0.90 |
| HR-3 | The default is the primary model: uncertainty never routes low |
| HR-4 | NFR-03 — the classifier sees redacted text only and is not an LLM call (no extra cost, no PII exposure) |
| HR-5 | FR-07 — the tier, its reason codes, and the classifier version are in the final audit record |
| HR-6 | A low-tier answer that fails validation or verification is caught before it streams |

## Soft requirements

| ID | Requirement |
| --- | --- |
| SR-1 | Classification adds < 20 ms to the query path |
| SR-2 | At least 30% of questions route low on the production mix |

## Options considered

&#9989; = satisfies, &#10060; = fails.

| Title | HR-1 low tier used | HR-2 quality on low | HR-3 safe default | HR-4 no LLM, redacted | HR-5 audited | HR-6 caught before stream |
| --- | --- | --- | --- | --- | --- | --- |
| A — two-stage: question rules + classifier, then evidence check, with escalation | &#9989; | &#9989; evidence-checked | &#9989; standard unless proven low | &#9989; rules + small model | &#9989; reason codes | &#9989; escalate to the primary model |
| B — question-only classifier | &#9989; | &#10060; blind to what the sources are | &#9989; threshold | &#9989; | &#9989; | &#10060; no second check |
| C — LLM router | &#9989; | &#9989; | &#10060; model-dependent | &#10060; extra LLM call per question | &#9989; | &#10060; |

### Option A — two-stage classification with escalation

**Stage 1, query preparation (provisional tier).** Rules on the redacted question first, then a small self-hosted text classifier model (see *Classifier model* below):

- standard if any of: an entity placeholder in the question; more than one sub-question; a follow-up that depends on an earlier answer; intent is interpretation, obligation, advice, comparison, or calculation ("may we", "must", "should", "compare", "how much"); an injection flag from the input classifier (ADR-0013)
- low candidate if: intent is a definition or the lookup of a fact, deadline, contact, or procedure step; a single short question; classifier confidence above the threshold

**Stage 2, context builder (final tier).** A low candidate stays low only if every selected passage comes from a **general-class** document (class set at upload by the records administrator; default *client*, the most restrictive), no placeholder keys occur in the passages, the top-1 rerank score and margin clear the threshold, and the reranker did not fall back (ADR-0014). Otherwise the question becomes standard.

**Answer worker.** Low → the low-tier model; standard → the primary model. A low answer that fails the output validator or the verify pass is regenerated once on the primary model (escalation, counted), instead of being regenerated on the low-tier model.

**Classifier model.** The classifier is a trained model, not an LLM call and not only rules. It is a small text classifier (an encoder of about 100M parameters, fine-tuned for two labels, *low* and *standard*, with a confidence), self-hosted inside the pinned region.

- **Where it runs.** In-process in the query preparation worker, on CPU, so no separate inference service and no network hop (SR-1: under 20 ms). A separate inference container is only justified if the input classifier of ADR-0013 needs GPU or to scale independently; the decision follows ADR-0013.
- **Input and output.** The redacted question only (HR-4); label plus confidence. Below the threshold, or when the model cannot be loaded, the tier is *standard* (HR-3).
- **Artifact and versions.** The model is a versioned, signed artifact in the *classifier model store* (object store, encrypted, in the pinned region). The worker loads the active version at start and on a new release; rollback switches back to the previous version. The version is written to every audit record (HR-5). All versions are kept because audit records refer to them.
- **Training data.** The expected tier of the golden cases (EVAL-05) plus reviewed production questions: a question that was escalated or misrouted becomes a labelled case once an engineer confirms its tier. Redacted questions only; no personal data enters the training set.
- **Release and retraining.** A candidate version is scored on a held-out part of the golden and regression cases in the CI gate (ADR-0018) and goes live only on a pass. Retraining is due when low-tier precision or the escalation rate leaves its tolerance for two consecutive weeks (the same trigger as the reversal rule below), or when the document classes or question mix change materially.
- **Not decided here.** The base model, the confidence threshold, the size of the labelled set, and whether the input classifier of ADR-0013 shares the model or only the registry. These need a benchmark on the golden set before acceptance.

Pros: the evidence check catches questions that look simple but land in contracts or client records; the safe default is structural. Cons: a document-class attribute must be maintained at ingestion; the classifier needs labelled questions. Failure mode: classifier unavailable or below threshold → the question is standard (cost rises, quality does not drop).

### Option B — question-only classifier

Lower cost to build, but a short question like "What is the notice period?" looks low-risk while its answer may sit in a client contract. HR-2 and HR-6 fail.

### Option C — LLM router

A model call decides the tier. It adds cost and latency to every question to save cost on some, depends on the model obeying, and sends another copy of the question out (HR-3/HR-4 fail).

## Decision

Proposed: **Option A — two-stage classification with escalation**. v1 implements the two-stage classification — stage-1 rules with the small classifier, and the stage-2 evidence check; the status stays Proposed until EVAL-05 is measured. `docClass` (general / regulated / client) is added to the document record, chunk metadata, and the OpenSearch index; golden cases carry an expected tier; evaluation measures low-tier precision, faithfulness per tier, share routed low, and the escalation rate (EVAL-05, proposed). Reversal: if the escalation rate exceeds the agreed tolerance for two consecutive weeks, tighten the stage-1 rules before changing the stage-2 evidence check.

### Exemplar flow (synthetic data)

"What is the deadline for submitting KYC documents?" — stage 1: lookup intent, no entity, single question → low candidate. Stage 2: both passages come from the general-class KYC procedure, top-1 score 0.88, margin 0.21 → low. The low-tier model answers; the audit record holds `tier: low, reasons: [lookup, general-only]`.

"What is the notice period?" — stage 1 → low candidate. Stage 2: the best passage is clause 9.1 of a client contract → standard; the primary model answers.

## Diagram

```mermaid
flowchart TD
    subgraph REPO["Repositories"]
        CLF[("Classifier model store<br/>[object store]<br/>risk-clf@v4")]
    end
    subgraph BE["Backend"]
        PREP["Query preparation<br/>[worker]<br/>provisional tier"]
        CTX["Context builder<br/>[worker]<br/>final tier"]
        AW["Answer worker<br/>[worker]<br/>route + escalate"]
    end
    subgraph EXT["External systems"]
        A8["Low-tier model (ADR-0001)<br/>low"]
        A70["Primary model (ADR-0001)<br/>standard"]
    end
    PREP -->|"[object read] load model version"| CLF
    PREP -->|"[queue] tier candidate + reasons"| CTX
    CTX -->|"[queue] final tier"| AW
    AW -->|"[https] low"| A8
    AW -->|"[https] standard / escalation"| A70
```

## Well-architected assessment

| Pillar | Impact | Evidence |
| --- | --- | --- |
| Operational excellence | positive | The classifier is a versioned, signed artifact with rollback; a candidate version is scored in the ADR-0018 gate before release; retraining triggers on precision or escalation drift. |
| Security | Positive | The classifier reads the redacted question only and is not an LLM call (HR-4); the tier, reason codes, and model version enter the audit record (HR-5); the document class defaults to the most restrictive value. |
| Reliability | Positive | The fail-safe default is standard when the model is unavailable or below threshold (HR-3); the stage-2 evidence check and the one-step escalation catch a bad low call before streaming (HR-6). |
| Performance efficiency | Positive | Classification runs in process on CPU under 20 ms (SR-1); low-tier answers use the low-tier model; no extra inference service or network hop. |
| Cost optimization | Positive | The tier split is the largest cost lever; the target is at least 30% routed low (SR-2); escalation is counted; the rejected LLM router (Option C) adds no per-question call. |
| Sustainability | Positive | The smaller model serves low-risk answers; a separate inference service exists only if ADR-0013 needs GPU or independent scale. |

## Simplification check

- Removed: the LLM router (Option C) and the question-only classifier (Option B); neither meets the quality or safe-default requirements.
- Merged: stage 1 rules and the small classifier into one query-preparation step; stage 2 reuses the document class, rerank score, and margin already produced by retrieval.
- Deferred: the base model, confidence threshold, labelled-set size, and whether ADR-0013 shares the model or only the registry; these are benchmark decisions before acceptance.
- Simplest viable option: two-stage classification with the existing evidence check and a standard fallback. No new service is added.

## Consequences

- **Positive:** the low tier is used only where the evidence supports it; misroutes are caught before streaming; every decision is auditable.
- **Negative:** a document-class field to maintain at upload; a classifier model with its own store, labelled set, benchmark, release gate and retraining routine; escalations cost one extra generation.
- **Follow-ups:** pick the classifier base model and threshold from a benchmark on the golden set (owner: offline evaluation ADR-0018); confirm with ADR-0013 whether the input classifier is a model and shares the registry; thresholds and the low-tier precision tolerance (owner: offline evaluation ADR-0018); per-tier online scoring (owner: ADR-0019); class defaults per document type (owner: records administration).
- **Local realisation:** see ADR-0023 (local prototype profile). This decision is unchanged.

## Neglected

- More than two tiers for routing — "high" is recorded for audit only; it uses the same model as standard.
- Per-tenant tier rules — one rule set until a tenant asks.
