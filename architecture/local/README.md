# Local prototype architecture

Realisation copies of the AWS Level 2 drawings for the local prototype profile ([ADR-0023](../../ADR/0023-local-prototype-profile.md)). Each file is a copy of its AWS source with only the local stand-in and deferred boxes swapped; every other container, queue, and store keeps its production name, and the copy is compared line for line with its source.

Dashed borders mark a local stand-in, named in the box. Grey marks a capability deferred in v1; see [docs/v1-scope.md](../../docs/v1-scope.md). All drawings are Draft.

The profile has no Level 1 drawing (the system context is unchanged) and no Level 3 drawings of its own (the code-layout Level 3 drawings are shared by both profiles). Each drawing has a committed PNG render, exported at the highest scale draw.io can paint in one canvas (long edge ≥ 4000 px) with `make drawings-png`.

| Local file | Realises | AWS source |
| --- | --- | --- |
| [local_step1_lvl2_v1_document-ingestion.drawio](local_step1_lvl2_v1_document-ingestion.drawio) | Step 1: document ingestion | [aws_step1_lvl2_v16_document-ingestion.drawio](../aws/aws_step1_lvl2_v16_document-ingestion.drawio) |
| [local_step2_lvl2_v1_embed-and-index.drawio](local_step2_lvl2_v1_embed-and-index.drawio) | Step 2: embed and index | [aws_step2_lvl2_v5_embed-and-index.drawio](../aws/aws_step2_lvl2_v5_embed-and-index.drawio) |
| [local_step3_lvl2_v2_retrieve-generate-stream.drawio](local_step3_lvl2_v2_retrieve-generate-stream.drawio) | Step 3: retrieve, generate, cite, stream and authorize | [aws_step3_lvl2_v8_retrieve-generate-stream.drawio](../aws/aws_step3_lvl2_v8_retrieve-generate-stream.drawio) |
| [local_step4_lvl2_v2_evaluate-and-monitor.drawio](local_step4_lvl2_v2_evaluate-and-monitor.drawio) | Step 4: evaluate and monitor | [aws_step4_lvl2_v4_evaluate-and-monitor.drawio](../aws/aws_step4_lvl2_v4_evaluate-and-monitor.drawio) |
