# 0023. Local prototype profile

- **Status:** Proposed
- **Date:** 2026-12-03
- **Deciders:** Team Lead, Architect, Development Team
- **Contributor:** Daniel Kryska
- **Scope:** Cross-cutting
- **Related:** ADR-0001–0022, ADR-0024, ADR-0025 (target architecture); FR-04; NFR-01, NFR-03, NFR-04, NFR-05, NFR-06, NFR-09; EVAL-01, EVAL-02, EVAL-03, EVAL-04, EVAL-05

> Revised 2026-12 (v1 plan, C6): the production target includes the single LLM egress exception recorded in ADR-0001, and the local profile's risk tier is standard when the classifier cannot load, because the emulated musl Lambda cannot run onnxruntime.

## Context

The decisions in ADR-0001–0025 and the C4 drawings describe the target production architecture on AWS, Azure, and Kubernetes. They are the source of truth. This ADR does not change any of them; the recorded C0 alignment revisions (A1–A18) correct those ADRs separately, and this ADR is written to hold after they land.

v1 must prove the same contracts, flows, security rules, and evaluation method in running code before any production deployment exists. It has to do so at zero cost, without a cloud account, and with synthetic data only — and it must also demonstrate NFR-04: that the system runs against self-hosted models inside an institution's boundary.

The decision is forced by a drift risk. A local stand-in that is convenient tends to spread: it appears in an ADR's Decision section or in a target drawing, and the repository then describes two architectures that slowly disagree. The target must stay the source of truth, each local difference must be recorded exactly once, and the affected ADRs must point at the record.

The profile is a **walking skeleton of the target architecture**: the thinnest path through every layer (representation → business logic → data access), every store, every queue, and every control in the target, running on local stand-in infrastructure. It is not a reduced architecture and not a second local design.

## Hard requirements

| ID | Requirement (as it constrains this decision) |
| --- | --- |
| HR-1 | NFR-04 — the design supports private or locally hosted models and enterprise-grade vector storage |
| HR-2 | Zero cost and no cloud account |
| HR-3 | ADR-0001–0022 and the target drawings stay the source of truth; a target ADR's Decision section never chooses a local tool as the production realisation (where a recorded alignment revision A1–A3 states both profiles, both are named); this ADR is the single record of the local realisation |
| HR-4 | Every difference is recorded once, in this ADR, and linked from the affected ADR |
| HR-5 | Synthetic data only; no real credentials and no real personal data |
| HR-6 | The same contracts, stores, queues, security controls, and evaluation method run locally |
| HR-7 | One command starts the profile; a reviewer can reproduce a run from the repository alone |

## Soft requirements

| ID | Requirement |
| --- | --- |
| SR-1 | The emulator covers the AWS services the v1 slices actually use, including the OpenSearch data plane |
| SR-2 | The profile exercises the private-deployment path, not only the hosted one |
| SR-3 | Local changes stay small enough that a stand-in is replaced by its production service without touching callers |

## Options considered

&#9989; = satisfies, &#10060; = fails, &#9888; = partly.

| Title | HR-1 private models | HR-2 zero cost / no account | HR-3 target untouched | HR-4 one record | HR-5 synthetic | HR-6 same stack | HR-7 reproducible |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A — LocalStack Hobby | &#9989; | &#10060; account required | &#9989; | &#9989; | &#9989; | &#10060; service coverage limited | &#9989; |
| B — LocalStack paid | &#9989; | &#10060; subscription | &#9989; | &#9989; | &#9989; | &#9989; | &#9989; |
| C — MiniStack + Docker Compose | &#9989; | &#9989; | &#9989; | &#9989; | &#9989; | &#9989; | &#9989; |
| D — Floci | &#9989; | &#9989; | &#9989; | &#9989; | &#9989; | &#10060; not demonstrated for the v1 store set | &#9989; |
| E — AWS development account | &#9989; | &#10060; metered | &#9989; | &#9989; | &#9989; | &#9989; | &#9888; credentials required |

