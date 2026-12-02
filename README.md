# Fintech RAG for Financial Regulations and Contracts

**This is a showcase repository: a portfolio-grade demonstration of production-depth RAG, not a production system and not affiliated with any institution. All documents and data used here are synthetic.**

This project explores what it actually takes to run *RAG* (retrieval-augmented generation) for a regulated financial institution. The scenario: a **Swiss private bank or insurance group** needs an internal assistant that answers employee questions across **50,000+ policy PDFs, scanned contracts, and regulatory circulars**. Access must be **strict** (an adviser in Geneva must never retrieve Zürich private-banking documents), **every answer must cite its source passages**, and **every answer must leave an audit trail**. The keyword search used today returns too many false positives and offers **no traceable reasoning**.

The repository covers the full path from document ingestion to a governed answer: *OCR* and parsing, adaptive chunking, *hybrid retrieval* with permission-aware filtering, grounded generation with *inline citations*, evaluation discipline, and the **compliance, latency, and cost controls** that separate a demo from a system a bank could operate. It is intended to demonstrate **RAG at production depth (not toy depth)**, large-file handling, evaluation discipline, compliance thinking, and reasoning about *QPS* and cost in AI systems.

## Start here

| Document | What it covers |
| --- | --- |
| **[ADR/README.md](ADR/README.md)** | **The list of architecture decisions. Start here for decisions.** |
| [REQUIREMENTS.md](REQUIREMENTS.md) | Functional and non-functional requirements, with completion checkboxes. |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Architecture summary, decision register, and the v1 repository layout, store configuration, and CI/test fixtures. |
| [SECURITY.md](SECURITY.md) | The v1 security baseline. |
| [DECISIONS.md](DECISIONS.md) | v1 fixed implementation choices, scope cuts, and planned ADR/drawing revisions. |
| [architecture/](architecture/) | C4 architecture drawings (Levels 1–2) and platform-specific visualizations for AWS, Azure, Kubernetes, and GCP (draw.io XML with PNG renders). |
| [Project walkthrough (PDF)](architecture/c4/project%201%20-%20rag%20knowledge%20assistant%20fo%20regulation%20docs-2026-11-14-19-06.pdf) | Hand-drawn flows and the project walkthrough used as drawing input. |

## Architecture

