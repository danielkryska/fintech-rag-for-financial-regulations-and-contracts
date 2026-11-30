# Kubernetes architecture

Kubernetes-specific C4 Level 3 realisations (self-hosted OSS) of the system-wide Level 2 flows, one drawing per step. The system-wide drawings live in [../c4/](../c4/), and the drawing standard lives in [.claude/commands/create-c4.md](../../.claude/commands/create-c4.md). Each PNG render is committed next to its `.drawio` source — open a `.drawio` file in [diagrams.net](https://app.diagrams.net) or the VS Code drawio extension to see or edit it.

| Title | Description | Diagram |
| --- | --- | --- |
| Document ingestion (step 1, v2) | Self-hosted OSS realisation of the document ingestion flow | <img src="k8s_step1_lvl2_v2_document-ingestion.png" alt="Kubernetes document ingestion" width="480"><br><a href="k8s_step1_lvl2_v2_document-ingestion.drawio">k8s_step1_lvl2_v2_document-ingestion.drawio</a> |
| Embed and index (step 2, v2) | Self-hosted OSS realisation of the embed and index flow | <img src="k8s_step2_lvl2_v2_embed-and-index.png" alt="Kubernetes embed and index" width="480"><br><a href="k8s_step2_lvl2_v2_embed-and-index.drawio">k8s_step2_lvl2_v2_embed-and-index.drawio</a> |
| Retrieve, generate, cite, stream, authorize (step 3, v2) | Self-hosted OSS realisation of the question and answer path | <img src="k8s_step3_lvl2_v2_retrieve-generate-stream.png" alt="Kubernetes retrieve, generate, cite, stream, authorize" width="480"><br><a href="k8s_step3_lvl2_v2_retrieve-generate-stream.drawio">k8s_step3_lvl2_v2_retrieve-generate-stream.drawio</a> |
| Evaluate and monitor (step 4, v2) | Self-hosted OSS realisation of the evaluation and monitoring loop | <img src="k8s_step4_lvl2_v2_evaluate-and-monitor.png" alt="Kubernetes evaluate and monitor" width="480"><br><a href="k8s_step4_lvl2_v2_evaluate-and-monitor.drawio">k8s_step4_lvl2_v2_evaluate-and-monitor.drawio</a> |