### Option A — LocalStack Hobby

The free tier of the LocalStack emulator. Pros: familiar, broad community coverage, a good Terraform endpoint story. Cons: an account has been required since March 2026, which HR-2 fails; the free tier limits the service set, and the v1 slices depend on the OpenSearch data plane, a local model service for generation and embeddings, and ECS, which HR-6 and SR-1 do not survive.

### Option B — LocalStack paid

The full LocalStack service set under a subscription. Pros: the widest coverage and the least service-by-service risk. Cons: a recurring cost, which HR-2 fails; the showcase must run from a cloned repository with no subscription.

### Option C — MiniStack + Docker Compose

MiniStack, an MIT-licensed local AWS emulator on port 4566 with the Docker socket mounted and the OpenSearch data plane enabled, plus Docker Compose for the supporting services (Keycloak, Ollama, TEI, the NER service, Valkey, and the observability stack). Pros: no account and no cost (HR-2); it covers the services the v1 slices use (HR-6, SR-1); the same Terraform, handlers, and SDK calls run against it; it starts with one command (HR-7). Cons: IAM, routing, and endpoint-policy enforcement are partial, so security controls are proved by review and TFLint rather than by the emulator; some integrations are unverified. Two recorded revisions (A5, A7) chose simpler production primitives that the emulator also runs — an event-driven orchestrator instead of Step Functions, and Valkey Streams instead of MSK — and both stand on their own merits.

### Option D — Floci

A community LocalStack-compatible emulator. Pros: lightweight and MIT-licensed. Cons: coverage of the v1 store set — the OpenSearch data plane with k-NN, the local model service, and ECS — is not demonstrated, so adopting it would put the walking skeleton at risk for no gain over Option C (HR-6 fails).

### Option E — AWS development account

A real, low-cost AWS account used as the prototype environment. Pros: every production behaviour is real, including the enforcement the emulator lacks; HR-6 holds. Cons: metered cost (HR-2 fails), credentials and billing ownership (HR-7 is only reproduced with access to the account), and a production-shaped account used to develop, which is the wrong direction for a showcase that must run locally.

## Decision

We will run the v1 walking skeleton on **MiniStack plus Docker Compose**, and record every local difference as a **local stand-in** in this ADR. The same code, Terraform, contracts, stores, queues, security rules, and evaluation method run in both the local prototype profile and the target production profile; only the realisation of each capability differs, and each difference is recorded once, here.

No production decision changes. The target ADRs and drawings are unchanged by this ADR; the recorded C0 alignment revisions (A1–A18) correct those ADRs separately. Where an ADR is affected by a local realisation, it carries one back-link line under Consequences: `Local realisation: see ADR-0023 (local prototype profile). This decision is unchanged.` That line is a pointer, not a decision edit, and the alignment adds it under the exception recorded in `ADR/README.md`.

Rationale: this is the only option that holds all seven hard requirements at once. What would reverse it: a service the v1 slices need that MiniStack cannot emulate moves to a Compose stand-in recorded here; a production deployment starts, at which point this ADR is superseded by that deployment's own record.

### Realisation matrix

The **Production** column is the v1 production profile — AWS-hosted, with the approved DeepSeek endpoint for generation — per the scope note in `DECISIONS.md`. ADR-0020 keeps Azure and Kubernetes as capability-equivalent targets; they are not built in v1, and no row here changes them.

