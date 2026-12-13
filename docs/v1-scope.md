# v1 scope: the walking skeleton

v1 is a **walking skeleton of the target architecture**. It runs the thinnest path through every
layer of the system, every store, every queue, and every control that the target defines. The target
is not reduced: it is exercised end to end, with synthetic data only.

v1 runs in two profiles. The **target AWS production profile** is described by
[ADR-0001](../ADR/0001-llm-hosting-and-selection.md) through
[ADR-0022](../ADR/0022-risk-tier-classification-for-low-risk-queries.md), together with
[ADR-0024](../ADR/0024-embedding-cache-ownership-and-placement.md) and
[ADR-0025](../ADR/0025-server-side-pii-rehydration.md), and stays the source of truth. The **local prototype profile** is described by
[ADR-0023](../ADR/0023-local-prototype-profile.md) and runs the same code, contracts, stores,
queues, security rules, and evaluation method on local stand-in infrastructure at zero cost.

A difference between the two profiles is a **local stand-in**, recorded once in ADR-0023 and
pointed at from the affected ADR. A capability that v1 does not build at all is **deferred** and is
recorded below. A cut that a later chunk replaces within v1 is an **interim cut**. A later change
replaces a stand-in, builds a deferred item, or lands an interim replacement without touching the
interface its callers already use.

## Deferred capabilities

Each row names the capability, the target decision that owns it, what v1 already reuses so the
capability can land without redesign, and the trigger that makes it worth building. The status is
`deferred` in every row.

