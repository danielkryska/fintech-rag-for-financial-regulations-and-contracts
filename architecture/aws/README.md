# AWS realisation

Platform-specific AWS realisation of the four Level 2 flows. Drawn by `architect-aws` after the high-level ADRs and Levels 1 and 2 are confirmed; reviewed through the `/create-c4` gate. The system-wide drawings live in [../c4/](../c4/); the drawing standard lives in [.claude/commands/create-c4.md](../../.claude/commands/create-c4.md). The index is the C4 table in the [main README](../../README.md#architecture).

| Lvl | Version | Title | Description | Diagram |
| --- | --- | --- | --- | --- |
| Level 3 | v14 | Document ingestion | AWS realisation of the document ingestion flow | <img src="aws_step1_lvl2_v14_document-ingestion.png" alt="AWS document ingestion" width="480"><br><a href="aws_step1_lvl2_v14_document-ingestion.drawio">aws_step1_lvl2_v14_document-ingestion.drawio</a> |
| Level 3 | v3 | Embed and index | AWS realisation of the embed and index flow | <img src="aws_step2_lvl2_v3_embed-and-index.png" alt="AWS embed and index" width="480"><br><a href="aws_step2_lvl2_v3_embed-and-index.drawio">aws_step2_lvl2_v3_embed-and-index.drawio</a> |
| Level 3 | v5 | Retrieve, generate, cite, stream, authorize | AWS realisation of the question and answer path | <img src="aws_step3_lvl2_v5_retrieve-generate-stream.png" alt="AWS retrieve, generate, cite, stream, authorize" width="480"><br><a href="aws_step3_lvl2_v5_retrieve-generate-stream.drawio">aws_step3_lvl2_v5_retrieve-generate-stream.drawio</a> |
| Level 3 | v2 | Evaluate and monitor | AWS realisation of the evaluation and monitoring loop | <img src="aws_step4_lvl2_v2_evaluate-and-monitor.png" alt="AWS evaluate and monitor" width="480"><br><a href="aws_step4_lvl2_v2_evaluate-and-monitor.drawio">aws_step4_lvl2_v2_evaluate-and-monitor.drawio</a> |