| Capability | Production (target ADR) | Local stand-in | Same in both | Not proven locally |
| --- | --- | --- | --- | --- |
| Cloud runtime | AWS in a single pinned region, region class set by ADR-0020 | MiniStack on port 4566 | Terraform resources, handlers, SDK calls | IAM and network enforcement |
| Generation | The approved DeepSeek endpoint through the OpenAI-standard chat-completions API (ADR-0001, revised per A1) | Ollama through its OpenAI-compatible endpoint (`LLM_BASE_URL`) with the same client: `qwen2.5:7b-instruct` standard, `llama3.2:3b` low tier, `gemma2:9b` judge | The OpenAI-standard client, contracts, prompts, routing table, streaming path | Production model quality and latency |
| Risk classification | The trained risk classifier loaded from the classifier model store; the tier is standard below the threshold or when the model cannot load (ADR-0022) | The ONNX model on a glibc host (unit tests); the emulated musl Lambda cannot load onnxruntime, so every query is standard and the audit records `risk-unavailable` with `MODEL_UNAVAILABLE` | Guard rules, tier mapping, audit fields, the fail-safe-to-standard rule | Classifier inference inside the emulated Lambda; the low-tier generation path, the stage-2 evidence check, and the one escalation are unit-tested with fakes, not exercised end-to-end locally; production accuracy on EVAL-05 |
| Embeddings | `amazon.titan-embed-text-v2:0`, 1024 dims (ADR-0009, revised per A2) | `bge-m3`, 1024 dims, served by Ollama's embeddings endpoint | Application interface (transport differs), dimension, content-hash cache, index mapping | Model quality; vectors are never shared between profiles |
| Reranking | Bedrock Rerank `amazon.rerank-v1:0`, 300 ms (ADR-0014, revised per A3) | TEI serving `BAAI/bge-reranker-v2-m3`; `RERANK_TIMEOUT_MS` defaults to 2000 | Application interface (transport differs), timeout fallback to retrieval order | The 300 ms production budget |
| Identity | Corporate OIDC IdP with MFA, private ingress (ADR-0008); entitlement model (ADR-0011) | Keycloak ≥ 26.2, realm `rag`, standard token exchange (RFC 8693) | JWT checks (`iss`, `aud`, `exp`, `nbf`, `azp`), token exchange, entitlement resolution, fail-closed | Directory sync, MFA, VPN reachability |
| NER | SageMaker endpoint `rag-ner-endpoint-prod` (repository contract ADR-0004; endpoint in the Level 3 PII drawing) | `ner-service` container (FastAPI + spaCy `xx_ent_wiki_sm`) | Repository contract, redaction flow, no logging of inputs | Endpoint scaling and private networking |
| Network | VPC with gateway and interface endpoints, plus one production-only LLM egress path (IGW and NAT, public and private LLM subnets) to the approved generation and judge endpoints from the answer, rewrite, and judge callers (ADR-0001, ADR-0008) | No IGW, NAT, or LLM egress subnets locally; the VPC, endpoints, and security groups are Terraform-only, and the emulator does not enforce routing, security groups, or endpoint policies | Resource definitions, security groups, policies, TFLint rules, the single egress exception | Routing, reachability, enforcement |
| IAM | Least privilege per role, permission boundary (ADR-0008, `SECURITY.md`) | Policies written per function; the emulator enforces them only partly | Policy documents and role definitions | Enforcement |
| TLS | TLS 1.2+ everywhere, TLS-deny statements (ADR-0007) | Plain HTTP inside the Docker network | TLS-deny statements remain in the bucket and endpoint policies | Transport enforcement |
| Evaluation gate | Blocking CI gate on every prompt change (ADR-0018, EVAL-04) | `make eval` against the local stack, report at `reports/eval/<runId>.md`; CI runs the evaluation code's unit tests only | Golden set, metrics, thresholds, report, ablation manifest | The hosted gate and production-model gating |
| Hosting | Lambda, Fargate/ECS, internal ALB, S3 + CloudFront (implementation shape in `DECISIONS.md` and `ARCHITECTURE.md`; ingress per ADR-0008) | MiniStack Lambda and ECS; Compose services where the emulator lags; Vite dev server | Handlers, container images, Terraform | Cold starts, scaling, ALB and CloudFront, throttling enforcement |
| Answer event stream | ElastiCache Serverless (Valkey) Streams in the VPC (ADR-0015, revised per A7) | Local Valkey container | Stream key shape, `XADD`/`XREAD`, `Last-Event-ID` resume, cancel key | Managed failover and in-transit encryption |
| Observability | CloudWatch and OTLP export (ADR-0017) | Compose OTel Collector, Jaeger, Prometheus, Grafana | OTel instrumentation, metric names, correlation ids | CloudWatch persistence, alarms, X-Ray persistence, access-log emission |
| Evaluation identity | Dedicated evaluation service account with role `ci-runner` (ADR-0018) | `eval-bot` password grant on the local-only `rag-eval-user` client | Token shape and role | The production service account |
| Backup and DR | Snapshot every 3 h to a passive in-boundary region, drills (ADR-0021) | Not run | Resource definitions only | Every part of backup, restore, and DR |

