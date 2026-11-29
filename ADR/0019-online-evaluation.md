# 0019. Online evaluation

- **Status:** Accepted
- **Date:** 2026-11-29
- **Deciders:** Team Lead, Architect, Development Team
- **Contributor:** Daniel Kryska
- **Scope:** Cross-cutting
- **Related:** ADR-0017, ADR-0018, FR-08, EVAL-04

## Context

The offline gate (ADR-0018) proves quality on a synthetic set; it cannot see what real users ask or how real answers land. Live quality needs its own signal: a judge scoring a sample of real answers, explicit user feedback, and drift alerts when either moves. The decision is **how online evaluation works and how its results feed the regression set**.

It is decided now because the feedback loop is a requirement (FR-08), and the sampling and judge design determine what the trend alerts in step 4 can claim.

## Hard requirements

| ID | Requirement (as it constrains this decision) |
| --- | --- |
| HR-1 | FR-08 — users mark answers helpful or not helpful; feedback is stored |
| HR-2 | A sampled judge scores a fraction of live answers with the same RAG triad metrics |
| HR-3 | Drift and trend alerts fire when online metrics move outside their control bands |
| HR-4 | Confirmed regressions are promoted into the regression set (ADR-0018) |
| HR-5 | Sampling never exposes one user's answers to another tenant's judge run |

## Soft requirements

| ID | Requirement |
| --- | --- |
| SR-1 | Judging adds no latency to the sampled user's answer (judged asynchronously) |
| SR-2 | Feedback capture adds one click, not a form |

## Options considered

&#9989; = satisfies, &#10060; = fails.

| Title | HR-1 feedback | HR-2 sampled judge | HR-3 drift alerts | HR-4 promotes to set | HR-5 tenant-safe |
| --- | --- | --- | --- | --- | --- |
| A — sampled judge + feedback + promotion | &#9989; inline buttons | &#9989; 5% of answers, async | &#9989; control bands | &#9989; reviewed regressions | &#9989; per-tenant judge runs |
| B — feedback only | &#9989; inline buttons | &#10060; no judge | &#10060; no quality metric | &#9989; manually curated | &#9989; n/a |
| C — judge only, no feedback | &#10060; users unasked | &#9989; 5% sampled | &#9989; control bands | &#9989; reviewed regressions | &#9989; per-tenant runs |

### Option A — sampled judge with user feedback and promotion

5% of live answers are judged asynchronously with the RAG triad; users mark helpful/not helpful inline; control bands on both signals fire drift alerts; confirmed regressions join the regression set after review. Pros: the full loop — measure, detect, promote; HR-1 to HR-5 hold. Cons: judge cost scales with traffic; feedback bias needs watching (angry users click more). Failure mode: judge queue backs up → sampling skips, alerts note the gap — never a latency hit to the user (SR-1).

### Option B — feedback only

Only the helpful/not-helpful buttons. Pros: trivial. Cons: no quality metric on un-clicked answers; drift is invisible until complaints arrive (HR-2/HR-3 fail).

### Option C — judge only

No user feedback. Pros: clean metric. Cons: FR-08 is explicit about user feedback — failing it is not an option (HR-1 fails).

## Decision

We will adopt **Option A — sampled judge with user feedback and promotion**: asynchronous triad judging of a 5% sample, inline helpful/not-helpful feedback, control-band drift alerts, and reviewed promotion of confirmed regressions into the regression set. Reversal: sampling rate adjusts with traffic; the judge/feedback split is the point of this ADR and stays.

### Exemplar flow (synthetic data)

A Zürich adviser's answer lands in the 5% sample. The judge scores it asynchronously: faithfulness 0.91, relevancy 0.88 — inside band. The adviser clicks "not helpful": the feedback store records it with the query ID. A week later the helpfulness ratio drifts to 71% (band floor 85%): the trend alert fires; the offending answer class is reviewed, a regression case joins the regression set, and the offline gate (ADR-0018) now covers it permanently.

## Diagram

The online evaluation loop:

```mermaid
flowchart TD
    subgraph BE["Backend"]
        ANSWERS["Live answers<br/>streaming"]
        SAMPLER["Sampler<br/>5% of answers"]
        JUDGE["Judge<br/>[model endpoint]<br/>RAG triad, async"]
    end
    subgraph REPOS["Repositories"]
        FEED["Feedback store"]
        TREND["Trend metrics"]
    end
    subgraph GATE["Regression pipeline"]
        REVIEW["Review"]
        REGSET["Regression set<br/>ADR-0018"]
    end
    ANSWERS -->|"[http] helpful / not helpful"| FEED
    SAMPLER -->|"[queue message] answer{id}"| JUDGE
    JUDGE -->|"[event] triad scores"| TREND
    TREND -->|"drift alert"| REVIEW
    FEED -->|"feedback ratio"| TREND
    REVIEW -->|"confirmed regression"| REGSET
```

## Well-architected assessment

| Pillar | Impact | Evidence and mitigation |
| --- | --- | --- |
| Operational excellence | positive | One loop: measure, alert, review, promote; sampling gaps are visible |
| Security | positive | Judge runs are tenant-scoped (HR-5); feedback carries IDs, not content |
| Reliability | positive | Async judging never touches user latency (SR-1) |
| Performance efficiency | positive | 5% sampling bounds judge compute |
| Cost optimization | positive | Sampling rate is the cost dial; judge cost scales only with traffic |
| Sustainability | neutral | Judge compute is budgeted and off-peak |

## Simplification check

- Removed: real-time judging, full-traffic scoring, feedback forms.
- Simplest viable option: Option A is the simplest design that satisfies FR-08 and produces drift alerts.

## Consequences

- **Positive:** live quality is measured, drift is detected, and real failures become permanent gate cases.
- **Negative:** judge cost; feedback bias to monitor; a review step between alert and promotion.
- **Follow-ups:** helpfulness-bias correction (owner: this harness); control-band tuning (owner: observability ADR-0017).

## Neglected

- Per-user personalization signals for evaluation — tenant-level trends only.
- Real-time answer scoring — the 5% async sample covers the stated requirements.
