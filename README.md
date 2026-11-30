# Fintech RAG for Financial Regulations and Contracts

**This is a showcase repository: a portfolio-grade demonstration of production-depth RAG, not a production system and not affiliated with any institution. All documents and data used here are synthetic.**

This project explores what it actually takes to run *RAG* (retrieval-augmented generation) for a regulated financial institution. The scenario: a **Swiss private bank or insurance group** needs an internal assistant that answers employee questions across **50,000+ policy PDFs, scanned contracts, and regulatory circulars**. Access must be **strict** (an adviser in Geneva must never retrieve Zürich private-banking documents), **every answer must cite its source passages**, and **every answer must leave an audit trail**. The keyword search used today returns too many false positives and offers **no traceable reasoning**.

The repository covers the full path from document ingestion to a governed answer: *OCR* and parsing, adaptive chunking, *hybrid retrieval* with permission-aware filtering, grounded generation with *inline citations*, evaluation discipline, and the **compliance, latency, and cost controls** that separate a demo from a system a bank could operate. It is intended to demonstrate **RAG at production depth (not toy depth)**, large-file handling, evaluation discipline, compliance thinking, and reasoning about *QPS* and cost in AI systems.

## Start here

| Document | What it covers |
| --- | --- |
| **[ADR/README.md](ADR/README.md)** | **The list of architecture decisions and candidate ADRs. Start here for decisions.** |
| [REQUIREMENTS.md](REQUIREMENTS.md) | Functional and non-functional requirements, with completion checkboxes. |
| [architecture/](architecture/) | C4 architecture drawings and platform-specific realisations (draw.io XML). |

## Architecture

The architecture follows the C4 model: system-wide Level 1 and Level 2 drawings in [architecture/c4/](architecture/c4/), platform-specific Level 3 realisations in [AWS](architecture/aws/README.md), [Azure](architecture/azure/README.md), [Kubernetes](architecture/k8s/README.md), and [GCP](architecture/gcp/README.md). Each PNG render is committed next to its `.drawio` source, and the drawing standard lives in [.claude/commands/create-c4.md](.claude/commands/create-c4.md). Open a `.drawio` file in [diagrams.net](https://app.diagrams.net) (File → Open from → URL, with the file's raw link) or with the VS Code drawio extension to see or edit the source diagram.

| Title | Description | C4 | Platforms |
| --- | --- | --- | --- |
| System context | Who uses the assistant and which external systems it depends on | <img src="architecture/c4/lvl1_v5_system_context.png" alt="System context" width="240"><br><a href="architecture/c4/lvl1_v5_system_context.drawio">lvl1_v5_system_context.drawio</a> | — |
| Document ingestion | Upload, registration, hierarchical chunking, and the hand-off to embedding | <img src="architecture/c4/step1_lvl2_v10_document-ingestion.png" alt="Document ingestion" width="240"><br><a href="architecture/c4/step1_lvl2_v10_document-ingestion.drawio">step1_lvl2_v10_document-ingestion.drawio</a> | [AWS](architecture/aws/aws_step1_lvl2_v15_document-ingestion.png) · [Azure](architecture/azure/azure_step1_lvl2_v2_document-ingestion.png) · [Kubernetes](architecture/k8s/k8s_step1_lvl2_v2_document-ingestion.png) · [GCP](architecture/gcp/gcp_step1_lvl2_v1_document-ingestion.png) |
| Embed and index | Event-driven embedding and index writes to the vector DB, keyword index, and chunk store | <img src="architecture/c4/step2_lvl2_v5_embed-and-index.png" alt="Embed and index" width="240"><br><a href="architecture/c4/step2_lvl2_v5_embed-and-index.drawio">step2_lvl2_v5_embed-and-index.drawio</a> | [AWS](architecture/aws/aws_step2_lvl2_v4_embed-and-index.png) · [Azure](architecture/azure/azure_step2_lvl2_v2_embed-and-index.png) · [Kubernetes](architecture/k8s/k8s_step2_lvl2_v2_embed-and-index.png) · [GCP](architecture/gcp/gcp_step2_lvl2_v1_embed-and-index.png) |
| Retrieve, generate, cite, stream, authorize | The question and answer path: retrieval, reranking, generation, citations, and SSE streaming | <img src="architecture/c4/step3_lvl2_v8_retrieve-generate-stream.png" alt="Retrieve, generate, cite, stream, authorize" width="240"><br><a href="architecture/c4/step3_lvl2_v8_retrieve-generate-stream.drawio">step3_lvl2_v8_retrieve-generate-stream.drawio</a> | [AWS](architecture/aws/aws_step3_lvl2_v6_retrieve-generate-stream.png) · [Azure](architecture/azure/azure_step3_lvl2_v2_retrieve-generate-stream.png) · [Kubernetes](architecture/k8s/k8s_step3_lvl2_v2_retrieve-generate-stream.png) · [GCP](architecture/gcp/gcp_step3_lvl2_v1_retrieve-generate-stream.png) |
| Evaluate and monitor | Evaluation loop: golden set, RAG triad metrics, CI regression gate, feedback, and monitoring | <img src="architecture/c4/step4_lvl2_v5_evaluate-and-monitor.png" alt="Evaluate and monitor" width="240"><br><a href="architecture/c4/step4_lvl2_v5_evaluate-and-monitor.drawio">step4_lvl2_v5_evaluate-and-monitor.drawio</a> | [AWS](architecture/aws/aws_step4_lvl2_v3_evaluate-and-monitor.png) · [Azure](architecture/azure/azure_step4_lvl2_v2_evaluate-and-monitor.png) · [Kubernetes](architecture/k8s/k8s_step4_lvl2_v2_evaluate-and-monitor.png) · [GCP](architecture/gcp/gcp_step4_lvl2_v1_evaluate-and-monitor.png) |
| Project walkthrough (PDF) | Hand-drawn flows and the project walkthrough used as drawing input | <a href="architecture/c4/project%201%20-%20rag%20knowledge%20assistant%20fo%20regulation%20docs-2026-11-14-19-06.pdf">project 1 - rag knowledge assistant fo regulation docs-2026-11-14-19-06.pdf</a> | — |

## Showcase

_To be added: demo video or GIF, screenshots of the assistant with inline citations, a sample insufficient-context response, the evaluation dashboard, and benchmark results for latency, retrieval quality, and cost._

## License

Released under the [MIT License](LICENSE).
