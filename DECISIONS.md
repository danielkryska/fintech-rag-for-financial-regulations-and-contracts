# Decisions

v1 implementation choices and scope cuts. Accepted high-level decisions live in
[ADR/README.md](ADR/README.md); this file records the v1 implementation choices the ADRs leave
open. If an ADR and this file disagree, the ADR wins.
The local, gitignored working plan under `docs/plans/v1/` is a working copy; this file is the
committed reference.

**Scope note:** ADR-0020 keeps AWS, Azure, and Kubernetes as capability-equivalent targets. v1
implements AWS only and emulates it locally; the Azure and Kubernetes drawings remain the target
state. This is a delivery scope cut, not a change to ADR-0020.

## Fixed decisions for v1

Detailed store configuration is in [ARCHITECTURE.md](ARCHITECTURE.md); this table records the choice.

v1 is AWS only. Every enterprise feature in the drawings runs for real (PII redaction and rehydration, OIDC with on-behalf-of tokens, claim verification and risk tiers, WORM audit, quotas), but only along one happy path. That path uses one tenant, one document format (PDF with a text layer) and one question flow from upload to cited, streamed answer.
Area
v1 choice
AWS (prod) equivalent
Why
Cloud emulator
MiniStack (MIT, no account), one container on port 4566, Docker socket mounted, OPENSEARCH_DATAPLANE=1
Real AWS, eu-central-1
LocalStack needs an account since March 2026; MiniStack is free and covers the services below
Infrastructure as code
Terraform ≥ 1.10, AWS provider ≥ 6.x, S3 backend with use_lockfile = true
Same code, envs/prod
One codebase; native S3 locking, no DynamoDB lock table
Keyword + vector search
OpenSearch 2.x (Apache 2.0), one chunk index for BM25 and k-NN; the same engine is the v1 vector store
Amazon OpenSearch Service in VPC
Not Elastic-licensed; one engine serves both paths of ADR-0010
File name search
OpenSearch `rag-files` index over filename, populated from DynamoDB metadata; DynamoDB remains the source of truth
Amazon OpenSearch Service in VPC
Files page search by name; no S3 listing
File CRUD
`POST`/`GET`/`PATCH`/`DELETE /documents`; delete archives, never hard-deletes
API Gateway + Lambda + S3 + DynamoDB
ADR-0006 archival; S3 private
LLMs
Ollama through its OpenAI-compatible endpoint (LLM_BASE_URL): standard tier qwen2.5:7b-instruct, low tier llama3.2:3b, judge gemma2:9b
The approved DeepSeek endpoint through the OpenAI-standard chat-completions API
One OpenAI-standard client in both profiles (ADR-0023)
Chat file selection
`QuestionRequest.fileIds[]` filters both BM25 and k-NN by `docId`; empty means all entitled files
Same
Answers only from selected files
Glossary
DynamoDB `rag-glossary` + `seed_glossary.py`; query prep expands acronyms into BM25 and embedding text
Same
Domain acronyms improve recall
Evaluation boards
`/evaluation` page with run history, metric cards (Recall@5/10, MRR, nDCG@10, RAG triad), and activity table
Same
Visible quality and cost
Embeddings
bge-m3 (1024 dims) in Ollama
Bedrock amazon.titan-embed-text-v2:0, 1024 dims
Matches the 1024-dim policy of ADR-0009
Reranker
Hugging Face Text Embeddings Inference (TEI, Apache 2.0) serving BAAI/bge-reranker-v2-m3
Bedrock Rerank API (amazon.rerank-v1:0)
Ollama has no cross-encoder endpoint
NER
Local ner-service container (FastAPI + spaCy xx_ent_wiki_sm, MIT, multilingual names for NFR-10)
SageMaker endpoint rag-ner-endpoint-prod
Private, no logging of inputs
Guard, risk and NLI classifiers
ONNX Runtime on CPU, models in the S3 model store with active.json + SHA-256
Same
As in the level 3 drawings. The risk classifier's ONNX path runs in production and in host unit tests; the emulated musl Lambda cannot load onnxruntime, so the local tier is always standard and audited `risk-unavailable` with `MODEL_UNAVAILABLE` (ADR-0023). The guard runs its rule pre-filter; the ONNX guard and NLI artifacts are not built in v1.
Identity
Keycloak ≥ 26.2 container, realm rag, standard token exchange (RFC 8693) for on-behalf-of tokens
Corporate OIDC identity provider
Real JWTs, JWKS and token exchange
Answer event stream
ElastiCache (Valkey) Streams, one stream per message id
ElastiCache Serverless (Valkey) in VPC
Replaces MSK (revision A7 below)
Backend language
Python 3.12, Poetry, Pydantic v2, aioboto3, httpx, PyJWT, OpenTelemetry SDK, pytest + respx + hypothesis
Same
Level 3 standard libraries
PDF parsing
pdfplumber (MIT) on pdfminer.six (MIT)
Same
PyMuPDF is AGPL; avoid it
Token counting
tiktoken cl100k_base (MIT) as the budget counter
Same
One counter for chunking and prompt budgets
UI
React 18 + TypeScript + Vite, oidc-client-ts (PKCE), @microsoft/fetch-event-source for SSE with a bearer header, MSW for mocks, Vitest + Testing Library
S3 + CloudFront, private
Simple, typed, mockable
Observability
OpenTelemetry SDK → OTel Collector → Jaeger (traces) and Prometheus + Grafana (metrics) in Docker Compose
CloudWatch / OTLP export
ADR-0017
Lint and tests
ruff + mypy (strict) + pytest for Python; ESLint + tsc --noEmit + Vitest for UI; terraform fmt, validate, TFLint with the AWS ruleset
Same
Required by the CI section

