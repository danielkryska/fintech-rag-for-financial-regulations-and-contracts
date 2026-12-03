# Evaluation runbook and report template

How to run the offline evaluation gate and what its report must contain. The gate is
[ADR-0018](../../ADR/0018-offline-evaluation-harness-and-ci-regression-gate.md); its local
realisation is [ADR-0023](../../ADR/0023-local-prototype-profile.md). The local profile runs the
same method on local stand-in services; only the models and the hardware differ. C7 implements
this document as the report generator; until then a run writes the report by hand from the
template below.

## Runbook

### How a run starts

| Profile | Trigger | How it starts | Report |
| --- | --- | --- | --- |
| AWS production | every prompt, retrieval, or model change (blocking CI gate) | CI runs the sampled golden set through the evaluation runner | `reports/eval/<runId>.md` |
| AWS production | nightly | scheduled full run over the whole golden set (ADR-0018); publishes the trend | `reports/eval/<runId>.md` |
| local prototype | operator | `make eval` against the local stack; the runner consumes `eval.run.requested` and writes the report | `reports/eval/<runId>.md` |

Until a hosted test environment exists, the gate runs locally with `make eval`; CI keeps the
evaluation code's unit tests only (ADR-0023, DECISIONS A14). The local run uses the same golden
set, metrics, report, and ablation manifest as production (ADR-0023); only the models and the
hardware differ.

### Golden-set version pin

Every run reads and records the golden-set version from
`backend/tests/fixtures/golden/golden_set.json`. Two runs are comparable only at the same version.
When the set changes, its version changes and a new baseline is established; do not compare
metrics across golden-set versions.

### The report is immutable

A report at `reports/eval/<runId>.md` is never edited after the run finishes. A re-run, a fix, or a
re-score gets a new `runId` and a new file. A correction is a new run, not an edit to the old
report.

### Ablation manifest

Every run records the version of each axis that can change quality: generation models, prompt,
retrieval settings, reranker, embedding model, judge model, and golden-set version (ADR-0018,
HR-5). The manifest sits in the header block so a diff between two reports shows exactly what
changed.

## Report template

Copy from here. Replace every `<...>` placeholder with the value from the run; never invent a
value.

```markdown
# Evaluation report — <runId>

## Header

| Field | Value |
| --- | --- |
| Run id | `<runId>` |
| Started (UTC) | `<YYYY-MM-DDTHH:MM:SSZ>` |
| Profile | `AWS production` or `local prototype` |
| Trigger | `CI gate (sampled)` / `nightly full run` / `make eval` |
| Commit | `<git sha>` |
| Golden-set version | `<goldenSetVersion>` |
| Corpus | `<corpus and version>` (documents under `backend/tests/fixtures/golden/pdfs/`) |
| Hardware | `<CPU or GPU, count, instance type>` |
| Judge model | production: `<judge model id, different family from the answer models>`; local prototype: `gemma2:9b` |

### Models by profile

| Role | AWS production | local prototype |
| --- | --- | --- |
| Generation, standard tier | `<Bedrock Claude standard-tier model id>` | `qwen2.5:7b-instruct` (Ollama) |
| Generation, low-risk tier | `<Bedrock Claude low-tier model id>` | `llama3.2:3b` (Ollama) |
| Judge | `<judge model id>` | `gemma2:9b` (Ollama) |
| Embeddings | `amazon.titan-embed-text-v2:0` | `bge-m3` |
| Reranker | `amazon.rerank-v1:0` | `BAAI/bge-reranker-v2-m3` (TEI) |

### Ablation manifest

| Axis | Value |
| --- | --- |
| Generation model(s) | `<standard-tier id>` / `<low-risk-tier id>` |
| Prompt version | `<promptVersion>` |
| Retrieval config | `<retrievalVersion>` (for example `MIN_TOP_SCORE`, `MIN_MARGIN`, RRF `k`) |
| Reranker version | `<reranker id and version>` |
| Embedding model | `<embedding id and version>` |
| Judge model | `<judge id and version>` |
| Golden-set version | `<goldenSetVersion>` |

## Metrics

### Must pass in every profile

These are retrieval and behaviour checks. They do not depend on production-model quality, so they
gate both profiles.

| Metric | Pass criterion | AWS production | local prototype |
| --- | --- | --- | --- |
| Recall@5 | not below the baseline at the same golden-set version | `<value>` | `<value>` |
| Recall@10 | not below the baseline at the same golden-set version | `<value>` | `<value>` |
| MRR | not below the baseline at the same golden-set version | `<value>` | `<value>` |
| Permission leaks | `0` | `<count>` | `<count>` |
| Raw PII in answers | `0` | `<count>` | `<count>` |
| InsufficientContext cases | all expected cases correct | `<n>/<n>` | `<n>/<n>` |
| Contract tests | all pass | `PASS` / `FAIL` | `PASS` / `FAIL` |

### Profile-dependent

These are gated only on production models (ADR-0018). On the local prototype the method runs and
the values are reported, but the quality gate is deferred because local models are not
production-representative (ADR-0023).

| Metric | Threshold | AWS production | local prototype |
| --- | --- | --- | --- |
| Faithfulness | ≥ 0.90 (ADR-0018, EVAL-01) | `<value>` — `PASS` / `FAIL` | `<value>` — method validated; quality gate pending on production models (ADR-0023) |
| Answer relevancy | ≥ 0.85 (ADR-0018, EVAL-02) | `<value>` — `PASS` / `FAIL` | `<value>` — method validated; quality gate pending on production models (ADR-0023) |
| Context precision | ≥ 0.80 (ADR-0018, EVAL-03) | `<value>` — `PASS` / `FAIL` | `<value>` — method validated; quality gate pending on production models (ADR-0023) |
| Time to first token (P95) | ≤ 3 s (NFR-01) | `<value>` — `PASS` / `FAIL` | `<value>` — measured and reported, never gated (ADR-0023) |

## Gate result

| Group | Result |
| --- | --- |
| Every-profile checks | `PASS` / `FAIL` |
| Profile-dependent checks | production: `PASS` / `FAIL`; local prototype: `deferred` |
| Overall | `PASS` / `FAIL` / `deferred` |

A production run fails the gate when any every-profile check or any profile-dependent check fails.
A local run fails the gate when any every-profile check fails; its profile-dependent group is
`deferred`, never `PASS`.

## How to read this report

- The header fixes what the numbers mean: profile, models, hardware, corpus, and golden-set
  version. Numbers are comparable only within the same profile and the same golden-set version.
- The every-profile group is a real gate in both profiles. A permission leak, raw PII in an
  answer, a wrong InsufficientContext case, a retrieval regression, or a contract-test failure is a
  failure even on the local prototype.
- The profile-dependent group is a real gate only on production models. On the local prototype it
  is reported and marked "method validated; quality gate pending on production models (ADR-0023)".
  Do not read a local value as a production result.
- A report records one run. Do not edit it. If the run was wrong, run it again; the new report has
  a new id.
```
