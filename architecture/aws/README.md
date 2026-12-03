# AWS architecture

AWS-specific visualizations of the system-wide Level 2 flows, one drawing per step, with official AWS icons. The system-wide drawings live in [../c4/](../c4/). Each PNG render is committed next to its `.drawio` source where one exists — open a `.drawio` file in [diagrams.net](https://app.diagrams.net) or the VS Code drawio extension to see or edit it. PNG renders are pending for the three reworked drawings; step 4 still carries its earlier render. The draw.io CLI is not available in this environment, so no render is claimed for a drawing that has none.

| Title | Description | Diagram |
| --- | --- | --- |
| Document ingestion (step 1, v16) | AWS realisation of the document ingestion flow | <a href="aws_step1_lvl2_v16_document-ingestion.drawio">aws_step1_lvl2_v16_document-ingestion.drawio</a> |
| Embed and index (step 2, v5) | AWS realisation of the embed and index flow | <a href="aws_step2_lvl2_v5_embed-and-index.drawio">aws_step2_lvl2_v5_embed-and-index.drawio</a> |
| Retrieve, generate, cite, stream, authorize (step 3, v7) | AWS realisation of the question and answer path | <a href="aws_step3_lvl2_v7_retrieve-generate-stream.drawio">aws_step3_lvl2_v7_retrieve-generate-stream.drawio</a> |
| Evaluate and monitor (step 4, v3) | AWS realisation of the evaluation and monitoring loop | <img src="aws_step4_lvl2_v3_evaluate-and-monitor.png" alt="AWS evaluate and monitor" width="480"><br><a href="aws_step4_lvl2_v3_evaluate-and-monitor.drawio">aws_step4_lvl2_v3_evaluate-and-monitor.drawio</a> |