| Capability | Status | Target ADR | What it already reuses | Trigger to build |
| --- | --- | --- | --- | --- |
| Formats beyond a PDF with a text layer (DOCX, HTML, plain text, scanned OCR) | `deferred` | [ADR-0003](../ADR/0003-transformation-worker-model.md) | One worker per format, each on its own queue; the quarantine reasons `UNSUPPORTED_FORMAT_V1` and `OCR_REQUIRED_V1` exist | A second format is needed, or scans join the corpus |
| Many tenants and row-level security | `deferred` | [ADR-0006](../ADR/0006-data-lifecycle.md), [ADR-0011](../ADR/0011-query-time-permission-enforcement.md) | `tenant` is a mandatory field and filter in every record, index, and query | A second tenant is onboarded |
| Directory sync for roles and groups | `deferred` | [ADR-0011](../ADR/0011-query-time-permission-enforcement.md) | Keycloak groups `/acme/geneva` and `/acme/zurich`; roles `user`, `records-admin`, `engineer`, and `ci-runner` | A corporate directory becomes the entitlement source |
| VPC routing, security groups, and endpoint policies | `deferred` | [ADR-0008](../ADR/0008-network-access-vpn-private-ingress.md) | Terraform creates the VPC, subnets, endpoints, and security groups; TFLint checks the policies | The first real AWS deployment |
| IAM enforcement | `deferred` | [ADR-0008](../ADR/0008-network-access-vpn-private-ingress.md) | Least-privilege policies are written per function; the emulator enforces them only partly | The first real AWS deployment |
| Private ingress: Client VPN, WAF, and a private API Gateway | `deferred` | [ADR-0008](../ADR/0008-network-access-vpn-private-ingress.md) | API Gateway REST is `PRIVATE` in Terraform; CORS and authentication are real | The first real AWS deployment |
| Web hosting: S3 and CloudFront | `deferred` | [ADR-0008](../ADR/0008-network-access-vpn-private-ingress.md) | Vite dev server locally; Terraform creates the S3 assets bucket | A hosted UI is needed |
| Ingestion identity: the uploader token through every hop | `deferred` | [ADR-0011](../ADR/0011-query-time-permission-enforcement.md) | On-behalf-of token transport in the SQS `Authorization` attribute; the uploader id in the body; service identity `rag-ingest` | A hop must make a user-authorised call |
| Workflow engine (Step Functions) | `deferred` | [ADR-0002](../ADR/0002-ingestion-orchestration.md) | Event-driven Lambda orchestrator with a DynamoDB processing record; SQS retries and a dead-letter queue | The pipeline needs long-running or compensated steps |
| Archival, backup, and disaster recovery | `deferred` | [ADR-0006](../ADR/0006-data-lifecycle.md), [ADR-0021](../ADR/0021-backup-system-active-passive-multi-region-keys.md) | Object Lock retention is on and nothing is deleted; backup resource definitions exist only in the target | A restore drill or a second region is required |
| SIEM export | `deferred` | [ADR-0016](../ADR/0016-audit-and-provenance-model.md) | WORM audit objects; the export Lambda is not built | A compliance export is required |
| Online evaluation: the 5% sampled judge and drift alerts | `deferred` | [ADR-0019](../ADR/0019-online-evaluation.md) | Feedback endpoint and table only | Production traffic exists |
| Evaluation console SPA | `deferred` | [ADR-0018](../ADR/0018-offline-evaluation-harness-and-ci-regression-gate.md) | `make eval` plus a Markdown report | A non-engineer needs the boards |
| Private tenants: a self-hosted model inside the VPC | `deferred` | [ADR-0001](../ADR/0001-llm-hosting-and-selection.md) | The routing table has the slot; local models already run through the same client | A no-egress tenant is contracted |
| Blocking CI evaluation gate | `deferred` | [ADR-0018](../ADR/0018-offline-evaluation-harness-and-ci-regression-gate.md), [ADR-0023](../ADR/0023-local-prototype-profile.md) | The planned `make eval` target (C7) will run the gate locally; until it lands, CI runs the evaluation code's unit tests only | A hosted test environment exists |
| Latency gate: P95 time to first token ≤ 3 s | `deferred` | [ADR-0018](../ADR/0018-offline-evaluation-harness-and-ci-regression-gate.md) | Time to first token is measured and reported locally, never gated | Production-model measurements exist |
| Glossary admin | `deferred` | — | The glossary table and the query-time acronym expansion in query preparation | A business owner maintains the glossary |
| Manual review of ambiguous entity names | `deferred` | [ADR-0004](../ADR/0004-pii-redaction-and-rehydration.md) | A review placeholder in the PII Level 3 drawing; ambiguous names are counted in `inReview` | A review queue is needed |
| Rehydrated citation passage view | `deferred` | [ADR-0016](../ADR/0016-audit-and-provenance-model.md) | The redacted citation side panel ships in C5 via `GET /chunks/{chunkId}`; only the streamed answer is rehydrated. Rehydrating the passage view is deferred | An entitled user needs the passage view |
| Evaluation user as a production service account | `deferred` | [ADR-0018](../ADR/0018-offline-evaluation-harness-and-ci-regression-gate.md) | `eval-bot` uses the local-only `rag-eval-user` password grant | CI runs against a hosted environment |
| Managed OpenSearch domain (the production target state; local runs the OpenSearch container) | `deferred` | [ADR-0010](../ADR/0010-hybrid-retrieval-engine-and-index-topology.md), [ADR-0023](../ADR/0023-local-prototype-profile.md) | The index topology, mapping, and query shape are the production ones; local runs the OpenSearch container | The first production deployment |
| Production OpenSearch request signing (SigV4) | `deferred` | [ADR-0010](../ADR/0010-hybrid-retrieval-engine-and-index-topology.md), [ADR-0023](../ADR/0023-local-prototype-profile.md) | The same index and query shapes; the local profile runs the OpenSearch container with the security plugin disabled (DECISIONS A16) and its clients send unsigned HTTP over a hand-rolled client, while [SECURITY.md](../SECURITY.md) records the managed production domain as fine-grained access control with IAM role mapping, so the target clients add SigV4 signing to the same calls | The first AWS deployment |
| Production models for generation (the approved DeepSeek endpoint) | `deferred` | [ADR-0001](../ADR/0001-llm-hosting-and-selection.md) | One OpenAI-standard chat-completions client serves both profiles: Ollama locally (`LLM_BASE_URL`, `LLM_MODEL`, `LLM_LOW_MODEL`) and the approved DeepSeek endpoint in production. The API key is read from Secrets Manager through `LLM_SECRET_ARN` and cached for five minutes; the LLM settings carry no key, and tests inject a deterministic client directly. The same prompts, contracts, routing table, and streaming path are used | Production credentials |
| Production NER adapter (the SageMaker endpoint serves `/invocations` and is called with SigV4 `InvokeEndpoint`) | `deferred` | [ADR-0004](../ADR/0004-pii-redaction-and-rehydration.md) | The redaction worker's NER client contract; the local profile posts to `${NER_URL}/detect` on the compose `ner-service` | The first AWS deployment; the adapter presents the same detection contract behind the managed endpoint |
| Production PII worker image build and ECS queue-consumer entrypoint | `deferred` | [ADR-0003](../ADR/0003-transformation-worker-model.md), [ADR-0004](../ADR/0004-pii-redaction-and-rehydration.md) | The ECS task definition and service are already defined in Terraform (gated off in the local profile); `rag-pii.fifo` and the redaction handler are real, and the local profile runs the same handler as a Lambda event source | A Dockerfile and entrypoint that consume `rag-pii.fifo`, plus an image build and push path; needed at the first production deployment or when a local run must exercise the Fargate path |
| Language detection and placeholder renaming in the entity registry | `deferred` | [ADR-0004](../ADR/0004-pii-redaction-and-rehydration.md) | The registry carries `languages` and `previousPlaceholders` in its schema; v1 writes both empty and placeholders are stable `<Type_n>` tokens | A translated or renamed corpus needs language-aware matching |
| At-load verification of the `active.json` KMS signature | `deferred` | — | `publish_models.py` signs `active.json` with the asymmetric model key when a signing key is configured; the loader verifies each file's SHA-256 and size from the manifest, so a corrupted or half-published artifact is refused. The loader does not verify the KMS signature yet, so SHA-256 is the only load-time integrity check and a writer with bucket access could replace the manifest and the files together | The first release that must prove manifest provenance, not only file integrity |
| ONNX guard classifier (the query-preparation rule pre-filter runs; the model weights and the torch/transformers ONNX export toolchain are absent, so the guard recall target is reported, not met) | `deferred` | [ADR-0013](../ADR/0013-guardrails-and-prompt-injection-defenses.md) | The rule pre-filter and `guard_cases.jsonl` (the fixture baseline is reported); the `guard/` prefix in `rag-classifier-models` and the `publish_models.py` manifest layout | The guard weights and ONNX export toolchain exist, or the rule recall on the evaluation set is below the target |
| NLI claim verification (`verify(claims, passages)` returns `NOT_READY`; the `nli/` artifact and the export toolchain are absent) | `deferred` | [ADR-0013](../ADR/0013-guardrails-and-prompt-injection-defenses.md) | The verify seam in the answer worker, structured answer validation, and the `nli/` prefix in `rag-classifier-models` | The NLI artifact is exported and published, or the evaluation gate needs claim-level verification |

