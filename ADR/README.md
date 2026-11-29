# Architecture Decision Records

The list of high-level architecture decisions for this project. Each ADR records one platform-agnostic decision, the options considered, the well-architected trade-offs, and the consequences accepted.

ADRs are for decisions that change the flow or create lasting commitment: retrieval architecture, grounding and citation model, tenancy and permissions, audit, evaluation, deployment topology class, a major library class, a SaaS category. Implementation detail and specific cloud service choices belong in the C4 drawings in [c4-architecture/](../c4-architecture/), not here.

## Index

| ADR | Decision | Scope | Status | Date |
| --- | --- | --- | --- | --- |

_No decisions yet. Run `/create-adr` to start._

## Candidate decisions

Candidates for future ADRs, drawn from the C4 Level 1 and Level 2 flows. They are not decisions: each becomes an ADR only through `/create-adr`. The proposed directions align with what the current drawings already assume, so the first ADR rounds confirm and formalize the architecture rather than redesign it. The columns are: the decision title, what the ADR document would lay down, and the proposal to evaluate first.

| Title | What the ADR would lay down | Proposed direction |
| --- | --- | --- |
| LLM hosting and selection for answer generation | Which model class serves answer generation; hosted API vs self-hosted/private endpoint (NFR-04); streaming support; outage fallback chain; a cheaper model for low-risk queries (NFR-07); context-window fit (NFR-08) | One primary hosted LLM with streaming behind the answer worker; a cheaper secondary model for low-risk queries; self-hosted endpoint as an equivalent option per platform; no model-specific code outside the generation module |
| Embedding model and dimension policy | One corpus-wide embedding model; dimension size; content-hash caching of embeddings (NFR-07); language coverage; re-embedding procedure on model change | A single embedding provider behind the embedding-worker interface; embeddings cached by content hash in the chunk store; a documented corpus re-embedding run for model swaps |
| Reranker selection | Cross-encoder vs bi-encoder; top-N candidate count; latency budget inside the P95 ≤ 3 s target (NFR-01); behavior on reranker timeout | Cross-encoder over the top-N hybrid candidates with a strict timeout; on failure, degrade to retrieval order so answers remain possible |
| Hybrid retrieval engine and index topology | The three stores the drawings already show (vector DB, keyword index, chunk store); fusion strategy; query-time ACL filtering (FR-04); index rebuilds | Keep the three stores; BM25-style keyword search for exact regulatory terminology plus vector search for paraphrase, fused before the rerank; permission filters applied at query time |
| Ingestion orchestration: workflow engine vs custom orchestration service | The orchestrator-worker pattern of step 1; long-running pipelines; retries, dead-letter handling, idempotent file registration; event-driven hand-off to step 2 | Managed workflow engine (Step Functions / Durable Functions) on the cloud platforms, an equivalent coordinator on Kubernetes; orchestration stays workflow definitions, not application code |
| Transformation worker model | Worker-per-format (pdf, docx, html, text, ocr); OCR fallback when the text layer is missing; PII redaction inside the pipeline before embedding (NFR-03); quarantine for malformed or poisoned documents | Stateless workers per format on a shared queue with a DLQ; OCR only as fallback; redaction as a pipeline stage between extraction and chunking; quarantined documents raise an audit event |
| Chunking strategy | Hierarchical chunking per step 1; adaptive strategy per document type (FR-02); sliding-window overlap only where structure is weak (NFR-08); parent-child links for citations | Hierarchical chunks with parent-child references and citation anchors; strategy chosen at document registration by type; overlap only where structure is weak |
| Query-time permission enforcement | Where entitlements are resolved; how the Geneva adviser can never retrieve Zürich private-banking documents (FR-04); tenant isolation; rejecting client-supplied permissions | Server-side entitlement resolution from the identity provider/directory at query time; ACL metadata stored with every chunk; every retrieval path filters before rerank; client-supplied permissions never trusted |
| Streaming transport: SSE vs WebSocket | The edge streaming service streaming answers directly to the browser over SSE, bypassing the gateway and BFF (step 3); the 30 s idle timeout; JWT validation at the edge | SSE over HTTP/2 for the one-way answer stream; the edge service validates the JWT against the IDP public key and checks quota itself; WebSocket rejected — no bidirectional need, more state |
| Encryption at rest and in transit | Encryption of every store (raw, temp, processed, vector, keyword, metadata, audit); TLS for all traffic including service-to-service; key management | Envelope encryption with platform-managed keys (KMS / Key Vault) for all stores; TLS 1.2+ everywhere; server-side encryption on object storage; no plaintext documents or PII tokens at rest |
| Network access to the web app: VPN / private-only ingress | Whether the web app is publicly reachable; VPN or private-link access for employees; WAF and rate limiting at the gateway; interplay with corporate identity | Private-only access: the app is reachable only through corporate VPN or private network ingress, never the public internet; IDP SSO (OIDC) with MFA; WAF kept at the gateway as defense in depth |
| PII redaction and re-hydration model | What gets redacted before embedding and model calls (NFR-03); deterministic pseudonymization; where the token map lives; re-hydration only for entitled users (step 3 answer path) | Deterministic pseudonymization with the token map inside the tenant boundary; redaction before every embedding and model call; re-hydration only in the browser-side rendering layer for entitled users |
| Audit and provenance model | What every answer logs (sources, requester, model/prompt versions — FR-07); intake audit at the BFF and final audit at the answer worker; immutable storage; retention; SIEM export | Append-only WORM audit store with structured events per query (intake, retrieval, generation, citations, tokens, cost); export to the corporate SIEM; retention and deletion defined by policy |
| Observability, token accounting, and monitoring | End-to-end tracing from intake to answer; per-query token and cost accounting (NFR-07); golden signals and trend alerts (step 4); error budgets | OpenTelemetry-compatible traces with one correlation ID per question; per-query cost, latency, and quality metrics in the monitoring stack; alerts on error budgets, quota exhaustion, and retrieval outages |
| Evaluation harness and CI regression gate | The 100-question golden set; RAG triad metrics (EVAL-01 to EVAL-03); a blocking CI gate on prompt and retrieval changes (EVAL-04); online evaluation feeding the regression set | Offline evaluation in CI with a blocking gate for every prompt or retrieval change; a nightly full run; user feedback and sampled judge scores grow the regression set; ablations recorded per step 4 |
| Budget, quota, and graceful degradation | Token-bucket throttling (NFR-02); per-user and per-tenant quotas; degradation to retrieval-only answers when the budget is exhausted; quota checks at the BFF and the edge (step 3) | A quota service consulted at BFF intake and again at the edge before streaming; retrieval-only mode as the documented degradation path; quota events flow into audit and monitoring |
| Guardrails and prompt-injection defenses | Input and output filtering; instruction hierarchy; where guardrails sit in the question path (NFR-06) | Layered guardrails: input classifier at query preparation, instruction hierarchy in the prompts, output validation before streaming; every guardrail decision logged to the audit store |
| Data residency and deployment topology class | EU or Swiss residency (NFR-03); single-region with a recorded DR posture; the three deployment targets (AWS, Azure, Kubernetes) as capability-equivalent sets | Residency-pinned regions (EU/Switzerland); one region per deployment with a recorded DR decision per platform; platform realisations stay capability-equivalent, differences recorded in the Level 3 drawings |

