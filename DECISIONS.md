# Decisions

v1 implementation choices, scope cuts, and planned ADR/drawing revisions. Accepted high-level
decisions live in [ADR/README.md](ADR/README.md); this file records the v1 implementation choices
the ADRs leave open and the revisions C6 applies. If an ADR and this file disagree, the ADR wins.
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
DeepSeek through one OpenAI-standard chat-completions API: `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`; the DeepSeek endpoint is the full-system target, while local development uses Ollama with a small model (for example `llama3.2:3b`) through the same OpenAI-compatible client
Approved DeepSeek endpoint through the single egress path
One client for local and production; no provider-specific SDK; the judge in C7 is a different model family; local small-model quality is reported, not gated against cloud-scale results
Chat file selection
`QuestionRequest.fileIds[]` filters both BM25 and k-NN by `docId`; empty means all entitled files
Same
Answers only from selected files
Glossary
DynamoDB `rag-glossary` + `seed_glossary.py`; query prep expands acronyms into BM25 and embedding text
Same
Domain acronyms improve recall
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
As in the level 3 drawings
Identity
Keycloak ≥ 26.2 container, realm rag, standard token exchange (RFC 8693) for on-behalf-of tokens
Corporate OIDC identity provider
Real JWTs, JWKS and token exchange
Answer event stream
ElastiCache (Valkey) Streams, one stream per message id
ElastiCache Serverless (Valkey) in VPC
Replaces MSK (see the planned revisions below)
Backend language
Python 3.12, uv, Pydantic v2, aioboto3, httpx, PyJWT, OpenTelemetry SDK, pytest + respx + hypothesis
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
Evaluation boards
`/evaluation` page with run history, metric cards (Recall@5/10, MRR, nDCG@10, RAG triad), and activity table
Same
Visible quality and cost
Observability
OpenTelemetry SDK → OTel Collector → Jaeger (traces) and Prometheus + Grafana (metrics) in Docker Compose
CloudWatch / OTLP export
ADR-0017
Lint and tests
ruff + mypy (strict) + pytest for Python; ESLint + tsc --noEmit + Vitest for UI; terraform fmt, validate, TFLint with the AWS ruleset
Same
Required by the CI section

**LLM access:** the answer worker and the evaluation judge call the approved OpenAI-standard
chat-completions endpoint(s); in the full-system target the answer model is DeepSeek and the judge
is a different model family. Production uses a dedicated egress proxy/NAT restricted to those
endpoints; local development uses Ollama with small models (for example `llama3.2:3b` for answers,
a different family for the judge) on `localhost:11434` and needs no internet egress. This is the
single documented internet-egress exception; no other component reaches the public internet.

**UI constraint:** the UI is ultra-simple — no client-side cache and no `localStorage`,
`sessionStorage`, IndexedDB, Cache API, or service worker. Auth state may use the OIDC library's
in-memory store or an HttpOnly auth cookie; nothing else persists. React state is in memory only.

## Scope cuts and simplifications

Everything below is a conscious cut, not an oversight. Each cut keeps the interface of the full design, so a later chunk can replace the stub without touching callers. Record each one in docs/v1-scope.md (created in C1) and keep that file current.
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
VPC, private subnets, VPC endpoints, no NAT, private API
Terraform creates all of it, but the emulator doesn't enforce routing, security groups or endpoint policies
Checked by TFLint rules and the release review; proved only on real AWS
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
ADR-0011 amendment (see the planned revisions below)
Orchestration (ADR-0002)
Step Functions
Event-driven Lambda orchestrator with a DynamoDB processing record, as in AWS level 2 v15
ADR-0002 amendment (see the planned revisions below)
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
make eval + Markdown report
Console UI
Private tenants (NFR-04)
Self-hosted open-weight model in VPC
Not built; the model routing table has the slot
SageMaker endpoint
CI evaluation gate (EVAL-04, ADR-0018)
Blocking gate in CI on every change
The gate runs locally with make eval, because GitHub Actions has no stack. CI runs the evaluation code's unit tests only
ADR-0018 amendment (see the planned revisions below)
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
Citation passage view (FR-05)
Passage shown rehydrated for entitled users
GET /chunks/{chunkId} returns the redacted text with placeholders; only the streamed answer is rehydrated
Rehydrate passages through the registry for entitled users
Evaluation user
CI identity asks through the pipeline as an evaluation user
Keycloak standard token exchange can't impersonate, so the runner gets eval-bot's token with the password grant on a dedicated local-only client rag-eval-user
Service account with a dedicated evaluation role in prod

## Planned ADR and drawing revisions

