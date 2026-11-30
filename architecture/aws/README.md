# AWS architecture

AWS-specific C4 Level 3 realisations of the system-wide Level 2 flows, one drawing per step, with official AWS icons. The system-wide drawings live in [../c4/](../c4/), and the drawing standard lives in [.claude/commands/create-c4.md](../../.claude/commands/create-c4.md). Each PNG render is committed next to its `.drawio` source — open a `.drawio` file in [diagrams.net](https://app.diagrams.net) or the VS Code drawio extension to see or edit it.

| Title | Description | Diagram |
| --- | --- | --- |
| Document ingestion (step 1, v15) | AWS realisation of the document ingestion flow | <img src="aws_step1_lvl2_v15_document-ingestion.png" alt="AWS document ingestion" width="480"><br><a href="aws_step1_lvl2_v15_document-ingestion.drawio">aws_step1_lvl2_v15_document-ingestion.drawio</a> |
| Embed and index (step 2, v4) | AWS realisation of the embed and index flow | <img src="aws_step2_lvl2_v4_embed-and-index.png" alt="AWS embed and index" width="480"><br><a href="aws_step2_lvl2_v4_embed-and-index.drawio">aws_step2_lvl2_v4_embed-and-index.drawio</a> |
| Retrieve, generate, cite, stream, authorize (step 3, v6) | AWS realisation of the question and answer path | <img src="aws_step3_lvl2_v6_retrieve-generate-stream.png" alt="AWS retrieve, generate, cite, stream, authorize" width="480"><br><a href="aws_step3_lvl2_v6_retrieve-generate-stream.drawio">aws_step3_lvl2_v6_retrieve-generate-stream.drawio</a> |
| Evaluate and monitor (step 4, v3) | AWS realisation of the evaluation and monitoring loop | <img src="aws_step4_lvl2_v3_evaluate-and-monitor.png" alt="AWS evaluate and monitor" width="480"><br><a href="aws_step4_lvl2_v3_evaluate-and-monitor.drawio">aws_step4_lvl2_v3_evaluate-and-monitor.drawio</a> |