## Conventions

- Create ADRs only through `/create-adr`. Do not write or edit an ADR directly.
- One decision per file: `NNNN-short-kebab-title.md`.
- Numbers are sequential, four digits, and never reused. The command takes the highest existing number plus one.
- Status values: `Proposed`, `Accepted`, `Superseded by ADR-NNNN`, `Deprecated`.
- High-level ADRs use `Scope: Cross-cutting`. Platform-specific service choices are recorded in the C4 Level 3 drawings and their notes, not as high-level ADRs.
- Accepted ADRs are immutable. Reverse or change a decision with a new ADR that supersedes the old one.
- Reference requirement IDs from [REQUIREMENTS.md](../REQUIREMENTS.md).
- Every ADR includes a `## Well-architected assessment` covering operational excellence, security, reliability, performance efficiency, cost optimization, and sustainability, plus a `## Simplification check`. Mark a pillar `N/A` with a reason; do not omit it.
- Material gaps found during the assessment become follow-ups with a severity and owner.
- The ADR template lives in [.claude/commands/create-adr.md](../.claude/commands/create-adr.md). There is deliberately no separate template file.
- The command updates this index and the decision register in [ARCHITECTURE.md](../ARCHITECTURE.md) in the same change that adds an ADR.

## Drawings

C4 diagrams do not live in this folder. They are owned by `/create-c4` and stored in [c4-architecture/](../c4-architecture/) as draw.io XML, following the standard in [.claude/commands/create-c4.md](../.claude/commands/create-c4.md).

- A high-level, system-wide ADR links the confirmed C4 Level 1 or Level 2 drawing it explains once `/create-c4` has produced it (for example `step3_lvl2_v4_retrieve-generate-stream.drawio`). If none exists yet, the ADR names the drawing `/create-c4` must create. Do not embed C4 XML in the ADR.
- A non-C4 decision sketch may be inline in the ADR as a fenced `xml` block containing a complete `<mxfile>` document, or a sidecar `NNNN-<drawing-name>.xml` linked from the ADR, with a render `NNNN-<drawing-name>.png` only when it exists.
- Never commit a PNG without its XML source or claim a render that does not exist.
- C4 Level 3 drawings are platform-specific. They live in `c4-architecture/`, are named `lvl3_v<K>_<technology>_<drawing_name>.drawio`, and are produced by the platform architect after Levels 1 and 2 are confirmed. `/create-adr` does not create them.

## Who owns ADRs

- `/create-adr` — creates high-level, platform-agnostic ADRs and runs the full create → review → fix loop.
- `/create-c4` — owns C4 Levels 1 and 2, the draw.io standard, the `c4-reviewer` loop, the user confirmation gate, and the C4 index.
- `adr-reviewer` — read-only review of ADRs, invoked by `/create-adr` at every round.
- `c4-reviewer` — read-only review of C4 drawings, invoked by `/create-c4`.
- `architect-aws`, `architect-azure`, `architect-k8s` — platform advice and C4 Level 3 drawings. They do not create or edit high-level ADRs, Level 1, or Level 2.

The platform architects also advise: they review the current design against their platform well-architected framework, find gaps, propose simplifications, and assess security, cost, reliability, operations, performance, and sustainability. Findings that require a high-level choice are routed back to `/create-adr`; the rest become follow-ups.

## Review gate

`/create-adr` loops with `adr-reviewer` until no **Blocking** or **Major** findings remain. Minor findings can be fixed, recorded as follow-ups, or waived by the user. Only then does the command ask for acceptance; the status becomes `Accepted` only with explicit user approval.

C4 drawings have a separate gate in `/create-c4`: `c4-reviewer` (mechanical checklist and semantic review), fix loop, then explicit user confirmation. The reviewer's `Accept` is not user confirmation.