## Interim chunk cuts

An interim cut is a temporary v1 stage that a later chunk replaces before release, keeping the
interface its callers use. It is not a deferred capability. No interim cut is open: PII redaction is
unconditional, and there is no pass-through stage. The PII worker detects and replaces personal data
with tenant-scoped placeholders before promotion, so `rag-processed` holds placeholders only.

## Index re-index on permission change

When `aclGroups` or `docClass` changes on an `INDEXED` document, the file service conditionally moves
that document version to `INDEXING` and enqueues the `FileProcessed` manifest pointer on
`rag-indexing`. The indexing coordinator re-plans the same batches, and the embedding worker is
served from the content-hash cache, so no new model calls are made. The index writer rewrites each
entry with the current `aclGroups` and `docClass` read from `rag-documents`; the WORM manifest stays
the source for `contentHashes` and `chunkCount`. This is current v1 behaviour, not a deferred
capability.

A permission change that arrives while a version is `INDEXING` without a pending reindex is
rejected with a conflict; the change can be retried after `INDEXED`. If the event publish fails, the
status write is compensated back to `INDEXED`; a version left `INDEXING` with the pending flag is
recovered by retrying the request, which republishes the event. An automatic repair sweeper for a
stuck pending reindex is target-state.

## What is realised locally

The local profile runs the same code, Terraform, contracts, stores, queues, security rules, and
evaluation method as the target; only the realisation of each capability differs. The stand-in for
each capability, what is identical in both profiles, and what is not proven locally are recorded
once in ADR-0023's realisation matrix. One runtime detail sits below that matrix: the target runs
the PII redaction worker as an ECS service, while the local emulator runs the same handler as a
Lambda event source on `rag-pii.fifo` (the Option C stand-in from ADR-0023). The
[local drawings](../architecture/local/README.md) are realisation copies of the AWS Level 2
drawings: every production container, queue, and store keeps its name, and only the stand-in boxes
are swapped.

## Pre-deployment review (C15)

