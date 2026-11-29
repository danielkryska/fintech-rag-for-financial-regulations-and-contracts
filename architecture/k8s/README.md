# Kubernetes realisation

Platform-specific Kubernetes (self-hosted OSS) realisation of the four Level 2 flows. Drawn by `architect-k8s` after the high-level ADRs and Levels 1 and 2 are confirmed; reviewed through the `/create-c4` gate. The system-wide drawings live in [../c4/](../c4/); the drawing standard lives in [.claude/commands/create-c4.md](../../.claude/commands/create-c4.md). The index is the C4 table in the [main README](../../README.md#architecture).

| Lvl | Version | Title | Description | Diagram |
| --- | --- | --- | --- | --- |
| Level 3 | v1 | Document ingestion | Self-hosted OSS realisation of the document ingestion flow | <img src="k8s_step1_lvl2_v1_document-ingestion.png" alt="Kubernetes document ingestion" width="480"><br><a href="k8s_step1_lvl2_v1_document-ingestion.drawio">k8s_step1_lvl2_v1_document-ingestion.drawio</a> |
| Level 3 | v1 | Embed and index | Self-hosted OSS realisation of the embed and index flow | <img src="k8s_step2_lvl2_v1_embed-and-index.png" alt="Kubernetes embed and index" width="480"><br><a href="k8s_step2_lvl2_v1_embed-and-index.drawio">k8s_step2_lvl2_v1_embed-and-index.drawio</a> |
| Level 3 | v1 | Retrieve, generate, cite, stream, authorize | Self-hosted OSS realisation of the question and answer path | <img src="k8s_step3_lvl2_v1_retrieve-generate-stream.png" alt="Kubernetes retrieve, generate, cite, stream, authorize" width="480"><br><a href="k8s_step3_lvl2_v1_retrieve-generate-stream.drawio">k8s_step3_lvl2_v1_retrieve-generate-stream.drawio</a> |
| Level 3 | v1 | Evaluate and monitor | Self-hosted OSS realisation of the evaluation and monitoring loop | <img src="k8s_step4_lvl2_v1_evaluate-and-monitor.png" alt="Kubernetes evaluate and monitor" width="480"><br><a href="k8s_step4_lvl2_v1_evaluate-and-monitor.drawio">k8s_step4_lvl2_v1_evaluate-and-monitor.drawio</a> |
