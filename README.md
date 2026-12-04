# Fintech RAG for Financial Regulations and Contracts

**This is a showcase repository: a portfolio-grade demonstration of production-depth RAG, not a production system and not affiliated with any institution. All documents and data used here are synthetic.**

This project explores what it actually takes to run *RAG* (retrieval-augmented generation) for a regulated financial institution. The scenario: a **Swiss private bank or insurance group** needs an internal assistant that answers employee questions across **50,000+ policy PDFs, scanned contracts, and regulatory circulars**. Access must be **strict** (an adviser in Geneva must never retrieve Zürich private-banking documents), **every answer must cite its source passages**, and **every answer must leave an audit trail**. The keyword search used today returns too many false positives and offers **no traceable reasoning**.

The repository covers the full path from document ingestion to a governed answer: *OCR* and parsing, adaptive chunking, *hybrid retrieval* with permission-aware filtering, grounded generation with *inline citations*, evaluation discipline, and the **compliance, latency, and cost controls** that separate a demo from a system a bank could operate. It is intended to demonstrate **RAG at production depth (not toy depth)**, large-file handling, evaluation discipline, compliance thinking, and reasoning about *QPS* and cost in AI systems.

v1 is a walking skeleton: the capabilities it deliberately defers, and the local stand-ins it uses instead, are recorded in [docs/v1-scope.md](docs/v1-scope.md).

## Start here

| Document | What it covers |
| --- | --- |
| **[ADR/README.md](ADR/README.md)** | **The list of architecture decisions. Start here for decisions.** |
| **[architecture/README.md](architecture/README.md)** | **The architecture views: system context, the four business-flow slices, and the AWS, Azure, Kubernetes, GCP, and local realisation drawings. Start here for the diagrams.** |
| [REQUIREMENTS.md](REQUIREMENTS.md) | Functional and non-functional requirements, with completion checkboxes. |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Architecture summary, decision register, and the v1 repository layout, store configuration, and CI/test fixtures. |
| [SECURITY.md](SECURITY.md) | The v1 security baseline. |
| [DECISIONS.md](DECISIONS.md) | v1 fixed implementation choices, scope cuts, and the open alignment item. |
| [docs/v1-scope.md](docs/v1-scope.md) | What v1 deliberately does not build: deferred capabilities, local stand-ins, the C15 pre-deployment review, and evaluation scope. |
| [LOCAL_RUNBOOK.md](LOCAL_RUNBOOK.md) | How to run the local stack, deploy it into MiniStack, run the UI and the gates, and use the observability tools. |
| [Project walkthrough (PDF)](architecture/c4/project%201%20-%20rag%20knowledge%20assistant%20fo%20regulation%20docs-2026-11-14-19-06.pdf) | Hand-drawn flows and the project walkthrough used as drawing input. |

## License

Released under the [MIT License](LICENSE).