This review is the interim control until the first deployment, per ADR-0023. Each check names what a
local run cannot prove and the evidence the first deployment must show before the profile is
treated as production.

| Check | Why a local run cannot prove it | Evidence required before the first deployment |
| --- | --- | --- |
| Routing and endpoint policies | MiniStack does not enforce routing or endpoint policies; Terraform and TFLint only describe them | Deployed VPC whose only internet path is the LLM egress (IGW, NAT, and private LLM subnets for the answer, rewrite, and judge calls); every other route table has no default route; route tables, security-group allowlists, and endpoint policies read back from AWS; a non-endpoint path and an unapproved LLM destination are refused and the refusals are recorded |
| Security-group enforcement | The emulator has no real packet path, so a missing rule is invisible | Rules read back from the deployed security groups; a probe from a disallowed source fails |
| IAM enforcement | The emulator enforces permissions only partly, so an over-broad policy still works locally | Role policies and the permission boundary read back from IAM; a call the policy should deny is denied under the deployed role |
| Private API reachability | The local API is reachable on the Docker network, so private-only ingress is not exercised | API Gateway endpoint type and resource policy read back; a call from outside the VPC fails and a call through the VPN succeeds |
| TLS transport | Local traffic is plain HTTP inside the Docker network; the TLS-deny statements are never evaluated | TLS 1.2+ on every hop; a plain-HTTP request is denied by the bucket and endpoint policies |
| Throttling enforcement | No ALB, API Gateway stage throttles, or autoscaling exist locally | Stage and quota limits read back; a load test reaches the limit and the system degrades as ADR-0012 specifies |
| Access-log emission | Compose observability shows traces, but no AWS access logs are produced | Access logs present for API Gateway, the ALB, and S3; one request traced end to end |
| X-Ray persistence | Jaeger holds local traces in memory; the X-Ray segment store is not exercised | Segments and the service map in X-Ray for one ingestion path and one question path |
| Cold starts and scaling | Handlers run warm in Compose or in MiniStack Lambda, with no real concurrency or scaling | P50 and P95 cold-start and concurrency figures per function; a scale test at the target query rate |
| Managed Valkey failover | A single local Valkey container has no replicas and no failover | A failover during an active stream; `Last-Event-ID` resume and cancel across the failover |
| CloudWatch persistence and alarms | Local metrics live in Prometheus and disappear with the stack | Metric retention in CloudWatch; each alarm fires once in a controlled test |
| Production-model answer quality and latency | Local models are not production-representative; their values are reported, never gated | A production run of the golden set with faithfulness, answer relevancy, and context precision at or above threshold, and P95 time to first token ≤ 3 s |
| The production evaluation service account | The local gate uses `eval-bot` and the local-only `rag-eval-user` password grant | The service account with role `ci-runner` authenticates without a password grant and runs the gate |
| Production risk classification | The emulated musl Lambda cannot load onnxruntime, so every local query is standard and audited `risk-unavailable` with `MODEL_UNAVAILABLE` (ADR-0023) | The ONNX risk model loads from the classifier store; the audit records its version and reasons; the low tier is trusted only after the EVAL-05 measurement (ADR-0022) |
| Backup and restore | Backup and disaster recovery are not run locally; the resource definitions exist only in the target | A restore drill from a snapshot within RPO ≤ 3 h and RTO ≤ 8 h (ADR-0021) |
| Multi-region DR | The local profile is one region and has no passive copy | A failover to the passive in-boundary region with the restored keys and a recorded drill |

## Evaluation in v1

The evaluation gate is the C7 target: `make eval` (pending) will run it locally against the local
stack, and the report template is in [the evaluation runbook](runbooks/evaluation.md). The must-pass metrics — recall, MRR, zero
permission leaks, zero raw PII in answers, correct InsufficientContext cases, and contract tests —
hold in every profile. The quality and latency gates are enforced only on production models: a local
report marks those values "method validated; quality gate pending on production models
(ADR-0023)" and the time to first token "measured and reported, never gated (ADR-0023)". A local
run fails when any every-profile check fails, and its profile-dependent group is `deferred`, never
`PASS`.

Detection precision is not a v1 gate: the rule detectors and the NER model may over-redact on real
text, which is a safe-direction error (it never leaks PII) and is not gated. Recall and precision
are reviewed when the detectors are calibrated on production models.
