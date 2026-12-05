# v1 scope: the walking skeleton

v1 is a **walking skeleton of the target architecture**. It runs the thinnest path through every
layer of the system, every store, every queue, and every control that the target defines. The target
is not reduced: it is exercised end to end, with synthetic data only.

v1 runs in two profiles. The **target AWS production profile** is described by
[ADR-0001](../ADR/0001-llm-hosting-and-selection.md) through
[ADR-0022](../ADR/0022-risk-tier-classification-for-low-risk-queries.md) and stays the source of
truth. The **local prototype profile** is described by
[ADR-0023](../ADR/0023-local-prototype-profile.md) and runs the same code, contracts, stores,
queues, security rules, and evaluation method on local stand-in infrastructure at zero cost.

A difference between the two profiles is a **local stand-in**, recorded once in ADR-0023 and
pointed at from the affected ADR. A capability that v1 does not build at all is **deferred**. A cut
that a later chunk replaces within v1 is an **interim cut**. Both are recorded below; a later change
replaces a stand-in, builds a deferred item, or lands the interim cut's replacement without touching
the interface its callers already use.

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
| Blocking CI evaluation gate | `deferred` | [ADR-0018](../ADR/0018-offline-evaluation-harness-and-ci-regression-gate.md), [ADR-0023](../ADR/0023-local-prototype-profile.md) | `make eval` runs the gate locally; CI runs the evaluation code's unit tests | A hosted test environment exists |
| Latency gate: P95 time to first token ≤ 3 s | `deferred` | [ADR-0018](../ADR/0018-offline-evaluation-harness-and-ci-regression-gate.md) | Time to first token is measured and reported locally, never gated | Production-model measurements exist |
| Glossary admin | `deferred` | — | The glossary table and the query-time glossary application in the retrieval path | A business owner maintains the glossary |
| Manual review of ambiguous entity names | `deferred` | [ADR-0004](../ADR/0004-pii-redaction-and-rehydration.md) | A review placeholder in the PII Level 3 drawing; ambiguous names are counted in `inReview` | A review queue is needed |
| Citation passage view | `deferred` | [ADR-0016](../ADR/0016-audit-and-provenance-model.md) | `GET /chunks/{chunkId}` returns redacted text; only the streamed answer is rehydrated | An entitled user needs the passage view |
| Evaluation user as a production service account | `deferred` | [ADR-0018](../ADR/0018-offline-evaluation-harness-and-ci-regression-gate.md) | `eval-bot` uses the local-only `rag-eval-user` password grant | CI runs against a hosted environment |
| Managed OpenSearch domain (the production target state; local runs the OpenSearch container) | `deferred` | [ADR-0010](../ADR/0010-hybrid-retrieval-engine-and-index-topology.md), [ADR-0023](../ADR/0023-local-prototype-profile.md) | The index topology, mapping, and query shape are the production ones; local runs the OpenSearch container | The first production deployment |
| Production models for generation (the approved DeepSeek endpoint) | `deferred` | [ADR-0001](../ADR/0001-llm-hosting-and-selection.md) | The local profile runs Ollama through the same OpenAI-standard client (`LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`), with the same prompts, contracts, routing table, and streaming path | Production credentials |

## Interim chunk cuts

An interim cut is replaced inside v1 and keeps the interface its replacement uses. It is not a
deferred capability.

| Cut | Status | Target ADR | What it already reuses | Replaced by |
| --- | --- | --- | --- | --- |
| PII redaction before the processed store and the index | `cut in C2` | [ADR-0004](../ADR/0004-pii-redaction-and-rehydration.md) | The PII worker queue and stage boundary; `RAG_PII_STAGE=passthrough` copies the extracted chunks to the PII path byte for byte; promotion, the manifest, the audit entry, and `FileProcessed` are real | C3 redaction stage |

C2 output must never be indexed. The embed-and-index consumer (C4) is wired only after C3 replaces
the pass-through, so `FileProcessed` has no consumer in C2; the processed chunks stay in the WORM
`rag-processed` store and out of the index. The ADR-0010 indexing path is wired in C4.

## What is realised locally

The local profile runs the same code, Terraform, contracts, stores, queues, security rules, and
evaluation method as the target; only the realisation of each capability differs. The stand-in for
each capability, what is identical in both profiles, and what is not proven locally are recorded
once in ADR-0023's realisation matrix; this document does not repeat it. The
[local drawings](../architecture/local/README.md) are realisation copies of the AWS Level 2
drawings: every production container, queue, and store keeps its name, and only the stand-in boxes
are swapped.

## Pre-deployment review (C15)

This review is the interim control until the first deployment, per ADR-0023. Each check names what a
local run cannot prove and the evidence the first deployment must show before the profile is
treated as production.

| Check | Why a local run cannot prove it | Evidence required before the first deployment |
| --- | --- | --- |
| Routing and endpoint policies | MiniStack does not enforce routing or endpoint policies; Terraform and TFLint only describe them | Deployed VPC with no internet gateway or NAT; route tables and endpoint policies read back from AWS; a non-endpoint path is refused and the refusal is recorded |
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
| Backup and restore | Backup and disaster recovery are not run locally; the resource definitions exist only in the target | A restore drill from a snapshot within RPO ≤ 3 h and RTO ≤ 8 h (ADR-0021) |
| Multi-region DR | The local profile is one region and has no passive copy | A failover to the passive in-boundary region with the restored keys and a recorded drill |

## Evaluation in v1

The evaluation gate runs locally with `make eval` against the local stack, and the report template
is in [the evaluation runbook](runbooks/evaluation.md). The must-pass metrics — recall, MRR, zero
permission leaks, zero raw PII in answers, correct InsufficientContext cases, and contract tests —
hold in every profile. The quality and latency gates are enforced only on production models: a local
report marks those values "method validated; quality gate pending on production models
(ADR-0023)" and the time to first token "measured and reported, never gated (ADR-0023)". A local
run fails when any every-profile check fails, and its profile-dependent group is `deferred`, never
`PASS`.
