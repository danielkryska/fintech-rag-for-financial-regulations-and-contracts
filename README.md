# Fintech RAG for Financial Regulations and Contracts

**This is a showcase repository: a portfolio-grade demonstration of production-depth RAG, not a production system and not affiliated with any institution. All documents and data used here are synthetic.**

This project explores what it actually takes to run *RAG* (retrieval-augmented generation) for a regulated financial institution. The scenario: a **Swiss private bank or insurance group** needs an internal assistant that answers employee questions across **50,000+ policy PDFs, scanned contracts, and regulatory circulars**. Access must be **strict** (an adviser in Geneva must never retrieve Zürich private-banking documents), **every answer must cite its source passages**, and **every answer must leave an audit trail**. The keyword search used today returns too many false positives and offers **no traceable reasoning**.

The repository covers the full path from document ingestion to a governed answer: *OCR* and parsing, adaptive chunking, *hybrid retrieval* with permission-aware filtering, grounded generation with *inline citations*, evaluation discipline, and the **compliance, latency, and cost controls** that separate a demo from a system a bank could operate. It is intended to demonstrate **RAG at production depth (not toy depth)**, large-file handling, evaluation discipline, compliance thinking, and reasoning about *QPS* and cost in AI systems.

v1 is a walking skeleton: the capabilities it deliberately defers, and the local stand-ins it uses instead, are recorded in [docs/v1-scope.md](docs/v1-scope.md).

## Start here

| Document | What it covers |
| --- | --- |
| **[ADR/README.md](ADR/README.md)** | **The list of architecture decisions. Start here for decisions.** |
| [REQUIREMENTS.md](REQUIREMENTS.md) | Functional and non-functional requirements, with completion checkboxes. |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Architecture summary, decision register, and the v1 repository layout, store configuration, and CI/test fixtures. |
| [SECURITY.md](SECURITY.md) | The v1 security baseline. |
| [DECISIONS.md](DECISIONS.md) | v1 fixed implementation choices, scope cuts, and the open alignment item. |
| [docs/v1-scope.md](docs/v1-scope.md) | What v1 deliberately does not build: deferred capabilities, local stand-ins, the C15 pre-deployment review, and evaluation scope. |
| [architecture/](architecture/) | C4 architecture drawings (Levels 1–2) and platform-specific visualizations for AWS, Azure, Kubernetes, and GCP (draw.io XML with PNG renders). |
| [Project walkthrough (PDF)](architecture/c4/project%201%20-%20rag%20knowledge%20assistant%20fo%20regulation%20docs-2026-11-14-19-06.pdf) | Hand-drawn flows and the project walkthrough used as drawing input. |

## Architecture