These conflicts exist in the repo today or are created by the v1 decisions. The chunk that first
needs a row applies it before that code; C6 applies the DeepSeek row (A1). Each row names the file
to edit and the new wording to adopt.
#
Where
Conflict
Change to make
A1
ADR-0001, step3_lvl2_v8, lvl1_v5, answer worker level 3
Invented models (Atlas-70B, Atlas-8B, Meridian-72B) with invented scores and prices
Replace with one OpenAI-standard chat-completions client backed by DeepSeek: `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`. Remove provider-specific model hosting; turn the benchmark table into "target" columns. The judge in C7 uses a different model family
A2
ADR-0009, step 2 drawings, retrieve level 3
Invented embedding model Nebula-embed-v3
amazon.titan-embed-text-v2:0 at 1024 dims on AWS, bge-m3 (1024) locally. Add: vectors from different models are never mixed; each environment builds its own index
A3
ADR-0014, retrieve level 3
Invented reranker Nova-rerank-v2
Bedrock Rerank amazon.rerank-v1:0 on AWS, BAAI/bge-reranker-v2-m3 on TEI locally. Keep the 300 ms timeout as the AWS value; make it a setting (RERANK_TIMEOUT_MS, local default 2000)
A4
ADR-0010
"Hybrid retrieval over three stores" with a separate keyword index and SQL label
AWS realisation: one OpenSearch index holds text (BM25) and vectors (k-NN). Two queries with identical filters run in parallel; fusion stays in application code (RRF, k = 60). The DynamoDB chunk store stays the text source of truth. Fix the [sql] BM25 search label to [https] BM25 query
A5
ADR-0002 vs aws_step1_lvl2_v15
ADR says Step Functions on AWS; the AWS drawing uses a Lambda orchestrator with a DynamoDB processing record
Follow the drawing. Amend ADR-0002's AWS realisation: "event-driven Lambda orchestrator; state in rag-temp-meta; retries and DLQ from SQS". The reason is that emulator support for Step Functions service integrations is unverified and the drawing is the newer source
A6
ADR-0011, every level 3 "Open (1)"
On-behalf-of token transport undecided; ingestion has no user token
Record: the OBO token travels as the SQS message attribute Authorization, audience-bound to the next hop, with a 15-minute lifetime. Ingestion hops use the rag-ingest service identity, with the uploader id in the message body. The evaluation runner uses rag-eval with role ci-runner (client credentials)
A7
ADR-0015, aws_step3_lvl2_v6
Answer events on Amazon MSK; the emulator's MSK support is unverified, and Kafka is heavy for one stream per question
Replace rag-answer-events-prod [Amazon MSK] with ElastiCache (Valkey) Streams: key answer:{msgId}, XADD per event, MAXLEN ~ 2000, TTL 1 h. SSE id = stream entry id, so Last-Event-ID resumes with XREAD. Cancel = key cancel:{msgId}
A8
AWS level 2 steps 1–3 vs every level 3
Redrive after 5 failed receives vs max 3 receives
Use maxReceiveCount = 3 everywhere; update the legend text of the AWS drawings
A9
AWS level 2 steps 1–3
Queues drawn as standard SQS, while level 3 uses dedup ids
Every queue filled by code is FIFO (.fifo), with MessageGroupId = docId (ingestion) or msgId (questions) and the dedup id from level 3. The two queues fed by EventBridge rules (rag-file-reg, rag-indexing) stay standard with idempotent consumers. Update the queue names in the drawings to match the queue table in ARCHITECTURE.md
A10
aws_step2_lvl2_v4
"SendMessage (chunk ids + vectors)" breaks the ids-only rule (ADR-0002) and can exceed the 256 KB SQS limit
Message carries chunk ids only; the index writer reads vectors from the embedding cache
A11
ADR-0003 and ADR-0005 diagrams vs step1_lvl2_v10 and the PII level 3
ADRs show redaction, then chunking; level 2 and level 3 chunk in the extractor, then redact the chunk text
Follow level 2 and level 3. Redraw the two ADR mermaid diagrams: extractor (extract + chunk) → PII redaction → processed store
A12
ADR-0013, answer worker level 3 "Open (1)" and "Open (3)"
Second LLM pass vs NLI model for claim verification; no home for the NLI model
Decide NLI: cross-encoder/nli-deberta-v3-xsmall exported to ONNX, stored under nli/ in rag-classifier-models. The repository contract stays verify(claims, passages)
A13
ADR-0016, every AuditRepository
"Insert-if-absent" has no mechanism
S3 conditional write: PutObject with If-None-Match: * on key audit/{tenant}/{yyyy}/{mm}/{dd}/{msgId or docId}/{stage}/{seq}.json; HTTP 412 means already written, which counts as success
A14
ADR-0018, EVAL-04
Blocking gate in CI needs the running system
Add a "v1 realisation": the gate runs with make eval against the local stack and writes reports/eval/<runId>.md. CI keeps unit tests only until a hosted test environment exists
A15
Evaluation level 3 "Open (1)"
CI start by queue or HTTP
Queue only in v1: make eval sends eval.run.requested; no HTTP route
A16
ADR-0007
TLS 1.2+ for all traffic
Add a local-only exception: plain HTTP inside the Docker network; TLS everywhere on AWS (aws:SecureTransport deny statements stay in the policies)
A17
ADR-0022 (Proposed)
Two-stage risk tiers
Implement stage 1 rules + stage 2 classifier; keep the status "Proposed" until EVAL-05 is measured. Add docClass (general, regulated, client) to the document record, chunk metadata and the index. Align the Atlas-8B/Atlas-70B references with A1's model families
A18
step3_lvl2_v8, aws_step3_lvl2_v6, aws_step1_lvl2_v15
Items v1 adds that no drawing shows
Add to the drawings: table rag-questions (message owner, read by the edge); BFF route GET /chunks/{chunkId} (citation passage, ACL-checked); one ECS cluster in the shared block; a tenant claim on service-account tokens. In the step 3 retrieve text, rename "allowed roles" to "allowed ACL groups", matching the ACL metadata of ADR-0011