The architecture follows the C4 model: system-wide Level 1 and Level 2 drawings in [architecture/c4/](architecture/c4/), and platform-specific visualizations in [AWS](architecture/aws/README.md), [Azure](architecture/azure/README.md), [Kubernetes](architecture/k8s/README.md), and [GCP](architecture/gcp/README.md). Each PNG render is committed next to its `.drawio` source. Open a `.drawio` file in [diagrams.net](https://app.diagrams.net) (File → Open from → URL, with the file's raw link) or with the VS Code drawio extension to see or edit the source diagram.

| Level | Title | Description | Diagrams |
| --- | --- | --- | --- |
| 1 | System context | Who uses the assistant and which external systems it depends on | <img src="architecture/c4/lvl1_v5_system_context.png" alt="System context" width="240"><br><a href="architecture/c4/lvl1_v5_system_context.drawio">lvl1_v5_system_context.drawio</a> |
| 2 | Document ingestion | Upload, registration, hierarchical chunking, and the hand-off to embedding | <img src="architecture/c4/step1_lvl2_v10_document-ingestion.png" alt="Document ingestion" width="240"><br><a href="architecture/c4/step1_lvl2_v10_document-ingestion.drawio">step1_lvl2_v10_document-ingestion.drawio</a><br>[AWS](architecture/aws/aws_step1_lvl2_v15_document-ingestion.png) · [Azure](architecture/azure/azure_step1_lvl2_v2_document-ingestion.png) · [Kubernetes](architecture/k8s/k8s_step1_lvl2_v2_document-ingestion.png) · [GCP](architecture/gcp/gcp_step1_lvl2_v1_document-ingestion.png) |
| 2 | Embed and index | Event-driven embedding and index writes to the vector DB, keyword index, and chunk store | <img src="architecture/c4/step2_lvl2_v5_embed-and-index.png" alt="Embed and index" width="240"><br><a href="architecture/c4/step2_lvl2_v5_embed-and-index.drawio">step2_lvl2_v5_embed-and-index.drawio</a><br>[AWS](architecture/aws/aws_step2_lvl2_v4_embed-and-index.png) · [Azure](architecture/azure/azure_step2_lvl2_v2_embed-and-index.png) · [Kubernetes](architecture/k8s/k8s_step2_lvl2_v2_embed-and-index.png) · [GCP](architecture/gcp/gcp_step2_lvl2_v1_embed-and-index.png) |
| 2 | Retrieve, generate, cite, stream, authorize | The question and answer path: retrieval, reranking, generation, citations, and SSE streaming | <img src="architecture/c4/step3_lvl2_v8_retrieve-generate-stream.png" alt="Retrieve, generate, cite, stream, authorize" width="240"><br><a href="architecture/c4/step3_lvl2_v8_retrieve-generate-stream.drawio">step3_lvl2_v8_retrieve-generate-stream.drawio</a><br>[AWS](architecture/aws/aws_step3_lvl2_v6_retrieve-generate-stream.png) · [Azure](architecture/azure/azure_step3_lvl2_v2_retrieve-generate-stream.png) · [Kubernetes](architecture/k8s/k8s_step3_lvl2_v2_retrieve-generate-stream.png) · [GCP](architecture/gcp/gcp_step3_lvl2_v1_retrieve-generate-stream.png) |
| 2 | Evaluate and monitor | Evaluation loop: golden set, RAG triad metrics, CI regression gate, feedback, and monitoring | <img src="architecture/c4/step4_lvl2_v5_evaluate-and-monitor.png" alt="Evaluate and monitor" width="240"><br><a href="architecture/c4/step4_lvl2_v5_evaluate-and-monitor.drawio">step4_lvl2_v5_evaluate-and-monitor.drawio</a><br>[AWS](architecture/aws/aws_step4_lvl2_v3_evaluate-and-monitor.png) · [Azure](architecture/azure/azure_step4_lvl2_v2_evaluate-and-monitor.png) · [Kubernetes](architecture/k8s/k8s_step4_lvl2_v2_evaluate-and-monitor.png) · [GCP](architecture/gcp/gcp_step4_lvl2_v1_evaluate-and-monitor.png) |
| 3 | PII redaction & chunk writer (step 1) | Low-level architecture of the step-1 redaction and chunking container | <img src="architecture/c4/step1_lvl3_v1_pii-redaction-chunk-writer.png" alt="PII redaction and chunk writer" width="240"><br><a href="architecture/c4/step1_lvl3_v1_pii-redaction-chunk-writer.drawio">step1_lvl3_v1_pii-redaction-chunk-writer.drawio</a> |
| 3 | Query preparation worker (step 3) | Low-level architecture of the step-3 query preparation container | <img src="architecture/c4/step3_lvl3_v3_query-preparation-worker.png" alt="Query preparation worker" width="240"><br><a href="architecture/c4/step3_lvl3_v3_query-preparation-worker.drawio">step3_lvl3_v3_query-preparation-worker.drawio</a> |
| 3 | Retrieve & rerank worker (step 3) | Low-level architecture of the step-3 retrieval and reranking container | <img src="architecture/c4/step3_lvl3_v1_retrieve-rerank-worker.png" alt="Retrieve and rerank worker" width="240"><br><a href="architecture/c4/step3_lvl3_v1_retrieve-rerank-worker.drawio">step3_lvl3_v1_retrieve-rerank-worker.drawio</a> |
| 3 | Answer worker (step 3) | Low-level architecture of the step-3 answer generation container | <img src="architecture/c4/step3_lvl3_v1_answer-worker.png" alt="Answer worker" width="240"><br><a href="architecture/c4/step3_lvl3_v1_answer-worker.drawio">step3_lvl3_v1_answer-worker.drawio</a> |
| 3 | Evaluation service (step 4) | Low-level architecture of the step-4 evaluation container | <img src="architecture/c4/step4_lvl3_v1_evaluation-service.png" alt="Evaluation service" width="240"><br><a href="architecture/c4/step4_lvl3_v1_evaluation-service.drawio">step4_lvl3_v1_evaluation-service.drawio</a> |
| 3 | File service / BFF routes (step 1, v1, Draft) | File CRUD, presigned upload, file registration, tenant/ACL filtering, name search, and archive across DynamoDB, S3, OpenSearch, and WORM audit | <a href="architecture/c4/step1_lvl3_v1_file-service.drawio">step1_lvl3_v1_file-service.drawio</a> |
| 3 | API Gateway REQUEST authorizer (step 3, v1, Draft) | RS256 JWT verification, claims extraction, allow/deny policy, 60 s authorizer result cache; entitlements resolved at query time | <a href="architecture/c4/step3_lvl3_v1_api-authorizer.drawio">step3_lvl3_v1_api-authorizer.drawio</a> |

## License

Released under the [MIT License](LICENSE).