The architecture follows the C4 model: system-wide Level 1 and Level 2 drawings in [architecture/c4/](architecture/c4/), and platform-specific visualizations in [AWS](architecture/aws/README.md), [Azure](architecture/azure/README.md), [Kubernetes](architecture/k8s/README.md), and [GCP](architecture/gcp/README.md). Each `.drawio` source has a committed PNG render exported at the highest scale draw.io can paint in one canvas (long edge ≥ 4000 px) with `make drawings-png`. Open a `.drawio` file in [diagrams.net](https://app.diagrams.net) (File → Open from → URL, with the file's raw link) or with the VS Code drawio extension to see or edit the source diagram.

The local prototype profile ([ADR-0023](ADR/0023-local-prototype-profile.md)) runs the same containers on local stand-in infrastructure; its realisation copies of the four Level 2 drawings are in [architecture/local/](architecture/local/README.md).

| Level | Title | Description | Diagrams | Local prototype |
| --- | --- | --- | --- | --- |
| 1 | System context | Who uses the assistant and which external systems it depends on | <img src="architecture/c4/lvl1_v5_system_context.png" alt="System context" width="240"><br><a href="architecture/c4/lvl1_v5_system_context.drawio">lvl1_v5_system_context.drawio</a> | — |
| 2 | Document ingestion | Upload, registration, hierarchical chunking, and the hand-off to embedding | <img src="architecture/c4/step1_lvl2_v10_document-ingestion.png" alt="Document ingestion" width="240"><br><a href="architecture/c4/step1_lvl2_v10_document-ingestion.drawio">step1_lvl2_v10_document-ingestion.drawio</a><br>[AWS](architecture/aws/aws_step1_lvl2_v16_document-ingestion.drawio) · [Azure](architecture/azure/azure_step1_lvl2_v2_document-ingestion.png) · [Kubernetes](architecture/k8s/k8s_step1_lvl2_v2_document-ingestion.png) · [GCP](architecture/gcp/gcp_step1_lvl2_v1_document-ingestion.png) | [local_step1_lvl2_v1_document-ingestion.drawio](architecture/local/local_step1_lvl2_v1_document-ingestion.drawio) |
| 2 | Embed and index | Event-driven embedding and index writes to the hybrid search index (BM25 + k-NN) and the chunk store | <a href="architecture/c4/step2_lvl2_v6_embed-and-index.drawio">step2_lvl2_v6_embed-and-index.drawio</a><br>[AWS](architecture/aws/aws_step2_lvl2_v5_embed-and-index.drawio) · [Azure](architecture/azure/azure_step2_lvl2_v2_embed-and-index.png) · [Kubernetes](architecture/k8s/k8s_step2_lvl2_v2_embed-and-index.png) · [GCP](architecture/gcp/gcp_step2_lvl2_v1_embed-and-index.png) | [local_step2_lvl2_v1_embed-and-index.drawio](architecture/local/local_step2_lvl2_v1_embed-and-index.drawio) |
| 2 | Retrieve, generate, cite, stream, authorize | The question and answer path: retrieval, reranking, generation, citations, and SSE streaming | <a href="architecture/c4/step3_lvl2_v9_retrieve-generate-stream.drawio">step3_lvl2_v9_retrieve-generate-stream.drawio</a><br>[AWS](architecture/aws/aws_step3_lvl2_v7_retrieve-generate-stream.drawio) · [Azure](architecture/azure/azure_step3_lvl2_v2_retrieve-generate-stream.png) · [Kubernetes](architecture/k8s/k8s_step3_lvl2_v2_retrieve-generate-stream.png) · [GCP](architecture/gcp/gcp_step3_lvl2_v1_retrieve-generate-stream.png) | [local_step3_lvl2_v1_retrieve-generate-stream.drawio](architecture/local/local_step3_lvl2_v1_retrieve-generate-stream.drawio) |
| 2 | Evaluate and monitor | Evaluation loop: golden set, RAG triad metrics, CI regression gate, feedback, and monitoring | <img src="architecture/c4/step4_lvl2_v5_evaluate-and-monitor.png" alt="Evaluate and monitor" width="240"><br><a href="architecture/c4/step4_lvl2_v5_evaluate-and-monitor.drawio">step4_lvl2_v5_evaluate-and-monitor.drawio</a><br>[AWS](architecture/aws/aws_step4_lvl2_v3_evaluate-and-monitor.png) · [Azure](architecture/azure/azure_step4_lvl2_v2_evaluate-and-monitor.png) · [Kubernetes](architecture/k8s/k8s_step4_lvl2_v2_evaluate-and-monitor.png) · [GCP](architecture/gcp/gcp_step4_lvl2_v1_evaluate-and-monitor.png) | [local_step4_lvl2_v1_evaluate-and-monitor.drawio](architecture/local/local_step4_lvl2_v1_evaluate-and-monitor.drawio) |
| 3 | PII redaction & chunk writer (step 1) | Low-level architecture of the step-1 redaction and chunking container | <a href="architecture/c4/step1_lvl3_v2_pii-redaction-chunk-writer.drawio">step1_lvl3_v2_pii-redaction-chunk-writer.drawio</a> | — |
| 3 | Query preparation worker (step 3) | Low-level architecture of the step-3 query preparation container | <a href="architecture/c4/step3_lvl3_v4_query-preparation-worker.drawio">step3_lvl3_v4_query-preparation-worker.drawio</a> | — |
| 3 | Retrieve & rerank worker (step 3) | Low-level architecture of the step-3 retrieval and reranking container | <a href="architecture/c4/step3_lvl3_v2_retrieve-rerank-worker.drawio">step3_lvl3_v2_retrieve-rerank-worker.drawio</a> | — |
| 3 | Answer worker (step 3) | Low-level architecture of the step-3 answer generation container | <a href="architecture/c4/step3_lvl3_v2_answer-worker.drawio">step3_lvl3_v2_answer-worker.drawio</a> | — |
| 3 | Evaluation service (step 4) | Low-level architecture of the step-4 evaluation container | <a href="architecture/c4/step4_lvl3_v2_evaluation-service.drawio">step4_lvl3_v2_evaluation-service.drawio</a> | — |
| 3 | File service / BFF routes (step 1, v1, Draft) | File CRUD, presigned upload, registration hand-off to the orchestrator, retry, tenant/ACL filtering, name search, and archive across DynamoDB, S3, OpenSearch, and WORM audit | <a href="architecture/c4/step1_lvl3_v1_file-service.drawio">step1_lvl3_v1_file-service.drawio</a> | — |
| 3 | API Gateway REQUEST authorizer (step 3, v1, Draft) | RS256 JWT verification, claims extraction, allow/deny policy, 60 s authorizer result cache; entitlements resolved at query time | <a href="architecture/c4/step3_lvl3_v1_api-authorizer.drawio">step3_lvl3_v1_api-authorizer.drawio</a> | — |
| 3 | Processing orchestrator (step 2, aws, v1, Draft) | Event-driven Lambda orchestrator: conditional temp-meta transitions, document mirror, quarantine, WORM audit, and the three FIFO worker queues | <a href="architecture/c4/step2_lvl3_v1_processing-orchestrator.drawio">step2_lvl3_v1_processing-orchestrator.drawio</a> | — |
| 3 | PDF extraction worker (step 2, aws, v1, Draft) | PDF text-layer extraction, section-aware chunking with tiktoken, `extract/` artifact, and the extraction step hand-off | <a href="architecture/c4/step2_lvl3_v1_pdf-extraction-worker.drawio">step2_lvl3_v1_pdf-extraction-worker.drawio</a> | — |
| 3 | PII passthrough worker (step 2, aws, v1, Draft) | Temporary pass-through: copies `extract/` to `pii/` byte for byte and reports the redaction step; replaced by the C3 worker | <a href="architecture/c4/step2_lvl3_v1_pii-passthrough-worker.drawio">step2_lvl3_v1_pii-passthrough-worker.drawio</a> | — |
| 3 | Temp registration worker (step 2, aws, v1, Draft) | Promotion to WORM `rag-processed`, manifest with content hashes, PROCESSED write, one-shot audit, EventBridge FileProcessed, and the promotion step hand-off | <a href="architecture/c4/step2_lvl3_v1_temp-registration-worker.drawio">step2_lvl3_v1_temp-registration-worker.drawio</a> | — |

## Run locally

The local profile runs the same code, contracts, stores, queues, and security rules on local
stand-in infrastructure ([ADR-0023](ADR/0023-local-prototype-profile.md)). You need Docker (or
Podman), GNU Make, Python 3.12 with Poetry, and Node.js 22.

1. `make bootstrap` creates the gitignored `local/.env.local` with generated local secrets. `make up`
   runs it for you; run it first if you want to inspect the generated values.
2. `make up` starts MiniStack (AWS emulation), Keycloak, OpenSearch, Jaeger, Prometheus, and Grafana,
   and prints their endpoints.
3. Deploy the backend into MiniStack: `make tf-bootstrap` (one-time state bucket), then
   `make tf-network`, then `make tf-apply`. `make tf-apply` stages the Lambda dependencies, lets
   Terraform pack the handler and layer artifacts, and creates the API Gateway routes;
   `make identity-check` verifies the Keycloak realm, clients, and users.
4. Run the backend gates with `make lint` and `make test` (they also run the UI lint and tests when
   `ui/package.json` exists). `make test` excludes the `integration` marker; the integration tests
   need the running stack from step 3.
5. Run the UI dev server with `cd ui && npm install && npm run dev`, then open
   <http://localhost:5173>.

The UI reads `ui/.env.example`; copy it to `ui/.env.local` to override the defaults.

| Setting | Local default |
| --- | --- |
| API base URL (`VITE_API_BASE_URL`) | `http://localhost:4566/restapis/c50710dd/local/_user_request_` |
| OIDC issuer (`VITE_OIDC_ISSUER`) | `http://localhost:8080/realms/rag` |
| Client id (`VITE_OIDC_CLIENT_ID`) | `rag-web` |
| Mocks (`VITE_ENABLE_MOCKS`) | `true` (MSW mocks; set `false` to call the local API) |

The OIDC issuer is the Keycloak realm `rag`; the local users, roles, and clients are described in
[local/keycloak/README.md](local/keycloak/README.md).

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

## License

Released under the [MIT License](LICENSE).