**LLM access:** the answer worker, the retrieve-rerank worker's single query rewrite, and the
evaluation judge call the approved OpenAI-standard chat-completions endpoint(s); in the full-system
target the answer model is DeepSeek and the judge is a different model family. Production uses a
dedicated NAT egress (one internet gateway and one NAT gateway per AZ) restricted to those
endpoints; local development uses Ollama with small models (for example `qwen2.5:7b-instruct` for
standard-tier answers and `llama3.2:3b` for low-tier answers, a different family for the judge) on
`localhost:11434` and needs no internet egress. This is the single documented internet-egress
exception; no other component reaches the public internet.

**UI constraint:** the UI is ultra-simple — no client-side cache and no `localStorage`,
`sessionStorage`, IndexedDB, Cache API, or service worker. Auth state may use the OIDC library's
in-memory store or an HttpOnly auth cookie; nothing else persists. React state is in memory only.
The OIDC library's `InMemoryWebStorage` holds tokens and PKCE state; the popup callback and the
silent-renew iframe notify the opener or parent, which never navigates, so both flows work from
memory and no browser store is touched.

## Scope cuts and simplifications

Everything below is a conscious cut, not an oversight. Each cut keeps the interface of the full design, so a later chunk can replace the stub without touching callers. Each is recorded in [docs/v1-scope.md](docs/v1-scope.md); keep that file current.
Area
Full design
v1
Follow-up
Formats (FR-01)
pdf, docx, html, text and OCR workers
PDF with a text layer only. Other formats and PDFs without text are quarantined with reasons UNSUPPORTED_FORMAT_V1 and OCR_REQUIRED_V1.
Add a worker per format on its own queue (ADR-0003)
Tenancy
Many tenants, row-level security
One tenant acme; tenant is still a mandatory field and filter everywhere
Second tenant + isolation tests
Roles and groups
Directory-driven entitlements
Keycloak groups /acme/geneva, /acme/zurich and roles user, records-admin, engineer, ci-runner
Directory sync
Network enforcement
VPC, private subnets, VPC endpoints, private API; the single production LLM egress exception is one internet gateway and one NAT gateway per AZ with public and private LLM egress subnets, allowing 443 only to the approved endpoints (ADR-0001)
Terraform creates all of it, but the emulator doesn't enforce routing, security groups or endpoint policies
Checked by TFLint rules and the C15 review; proved only on real AWS
IAM enforcement
Least privilege
Policies written per function; the emulator enforces IAM only partly
Same as above
Private ingress (ADR-0008)
Client VPN, WAF, private API Gateway
API Gateway REST with endpoint type PRIVATE in Terraform; locally reached on localhost. No VPN, no WAF
Real AWS only
Web hosting
S3 + CloudFront
Vite dev server locally; Terraform creates the S3 assets bucket only
CloudFront module
Ingestion identity
Workflow engine acts on behalf of the uploader
Ingestion hops use the service identity rag-ingest (client credentials). The uploader's id travels in the message; there is no stored user token
ADR-0011 amendment (item A6)
Orchestration (ADR-0002)
Step Functions
Event-driven Lambda orchestrator with a DynamoDB processing record, as in AWS level 2 v16
ADR-0002 amendment (item A5)
Archival, backup, DR (FR-09, NFR-09, ADR-0021)
Glacier archive, AWS Backup every 3 h, second region
Not built. Object Lock retention is on; nothing is deleted
Backup module, restore drill
SIEM export (ADR-0016)
Continuous export
Audit objects only; export Lambda not built
rag-audit-export Lambda
Online evaluation (ADR-0019)
5% sampled judge, drift alerts
Feedback endpoint and table only (FR-08)
Quality sampler
Evaluation console
Separate SPA
Planned `make eval` (C7 target) + Markdown report
Console UI
Private tenants (NFR-04)
Self-hosted open-weight model in VPC
Not built; the model routing table has the slot
SageMaker endpoint
CI evaluation gate (EVAL-04, ADR-0018)
Blocking gate in CI on every change
The gate will run locally with make eval (target pending, C7), because GitHub Actions has no stack. Until that target lands, CI runs the evaluation code's unit tests only
ADR-0018 amendment (local realisation, ADR-0023)
Latency (NFR-01)
P95 time to first token ≤ 3 s
Not measurable on a CPU laptop with local 7B models; measured and reported, not gated
Measure on AWS
Glossary admin
Managed glossary
Seeded from backend/tests/fixtures/glossary.json
Admin API
Manual review of ambiguous names
Reviewer queue
Masked as a review placeholder and counted in inReview (level 3 PII drawing, open point 3)
Review UI
PII redaction (ADR-0004)
Redaction before embedding and before every model call
Redaction is unconditional: the PII worker detects and replaces personal data with tenant-scoped placeholders before promotion, so the WORM `rag-processed` store and every downstream store hold placeholders only; there is no pass-through path
C4 wires the embed-and-index consumer
Citation passage view (FR-05)
Passage shown rehydrated for entitled users
GET /chunks/{chunkId} returns the redacted text with placeholders; only the streamed answer is rehydrated
Rehydrate passages through the registry for entitled users
Evaluation user
CI identity asks through the pipeline as an evaluation user
Keycloak standard token exchange can't impersonate, so the runner gets eval-bot's token with the password grant on a dedicated local-only client rag-eval-user
Service account with a dedicated evaluation role in prod