### Local concessions recorded by this profile

- **Keycloak `nbf`.** The local realm's `nbf` mapper is hardcoded to `0`, so the authorizer's `nbf` check is a no-op in the local profile. The production IdP issues a real `nbf` and the check is exercised there. The authorizer still validates `nbf` when it is present; no code path is disabled.
- **Browser presigned upload and `DenyNonVpceAccess`.** The browser uploads directly to S3 with a presigned PUT. In production the employee laptop is on the corporate VPN, and S3 requests resolve through the S3 gateway endpoint, so `aws:SourceVpce` is the S3 endpoint and the deny statement is satisfied without being weakened. Locally the statement sits behind `enforce_vpce = false` because the emulator has no endpoint ids. This is target behaviour, not a local change to the deny.
- **Answer event stream.** The local Valkey container realises the ElastiCache (Valkey) Streams decision of redesign A7; the key shape, `XADD`/`XREAD`, resume, and cancel semantics are identical.
- **Plain HTTP inside the Docker network.** ADR-0007's TLS requirement is realised as HTTP on the Compose network; every TLS-deny statement stays in the policies. This is a local stand-in under this ADR and changes no production decision.

### Profile boundary

The local profile is not a second architecture:

- It has no Level 1 or Level 3 drawings of its own. The code-layout Level 3 drawings (`architecture/c4/step*_lvl3_*`, which fix the three-layer code shape) are shared by both profiles and are technology-neutral; where a repository has two adapters they say `adapter chosen by profile: Bedrock | Ollama` for embeddings and `Bedrock | TEI` for reranking, while generation uses the same OpenAI-standard client in both profiles. Platform Level 3 drawings (`architecture/aws/`) stay AWS-specific.
- Its Level 2 drawings in `architecture/local/` are **realisation copies** of the AWS Level 2 drawings with only the stand-in boxes swapped. Every container, queue, and store keeps its production name. C0 records `architecture/local/` as a realisation-copy folder in `.claude/commands/create-c4.md` and `ARCHITECTURE.md` and permits production service names inside a realisation copy; target Level 2 drawings in `architecture/c4/` keep the generic-technology rule.
- Anything not built in v1 is marked `deferred` in `docs/v1-scope.md` and greyed in the local drawings. It is never described as a local choice.

## Well-architected assessment

| Pillar | Impact | Evidence and mitigation |
| --- | --- | --- |
| Operational excellence | positive | Designed for one command to start the profile (HR-7), with the `make` targets (only `make eval` is still missing) and the tracked env template in place; the same Terraform and handlers run in both profiles; the target stays the single reference; the C15 review is the pre-deployment control |
| Security | neutral | Synthetic data and no real credentials (HR-5). The controls are present and named: RS256 JWT validation with `iss`/`aud`/`exp`/`nbf`/`azp` (ADR-0011), least-privilege IAM policies with a permission boundary, KMS encryption at rest, S3 and endpoint policies that deny non-TLS and non-VPCE access, Secrets Manager for client secrets, WORM audit (ADR-0016), fail-closed entitlements, and one LLM egress path where only the LLM egress subnets carry a default route and the caller groups allow 443 only to the approved LLM CIDRs. The emulator enforces IAM, routing, and endpoint policies only partly, so those are checked by code review, TFLint, and the C15 review (see `SECURITY.md` for the baseline) |
| Reliability | neutral | A development environment, not a service-level target. HA, backups, RTO ≤ 8 h and RPO ≤ 3 h are production concerns recorded in ADR-0021 and are not exercised locally (matrix row: Backup and DR) |
| Performance efficiency | negative | CPU-only local models do not reproduce production latency. Locally, time to first token is measured and reported, never gated; NFR-01's P95 ≤ 3 s is gated only on production models |
| Cost optimization | positive | Zero cloud spend for development and review; the emulator replaces a metered development account. A unit-economics figure is N/A because the profile has no metered cost |
| Sustainability | positive | No cloud capacity for development; one laptop-sized footprint |

