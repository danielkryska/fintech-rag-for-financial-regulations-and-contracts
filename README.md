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

The architecture follows the C4 model: system-wide Level 1 and Level 2 drawings in [architecture/c4/](architecture/c4/), platform-specific Level 3 realisations in [architecture/aws/](architecture/aws/), [architecture/azure/](architecture/azure/), and [architecture/k8s/](architecture/k8s/). Each PNG render is committed next to its `.drawio` source, and the drawing standard lives in [.claude/commands/create-c4.md](.claude/commands/create-c4.md). Open a `.drawio` file in [diagrams.net](https://app.diagrams.net) (File → Open from → URL, with the file's raw link) or with the VS Code drawio extension to see or edit the source diagram.

### C4 drawings

| Lvl | Version | Title | Description | Diagram |
| --- | --- | --- | --- | --- |
| Level 1 | v4 | System context | Who uses the assistant and which external systems it depends on | <img src="architecture/c4/lvl1_v4_system_context.png" alt="System context" width="480"><br><a href="architecture/c4/lvl1_v4_system_context.drawio">lvl1_v4_system_context.drawio</a> |
| Level 2 | v9 | Document ingestion | Upload, registration, hierarchical chunking, and the hand-off to embedding | <img src="architecture/c4/step1_lvl2_v9_document-ingestion.png" alt="Document ingestion" width="480"><br><a href="architecture/c4/step1_lvl2_v9_document-ingestion.drawio">step1_lvl2_v9_document-ingestion.drawio</a> |
| Level 2 | v4 | Embed and index | Event-driven embedding and index writes to the vector DB, keyword index, and chunk store | <img src="architecture/c4/step2_lvl2_v4_embed-and-index.png" alt="Embed and index" width="480"><br><a href="architecture/c4/step2_lvl2_v4_embed-and-index.drawio">step2_lvl2_v4_embed-and-index.drawio</a> |
| Level 2 | v7 | Retrieve, generate, cite, stream, authorize | The question and answer path: retrieval, reranking, generation, citations, and SSE streaming | <img src="architecture/c4/step3_lvl2_v7_retrieve-generate-stream.png" alt="Retrieve, generate, cite, stream, authorize" width="480"><br><a href="architecture/c4/step3_lvl2_v7_retrieve-generate-stream.drawio">step3_lvl2_v7_retrieve-generate-stream.drawio</a> |
| Level 2 | v4 | Evaluate and monitor | Evaluation loop: golden set, RAG triad metrics, CI regression gate, feedback, and monitoring | <img src="architecture/c4/step4_lvl2_v4_evaluate-and-monitor.png" alt="Evaluate and monitor" width="480"><br><a href="architecture/c4/step4_lvl2_v4_evaluate-and-monitor.drawio">step4_lvl2_v4_evaluate-and-monitor.drawio</a> |
| — | — | Project walkthrough (PDF) | Hand-drawn flows and the project walkthrough used as drawing input | <a href="architecture/c4/project%201%20-%20rag%20knowledge%20assistant%20fo%20regulation%20docs-2026-11-14-19-06.pdf">project 1 - rag knowledge assistant fo regulation docs-2026-11-14-19-06.pdf</a> |

### Platform-specific solutions

Platform-specific C4 Level 3 realisations, drawn after Levels 1 and 2 are confirmed, one drawing per platform and slice.

| Platform | Solution | Drawings |
| --- | --- | --- |
| AWS | AWS realisation of the four Level 2 flows | [architecture/aws/README.md](architecture/aws/README.md) |
| Azure | Azure realisation of the four Level 2 flows | [architecture/azure/README.md](architecture/azure/README.md) |
| Kubernetes | Self-hosted OSS realisation of the four Level 2 flows | [architecture/k8s/README.md](architecture/k8s/README.md) |

## Showcase

_To be added: demo video or GIF, screenshots of the assistant with inline citations, a sample insufficient-context response, the evaluation dashboard, and benchmark results for latency, retrieval quality, and cost._

## License

Released under the [MIT License](LICENSE).
