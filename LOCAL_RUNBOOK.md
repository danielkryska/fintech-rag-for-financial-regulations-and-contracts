# Local runbook

The local profile runs the same code, contracts, stores, queues, and security rules on local
stand-in infrastructure ([ADR-0023](ADR/0023-local-prototype-profile.md)). You need Docker (or
Podman), GNU Make, Python 3.12 with Poetry, and Node.js 22.

1. `make bootstrap` creates the gitignored `local/.env.local` with generated local secrets, and
   copies `ui/.env.example` to `ui/.env.local` when the UI file does not exist. `make up` runs it
   for you; run it first if you want to inspect the generated values.
2. `make up` starts MiniStack (AWS emulation), Keycloak, OpenSearch, the NER service, the TEI
   reranker, Valkey, the edge streaming service, and the observability stack (Jaeger, the OTel
   collector, Prometheus, and Grafana), and prints their endpoints.
3. Deploy the backend into MiniStack: `make tf-bootstrap` (one-time state bucket), then
   `make tf-network`, then `make tf-apply`. `make tf-apply` stages the Lambda dependencies, lets
   Terraform pack the handler and layer artifacts, and creates the API Gateway routes; it also
   creates the C5 question, quota, and feedback tables, the C6 glossary table and classifier-model
   bucket, and the five FIFO query queues with their DLQs (described under
   [Chat vertical slice (C5)](#chat-vertical-slice-c5)). Then run `make llm-secret` to write the
   local LLM API key from `local/.env.local` into the MiniStack secret, `make classifier-publish`
   to publish the classifier fixtures, and `make glossary-seed` once to load the versioned acronym
   fixture. `make identity-check`
   verifies the Keycloak realm, clients, and users, the `rag-bff` → `rag-pii-hydration` →
   `rag-query-prep` → `rag-retrieve` → `rag-context-builder` → `rag-answer` token-exchange chain,
   and the `rag-edge` audience on the browser token. It also creates the `rag-pii-map-local`
   entity registry and the `alias/rag-pii-map-local` key. Terraform supplies the local PII
   Lambda's `NER_URL`, `PII_MAP_TABLE`, and `PII_KEY_ALIAS` from `terraform.tfvars` and module
   outputs; `local/.env.local` carries the matching values for host-facing runs such as the
   integration tests.
4. Run the backend gates with `make lint` and `make test` (they also run the UI lint, type check,
   and tests when `ui/package.json` exists). `make test` runs the backend tests that are not
   marked `integration` (the unit and contract suites). `make smoke` runs the `smoke`-marked
   subset of the integration tests (cited answer, denial, cancel, rerank timeout,
   ingest-to-index/search) as the fast end-to-end path against the running stack from step 3;
   the full `pytest -m integration` suite stays the pre-merge run.
5. Run the UI dev server with `cd ui && npm install && npm run dev`, then open
   <http://localhost:5173>. `make bootstrap` already copied `ui/.env.example` to `ui/.env.local`;
   edit that file to override the defaults, then restart the dev server.

| Setting | Local default |
| --- | --- |
| API base URL (`VITE_API_BASE_URL`) | `terraform -chdir=infrastructure/envs/local output -raw api_local_invoke_url` |
| Edge base URL (`VITE_EDGE_BASE_URL`) | `http://localhost:8081` |
| OIDC issuer (`VITE_OIDC_ISSUER`) | `http://localhost:8080/realms/rag` |
| Client id (`VITE_OIDC_CLIENT_ID`) | `rag-web` |
| Mocks (`VITE_ENABLE_MOCKS`) | `true` (MSW mocks; set `false` to call the local BFF and edge) |

To drive the real stack instead of the MSW mocks, set `VITE_ENABLE_MOCKS=false` and set
`VITE_API_BASE_URL` to the Terraform output above, then restart the dev server. The edge default
matches the compose `EDGE_PORT`; change `VITE_EDGE_BASE_URL` only if you change that port. Both the
BFF and the edge service allow the Vite origin `http://localhost:5173`.

The OIDC issuer is the Keycloak realm `rag`; the local users, roles, and clients are described in
[local/keycloak/README.md](local/keycloak/README.md).

## Local services and ports

| Service | Local endpoint | Use it for |
| --- | --- | --- |
| MiniStack | <http://localhost:4566> | DynamoDB, SQS, S3, KMS, API Gateway, and the Lambda runtime |
| Keycloak | <http://localhost:8080> | Realm `rag`, users, clients, and token exchange |
| OpenSearch | <http://localhost:9200> | The BM25 and dense vector chunk index (performance endpoint on 9600) |
| Valkey | `localhost:6379` | Answer streams and cancel keys; password from `local/.env.local` |
| Edge streaming service | <http://localhost:8081> | SSE `GET /stream/{msgId}` and `POST /stream/{msgId}/cancel` |
| UI dev server | <http://localhost:5173> | Chat, Files, and Upload |
| NER service | <http://localhost:8000> | PII detection for ingestion and query hydration |
| Reranker (TEI) | <http://localhost:8090> | Cross-encoder `BAAI/bge-reranker-v2-m3` over the top-20 candidates |

## Chat vertical slice (C5)

A signed-in user asks a question in `/chat` (the default route), receives a streamed answer with
inline citations, can limit retrieval to selected indexed files, stop generation, open a cited
passage, and rate the answer. The browser calls the BFF for `POST /questions`,
`GET /chunks/{chunkId}`, and `POST /feedback`; it calls the edge service for the SSE stream and
cancel.

### Stores and queues

The C5 path uses these stores and queues, created by `make tf-apply` in MiniStack:

- DynamoDB `rag-questions-local` (question records with a one-day TTL), `rag-quota-local`
  (per-user and per-tenant token budgets), and `rag-feedback-local` (ratings keyed by message and
  user). The `rag-chunks-local` table is the chunk text and embedding cache the retrieval path
  reads.
- S3 `rag-audit-local`: the WORM audit bucket. Each stage writes counts and codes under
  `audit/<tenant>/<yyyy>/<mm>/<dd>/<msgId>/<stage>/`; the final answer entry records the model,
  prompt version, sources, tokens, cost, the tier and its reason codes, and the classifier and
  evidence versions.
- Five SQS FIFO queues, `rag-pii-hydration-local.fifo` → `rag-query-prep-local.fifo` →
  `rag-retrieve-local.fifo` → `rag-context-builder-local.fifo` → `rag-answer-local.fifo`, each with
  a matching `-dlq.fifo` and a redrive after three receives.
- Valkey stream `answer:{msgId}` (`XADD`, `MAXLEN ~ 2000`, one-hour TTL) and key `cancel:{msgId}`.
  The edge service relays the stream as SSE using the Valkey entry id as the SSE `id`, so a
  reconnect with `Last-Event-ID` resumes without replaying earlier events.
- C6 adds DynamoDB `rag-glossary-local` with the versioned acronym definitions that query prep
  expands into the BM25 and embedding text, and the shared `rag-classifier-models-local` bucket
  with `active.json` and the per-file artifacts the NLI verifier loads when enabled.
  `make glossary-seed` writes the glossary fixture and `make classifier-publish` writes the model
  fixtures.
- The local query-prep classifier cannot run the risk model, because the emulated musl Lambda has
  no onnxruntime wheel. Every decision is therefore tier **standard** and audited as
  `classifier_version=risk-unavailable` with the `MODEL_UNAVAILABLE` reason. Production loads the
  ONNX risk model from `rag-classifier-models`.

### Identity chain

Every hop exchanges the caller's token on behalf of the user (OBO): `rag-bff` →
`rag-pii-hydration` → `rag-query-prep` → `rag-retrieve` → `rag-context-builder` → `rag-answer`.
The browser's token also carries the `rag-edge` audience for the stream and cancel routes.
`make identity-check` performs each exchange and fails with the missing client or claim.

### Answer generation

The answer worker uses one OpenAI-standard chat-completions client in both profiles; there is no
other generation mode. Locally it calls Ollama; the Terraform answer module points `LLM_BASE_URL`
at `http://host.docker.internal:11434/v1`, host-facing runs use `http://localhost:11434/v1`, and
the standard and low tiers use `LLM_MODEL` and `LLM_LOW_MODEL`. The API key is read from Secrets
Manager through `LLM_SECRET_ARN` and cached for five minutes; the settings carry no LLM key.
Production points the same client at the approved DeepSeek endpoint. Unit tests inject a
deterministic client directly. The retrieve worker's single query rewrite uses the same client and
settings. Ollama is also required for the `bge-m3` embedding worker (next section); the Compose
`rerank` service serves the cross-encoder.

### Exercise the chat end to end

1. Start and deploy the stack: `make up`, `make tf-bootstrap` (first run only), `make tf-network`,
   `make tf-apply`, `make llm-secret`, `make classifier-publish`, `make glossary-seed`, then
   `make identity-check`.
2. Seed a document. Sign in as `rita` (the `records-admin` user in `/acme/geneva`; password
   `RAG_RITA_PASSWORD` in `local/.env.local`), open **Upload files**, choose a synthetic PDF from
   `backend/tests/fixtures/manual/pdfs/` (for example `m7-c4-multisection.pdf`; regenerate them
   with `make fixtures`), select the ACL group `/acme/geneva`, choose a doc class, and upload. The
   Files page polls until the ordinary ingestion and indexing path reaches `INDEXED`; only indexed
   files are offered to the chat. Upload is limited to `records-admin`; `alice` can chat but not
   upload.
3. Point the UI at the real stack. In `ui/.env.local`, set `VITE_ENABLE_MOCKS=false` and set
   `VITE_API_BASE_URL` from `terraform -chdir=infrastructure/envs/local output -raw
   api_local_invoke_url`; keep `VITE_EDGE_BASE_URL=http://localhost:8081`. Restart `npm run dev`
   after the change.
4. Sign out and sign in as `alice` (`/acme/geneva`) or `bob` (`/acme/zurich`) with the password in
   `local/.env.local` (`RAG_ALICE_PASSWORD` or `RAG_BOB_PASSWORD`). Chat opens at `/chat`.
5. Ask a question and press Enter or **Start**. The answer streams token by token; citation chips
   appear as the answer cites passages. Shift+Enter adds a line, and the counter enforces the
   2,000-character limit. Insufficient-context, retrieval-only (quota exhausted), declined, and
   stopped answers use distinct styles; `budget_exhausted` shows a notice.
6. Select one or more files in the **Files** selector on the chat page to limit retrieval to them;
   the page shows "Answering from selected files only." **Clear selection** returns to every file
   the user is entitled to see. The selector lists only indexed files the user's ACL groups can
   see; an entitled answer whose passages do not support the question uses the insufficient-context
   style.
7. **Stop** cancels the active answer: the UI aborts the stream and calls
   `POST /stream/{msgId}/cancel`; the answer worker stops when `cancel:{msgId}` exists.
8. Click a citation chip to open the side panel. It loads `GET /chunks/{chunkId}`, which returns
   the redacted passage; only the streamed answer is rehydrated.
9. Rate the answer **Helpful** or **Not helpful**. A negative rating requires `INCORRECT`,
   `INCOMPLETE`, or `NOT_RELEVANT`; only the asker may rate. Feedback lands in
   `rag-feedback-local`, and the answer's audit entry is in `rag-audit-local`.

## Local model prerequisite

The embedding, answer, and retrieve workers run inside MiniStack and reach host Ollama through
`host.docker.internal`. When Podman/WSL is in use, `make bootstrap` writes `HOST_GATEWAY_IP` (the
Podman/WSL host gateway, the Windows host) into `local/.env.local`, and `local/docker-compose.yml`
maps `host.docker.internal` to it (falling back to `host-gateway` under Docker). Start Ollama on
the host and pull the models the local profile uses:

```bash
ollama pull qwen2.5:7b-instruct   # standard generation tier
ollama pull llama3.2:3b           # low-risk generation tier
ollama pull gemma2:9b             # evaluation judge
ollama pull bge-m3                # embeddings
```

If the embedding worker logs `DEPENDENCY_UNAVAILABLE`, verify this path first: Ollama listening on
the host, the model present, and `HOST_GATEWAY_IP` reachable from the MiniStack container.

The reranker runs as the Compose `rerank` service on
`ghcr.io/huggingface/text-embeddings-inference:cpu-1.8.2`, serving `BAAI/bge-reranker-v2-m3` with
`--max-batch-tokens 4096`; it downloads the model into its volume on first start.

## Index rebuild

`make index-rebuild NEW_VERSION=<n>` rebuilds the chunk index into a new physical index. It runs
`rag.index_writer.rebuild` against the local chunk store and embedding cache, creates
`rag-chunks-v<n>`, swaps both the read and write aliases in one call, and reports the old index to
keep for seven days (`INDEX_OLD_VERSION_RETENTION_DAYS`, default 7). It reads `OPENSEARCH_URL`,
`CHUNKS_TABLE=rag-chunks-local`, and `EMBEDDING_MODEL=bge-m3` from `local/.env.local` (the defaults
in `local/.env.example`). A missing cached vector stops the rebuild with `DEPENDENCY_UNAVAILABLE`
rather than re-embedding. The full procedure, including verification, rollback, and tuning, is in
[the index rebuild runbook](docs/runbooks/index-rebuild.md).

## Observability

`make up` also starts the local observability stack. Jaeger and Prometheus are open; Grafana uses
the admin credentials generated into `local/.env.local` by `make bootstrap`
(`GRAFANA_ADMIN_USER`, `GRAFANA_ADMIN_PASSWORD`).

| Tool | URL | Use it for |
| --- | --- | --- |
| Grafana | <http://localhost:3000> | Provisioned dashboards and alerting |
| Jaeger | <http://localhost:16686> | Distributed traces for an ingestion or question path |
| Prometheus | <http://localhost:9090> | Scrape targets and the raw metrics behind the dashboards |

Open Grafana at <http://localhost:3000>, sign in with the `local/.env.local` credentials, open the
**RAG** folder, and select **RAG local overview**; use Prometheus for ad-hoc metric queries and
Jaeger to follow one trace across services.

Dashboards are code: JSON files in `local/grafana/dashboards/`, provisioned by
`local/grafana/provisioning/dashboards/dashboards.yml` into the Grafana folder `RAG` and polled
every 30 seconds without a restart. The committed dashboard is **RAG local overview**
(`rag-overview.json`: OTel collector and Prometheus scrape health). Alerting is provisioned from
`local/grafana/provisioning/alerting/`; rule files placed there load when Grafana starts. Access,
layout, datasources, and how to add a dashboard or alert rule are in
[local/grafana/README.md](local/grafana/README.md).

Logs are the Compose service and function output: `make logs` follows all services. Log lines
carry ids, codes, and counts only; tokens, request bodies, and filenames are never logged, so a
document's display name is not searchable in the logs. Resolve the name to its document id with
the file list (`GET /documents?q=<name>` in the UI or API), then filter the stream by that id:

```bash
make logs | grep 'doc_id=<document-id>'          # Bash / Git Bash
make logs | Select-String 'doc_id=<document-id>' # PowerShell
```

Registration and HTTP lines also carry `message_id` and `request_id`, which follow one request.
v1 has no log store or Loki datasource; use Jaeger for the request-level trace across services.