## Simplification check

- Components removed, merged, or deferred: the development AWS account, hosted CI evaluation, production networking enforcement, and any second local design. The profile adds no new architecture, one ADR, and one drawing folder.
- Simplest viable option considered: Option A (LocalStack Hobby) is simpler administratively, but it fails HR-2 (it requires an account) and HR-6/SR-1 (the free tier does not cover the OpenSearch data plane, the local model service, and ECS).
- Why the chosen option is no more complex than necessary: MiniStack replaces the emulator service set in one container, and Compose covers only the services AWS does not provide at all (identity, local models, the reranker, NER, observability).

## Consequences

- **Positive:** the code, contracts, stores, queues, security rules, and evaluation method are exercised end to end at zero cost; NFR-04's private-deployment path is demonstrated with self-hosted models; every local difference is recorded once and linked.
- **Negative:** the emulator does not enforce IAM or networking, so those controls are proved by review and static analysis; local model quality and latency are not production-representative and must not be read as evaluation results against the production target.
- **Follow-ups:**
  - **Major, owner: infrastructure.** The production OpenSearch domain is recorded as a deferred target-state item in `docs/v1-scope.md`; local stays the Compose service.
  - **Major, owner: operations.** The C15 review — the pre-deployment checklist that re-checks, against a real AWS environment, routing and endpoint policies, security groups, IAM, private API reachability, TLS, throttling, access logs, X-Ray, cold starts and scaling, managed Valkey failover, CloudWatch alarms, production-model quality and latency, production risk-classifier load and EVAL-05, the production evaluation service account, backup and restore, and DR — is the interim control until the first deployment. C0 records it in `docs/v1-scope.md`.
  - **Major, owner: architect.** A first production deployment supersedes this ADR with the deployment's own record.
  - **Major, owner: backend.** With the local tier always standard, the low-tier generation path, the stage-2 evidence check, and the one-step escalation are exercised only by unit tests with fakes; the C15 review must include the production classifier load and the EVAL-05 measurement before the low tier is trusted.
  - **Minor, owner: infrastructure.** Only `make eval` of the repository targets used by the gates (`bootstrap`, `lint test`, `tf-check`) is missing; until it lands, HR-6's same-evaluation-method claim and HR-7's reproduce-a-run claim are targets, not verified properties.

### What only a real AWS profile can prove

Routing and endpoint policies, security-group enforcement, IAM enforcement, private API reachability, TLS transport, throttling enforcement, access-log emission, X-Ray persistence, cold starts and scaling, managed Valkey failover, CloudWatch persistence and alarms, production-model answer quality and latency, production risk-classifier load and EVAL-05, the production evaluation service account, backup and restore, and multi-region DR. Until the first deployment, the C15 review is the interim control for these; the profile never claims them.

## Diagram

The local profile's Level 2 realisation copies are the four `architecture/local/local_step*_lvl2_*` drawings, created in C0 by `/create-c4` and versioned with their AWS sources. They are copies of the AWS Level 2 drawings in `architecture/aws/` with only the stand-in boxes swapped; every container, queue, and store keeps its production name. This ADR has no Level 1 drawing of its own: the system context is unchanged.