## v1 realisations

The Level 2 drawings show the target flow. These are the v1 realisation choices where the
implementation differs without changing an ADR; the ADR remains the source of truth.

Area
Target (drawing or ADR)
v1 realisation
Why
Promotion to the processed store
The Level 2 drawing assigns the move to the workflow engine
The `rag-temp-registration` worker copies the chunks to `rag-processed`, writes `manifest.json`, sets `PROCESSED`, writes the promotion audit, and publishes `FileProcessed`
The workflow engine is deferred (ADR-0002); ADR-0006 sets the WORM processed store and audit rules, and the promotion step already runs in that worker
Processing trigger
The Level 2 drawing triggers processing from a metadata-store change event
Registration sends `StepDone{REGISTER}` to `rag-orchestrator.fifo` with the `rag-ingest` service token
The event-driven orchestrator consumes `StepDone` events (ADR-0002); no metadata-store event source is built
Retry transition
The orchestrator owns every pipeline transition
`POST /documents/{docId}/retry` conditionally resets the processing record and re-enqueues the failed step directly; this is the recorded deliberate exception
A records-admin recovery action; recorded as the deliberate exception to orchestrator-owned transitions
Ingestion audit marker key
ADR-0016 records one key template for every audit writer: `audit/{tenant}/{yyyy}/{mm}/{dd}/{msgId or docId}/{stage}/{seq}.json`, written with `If-None-Match: *`
The ingestion promotion marker uses the deterministic flat one-shot key `audit/<tenant>/promotion/<docId>-v<version>.json`, written with `If-None-Match: *`; the object's presence is the replay marker
Same one-shot append-only semantics as ADR-0016; the key is deterministic per document version, so a redelivered promotion cannot duplicate the marker
Redaction audit key
ADR-0016 records one key template for every audit writer: `audit/{tenant}/{yyyy}/{mm}/{dd}/{msgId or docId}/{stage}/{seq}.json`, written with `If-None-Match: *`
The PII redaction worker writes one entry per document version at the deterministic key `audit/<tenant>/redaction/<docId>-v<version>.json` with `If-None-Match: *`; the object's presence marks the redaction audit as written
Same one-shot append-only semantics as ADR-0016; the per-version key stops a redelivered redaction from duplicating the entry
File routes and registration
The Level 2 drawings show the file-route BFF and registration as separate services
File routes and registration are consolidated into `rag-file-service-prod`; `rag-bff-prod` remains the step-3 query BFF
Deliberate v1 consolidation, consistent with the note in `architecture/c4/step1_lvl3_v1_file-service.drawio`
Orchestrator audit key variants
ADR-0016's single key template for every audit writer, written with `If-None-Match: *`
The orchestrator's quarantine entry uses the deterministic key `audit/<tenant>/quarantine/<docId>-v<version>.json` with `If-None-Match: *`, and progress entries use a timestamped key `audit/<tenant>/<stage>/<timestamp>-<docId>[-v<version>].json`
Same append-only contract as ADR-0016; the deterministic quarantine key stops a redelivered quarantine from duplicating the entry, while the timestamped progress key keeps successive progress records distinct
Permission change on an indexed document
The Level 2 drawing writes ACL/class with the index entry and shows no reindex path for a metadata edit
The file service reindexes: one conditional write to `INDEXING` with a pending flag, a `FileProcessed` event on the default bus, the coordinator re-plans the same batches, and the index writer reads the current ACL/class from `rag-documents` while the WORM manifest supplies the content hashes
The WORM manifest is immutable; the document record is the live permission source (ADR-0011), and the cache makes the reindex free of model calls
OpenSearch request signing
SECURITY.md records fine-grained access control with IAM role mapping on the managed domain
The local profile runs the OpenSearch container with the security plugin disabled (A16) and the clients send unsigned HTTP; the target clients add SigV4 signing at the first AWS deployment
ADR-0023 local profile; the deferred item is recorded in `docs/v1-scope.md`
Edge token usage accounting
Level 2 v9 gave the token counter to the edge; Level 2 v10 moves it to the answer worker
The answer worker commits usage idempotently by msgId; the edge only checks the quota bucket and never writes usage
One owner for accounting; the chunk assigns the final usage commit to the answer worker, and the edge check is read-only
Edge quota-store outage
ADR-0012 fails closed to retrieval-only when the quota service is unavailable
The edge streams the already-generated, quota-reserved answer and writes an audit entry; the second check is check-only and never a hard failure
The answer was generated and its quota reserved at intake; refusing it would waste the call and break the never-a-hard-failure rule
Budget-exhausted notice on the stream
The drawings leave the notice representation open
A `status` StreamEvent with code `budget_exhausted` accompanies the retrieval-only answer; no new event type is added
The stream event contract has one status code field, and the notice must not look like an error
Document classes (docClass)
The `Entitlements.classes` field is described as the document classes the caller may retrieve
v1 grants the all-class view (general, regulated, client) to every authenticated caller; the per-caller class restriction is the ADR-0022 stage-2 risk-tier work and arrives in C6 from the directory
The v1 directory has no per-caller class attribute and the happy path uses one tenant; recording the all-class view keeps the contract honest without a fail-open implication
Answer stream audit keys
ADR-0016 and the Level 3 edge drawing use one key template for every audit writer
The edge writes deterministic kind-based keys `audit/<tenant>/<yyyy>/<mm>/<dd>/<msgId>/stream/{open,close,cancel,quota_budget_exhausted,quota_unavailable}.json` with `If-None-Match: *`
Same one-shot append-only semantics as ADR-0016; the deterministic per-kind key stops a retried stream event from duplicating the record while each kind stays distinct
BFF intake, rejection and feedback audit keys
ADR-0016 records one key template for every audit writer: `audit/{tenant}/{yyyy}/{mm}/{dd}/{msgId or docId}/{stage}/{seq}.json`
The BFF writes intake, rejection and feedback entries through the shared audit repository at the deterministic keys `audit/<tenant>/intake/<timestamp>-<msgId|none>.json`, `audit/<tenant>/feedback/<timestamp>-<msgId>.json` (a rejection has no msg id)
Same one-shot append-only, counts-only semantics as ADR-0016; the timestamped key keeps successive actions distinct where no message id exists yet
Pre-parse rejection audit
The Level 2 drawing says the BFF writes the intake audit also for rejected requests
Business-path rejections are audited; a malformed proxy event or a missing bearer that fails before identity resolution is returned without an audit entry
Those paths have no reliable tenant or actor, and writing an unattributed record adds no provenance; the business-path rejections carry the reason code and actor
Edge keepalive cadence
The drawings say a keepalive every 10 s while `XREAD` blocks
The edge emits a keepalive after each `XREAD BLOCK 15000` returns, so the cadence is up to about 15 s
One blocking read loop; the ALB idle timeout is above 30 s, so there is no functional impact
