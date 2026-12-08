# Architecture

This folder holds every architecture drawing for the project. The C4 views describe the system
once for every platform; the platform views show how the same flows are realised on AWS, Azure,
Kubernetes, and GCP; the local prototype views are the stand-ins used by the community edition.
Decisions live in [ADR/README.md](../ADR/README.md); the drawings here realise them and never
override them.

Each `.drawio` source has a committed PNG render. The renders are exported at the highest scale
draw.io can paint in one canvas (long edge ≥ 4000 px) with `make drawings-png`, and are never
committed blurry, downscaled, or half-blank. Open a `.drawio` file in
[diagrams.net](https://app.diagrams.net) (File → Open from → URL, with the file's raw link) or
with the VS Code drawio extension to inspect or edit the source diagram.

The local prototype profile ([ADR-0023](../ADR/0023-local-prototype-profile.md)) runs the same
containers on local stand-in infrastructure; its realisation copies of the four Level 2 drawings
are in [local/](local/README.md).

## C4 views

The system-wide views. Levels 1 and 2 are platform-neutral; Level 3 shows the implemented code
layout and is AWS-specific by the repository's recorded naming convention (see
[ARCHITECTURE.md](../ARCHITECTURE.md)).

| Level | View | Description | Diagram | Local prototype |
| --- | --- | --- | --- | --- |
| 1 | System context | Who uses the assistant and which external systems it depends on | <img src="c4/lvl1_v5_system_context.png" alt="System context" width="240"><br><a href="c4/lvl1_v5_system_context.drawio">lvl1_v5_system_context.drawio</a> | — |
| 2 | Document ingestion | Upload, registration, hierarchical chunking, and the hand-off to embedding | <img src="c4/step1_lvl2_v10_document-ingestion.png" alt="Document ingestion" width="240"><br><a href="c4/step1_lvl2_v10_document-ingestion.drawio">step1_lvl2_v10_document-ingestion.drawio</a> | <a href="local/local_step1_lvl2_v1_document-ingestion.drawio">local_step1_lvl2_v1_document-ingestion.drawio</a> |
| 2 | Embed and index | Event-driven embedding and index writes to the hybrid search index (BM25 + k-NN) and the chunk store | <img src="c4/step2_lvl2_v6_embed-and-index.png" alt="Embed and index" width="240"><br><a href="c4/step2_lvl2_v6_embed-and-index.drawio">step2_lvl2_v6_embed-and-index.drawio</a> | <a href="local/local_step2_lvl2_v1_embed-and-index.drawio">local_step2_lvl2_v1_embed-and-index.drawio</a> |
| 2 | Retrieve, generate, cite, stream, authorize | The question and answer path: retrieval, reranking, generation, citations, and SSE streaming | <img src="c4/step3_lvl2_v9_retrieve-generate-stream.png" alt="Retrieve and generate" width="240"><br><a href="c4/step3_lvl2_v9_retrieve-generate-stream.drawio">step3_lvl2_v9_retrieve-generate-stream.drawio</a> | <a href="local/local_step3_lvl2_v1_retrieve-generate-stream.drawio">local_step3_lvl2_v1_retrieve-generate-stream.drawio</a> |
| 2 | Evaluate and monitor | Evaluation loop: golden set, RAG triad metrics, CI regression gate, feedback, and monitoring | <img src="c4/step4_lvl2_v5_evaluate-and-monitor.png" alt="Evaluate and monitor" width="240"><br><a href="c4/step4_lvl2_v5_evaluate-and-monitor.drawio">step4_lvl2_v5_evaluate-and-monitor.drawio</a> | <a href="local/local_step4_lvl2_v1_evaluate-and-monitor.drawio">local_step4_lvl2_v1_evaluate-and-monitor.drawio</a> |
| 3 | PII redaction & chunk writer (step 1, v3, Confirmed) | Three-layer `pii_worker`: Lambda local / ECS Fargate in the target, one redaction worker with in-code rule detectors and NER spans, deterministic placeholders, the encrypted DynamoDB entity registry, the counts-only audit, the StepDone hand-off, and an AWS platform-annotation panel | <img src="c4/step1_lvl3_v3_pii-redaction-chunk-writer.png" alt="PII redaction and chunk writer" width="240"><br><a href="c4/step1_lvl3_v3_pii-redaction-chunk-writer.drawio">step1_lvl3_v3_pii-redaction-chunk-writer.drawio</a> | — |
| 3 | File service / BFF routes (step 1, v1, Confirmed) | File CRUD, presigned upload, registration hand-off to the orchestrator, retry, tenant/ACL filtering, name search, and archive across DynamoDB, S3, OpenSearch, and WORM audit | <img src="c4/step1_lvl3_v1_file-service.png" alt="File service" width="240"><br><a href="c4/step1_lvl3_v1_file-service.drawio">step1_lvl3_v1_file-service.drawio</a> | — |
| 3 | Processing orchestrator (step 2, aws, v1, Confirmed) | Event-driven Lambda orchestrator: conditional temp-meta transitions, document mirror, quarantine, WORM audit, and the three FIFO worker queues | <img src="c4/step2_lvl3_v1_processing-orchestrator.png" alt="Processing orchestrator" width="240"><br><a href="c4/step2_lvl3_v1_processing-orchestrator.drawio">step2_lvl3_v1_processing-orchestrator.drawio</a> | — |
| 3 | PDF extraction worker (step 2, aws, v1, Confirmed) | PDF text-layer extraction, section-aware chunking with tiktoken, `extract/` artifact, and the extraction step hand-off | <img src="c4/step2_lvl3_v1_pdf-extraction-worker.png" alt="PDF extraction worker" width="240"><br><a href="c4/step2_lvl3_v1_pdf-extraction-worker.drawio">step2_lvl3_v1_pdf-extraction-worker.drawio</a> | — |
| 3 | Temp registration worker (step 2, aws, v1, Confirmed) | Promotion to WORM `rag-processed`, manifest with content hashes, PROCESSED write, one-shot audit, EventBridge FileProcessed, and the promotion step hand-off | <img src="c4/step2_lvl3_v1_temp-registration-worker.png" alt="Temp registration worker" width="240"><br><a href="c4/step2_lvl3_v1_temp-registration-worker.drawio">step2_lvl3_v1_temp-registration-worker.drawio</a> | — |
| 3 | Indexing coordinator (step 2, aws, v1, Superseded by c4/step2_lvl3_v2_indexing-coordinator.drawio) | Consumes the FileProcessed event on `rag-indexing-prod`, sets INDEXING idempotently, and fans child chunk ids into ≤64-id EmbedJob batches on the FIFO embedding queue | <img src="c4/step2_lvl3_v1_indexing-coordinator.png" alt="Indexing coordinator" width="240"><br><a href="c4/step2_lvl3_v1_indexing-coordinator.drawio">step2_lvl3_v1_indexing-coordinator.drawio</a> | — |
| 3 | Indexing coordinator (step 2, aws, v2, Confirmed) | Consumes the FileProcessed event on `rag-indexing-prod` from the promotion and ACL/class re-index producers, sets or re-plans INDEXING, and fans child chunk ids into ≤64-id EmbedJob batches (cache-served) | <img src="c4/step2_lvl3_v2_indexing-coordinator.png" alt="Indexing coordinator" width="240"><br><a href="c4/step2_lvl3_v2_indexing-coordinator.drawio">step2_lvl3_v2_indexing-coordinator.drawio</a> | — |
| 3 | Embedding worker (step 2, aws, v1, Superseded by c4/step2_lvl3_v2_embedding-worker.drawio) | Cache-first embedding worker: reads processed chunks, reuses the content-hash cache, embeds misses on Bedrock Titan (or bge-m3 locally), and hands IndexWriteJob ids to the index writer | <img src="c4/step2_lvl3_v1_embedding-worker.png" alt="Embedding worker" width="240"><br><a href="c4/step2_lvl3_v1_embedding-worker.drawio">step2_lvl3_v1_embedding-worker.drawio</a> | — |
| 3 | Embedding worker (step 2, aws, v2, Confirmed) | Cache-first embedding worker: reads processed chunks, reuses the content-hash cache, embeds misses on Bedrock Titan (16 concurrent single-text requests) or bge-m3 locally, and hands IndexWriteJob ids to the index writer | <img src="c4/step2_lvl3_v2_embedding-worker.png" alt="Embedding worker" width="240"><br><a href="c4/step2_lvl3_v2_embedding-worker.drawio">step2_lvl3_v2_embedding-worker.drawio</a> | — |
| 3 | Index writer (step 2, aws, v1, Superseded by c4/step2_lvl3_v2_index-writer.drawio) | Writes chunk items, the BM25/k-NN OpenSearch index, aliases and old-version replacement, and sets INDEXED on the last batch | <img src="c4/step2_lvl3_v1_index-writer.png" alt="Index writer" width="240"><br><a href="c4/step2_lvl3_v1_index-writer.drawio">step2_lvl3_v1_index-writer.drawio</a> | — |
| 3 | Index writer (step 2, aws, v2, Confirmed) | Writes chunk items with the current rag-documents ACL/class, the BM25/k-NN OpenSearch index, aliases and old-version replacement, and sets INDEXED on the last batch | <img src="c4/step2_lvl3_v2_index-writer.png" alt="Index writer" width="240"><br><a href="c4/step2_lvl3_v2_index-writer.drawio">step2_lvl3_v2_index-writer.drawio</a> | — |
| 3 | Query preparation worker (step 3) | Low-level architecture of the step-3 query preparation container | <img src="c4/step3_lvl3_v4_query-preparation-worker.png" alt="Query preparation worker" width="240"><br><a href="c4/step3_lvl3_v4_query-preparation-worker.drawio">step3_lvl3_v4_query-preparation-worker.drawio</a> | — |
| 3 | Retrieve & rerank worker (step 3) | Low-level architecture of the step-3 retrieval and reranking container | <img src="c4/step3_lvl3_v2_retrieve-rerank-worker.png" alt="Retrieve and rerank worker" width="240"><br><a href="c4/step3_lvl3_v2_retrieve-rerank-worker.drawio">step3_lvl3_v2_retrieve-rerank-worker.drawio</a> | — |
| 3 | Answer worker (step 3) | Low-level architecture of the step-3 answer generation container | <img src="c4/step3_lvl3_v2_answer-worker.png" alt="Answer worker" width="240"><br><a href="c4/step3_lvl3_v2_answer-worker.drawio">step3_lvl3_v2_answer-worker.drawio</a> | — |
| 3 | API Gateway REQUEST authorizer (step 3, v1, Draft) | RS256 JWT verification, claims extraction, allow/deny policy, 60 s authorizer result cache; entitlements resolved at query time | <img src="c4/step3_lvl3_v1_api-authorizer.png" alt="API authorizer" width="240"><br><a href="c4/step3_lvl3_v1_api-authorizer.drawio">step3_lvl3_v1_api-authorizer.drawio</a> | — |
| 3 | Evaluation service (step 4) | Low-level architecture of the step-4 evaluation container | <img src="c4/step4_lvl3_v2_evaluation-service.png" alt="Evaluation service" width="240"><br><a href="c4/step4_lvl3_v2_evaluation-service.drawio">step4_lvl3_v2_evaluation-service.drawio</a> | — |

## Platform views

The four Level 2 flows realised on each platform. Each platform keeps its own notes in its
folder's README.

### AWS

[AWS notes](aws/README.md)

| Flow | Diagram |
| --- | --- |
| Document ingestion | <img src="aws/aws_step1_lvl2_v16_document-ingestion.png" alt="AWS document ingestion" width="240"><br><a href="aws/aws_step1_lvl2_v16_document-ingestion.drawio">aws_step1_lvl2_v16_document-ingestion.drawio</a> |
| Embed and index | <img src="aws/aws_step2_lvl2_v5_embed-and-index.png" alt="AWS embed and index" width="240"><br><a href="aws/aws_step2_lvl2_v5_embed-and-index.drawio">aws_step2_lvl2_v5_embed-and-index.drawio</a> |
| Retrieve, generate, cite, stream, authorize | <img src="aws/aws_step3_lvl2_v7_retrieve-generate-stream.png" alt="AWS retrieve and generate" width="240"><br><a href="aws/aws_step3_lvl2_v7_retrieve-generate-stream.drawio">aws_step3_lvl2_v7_retrieve-generate-stream.drawio</a> |
| Evaluate and monitor | <img src="aws/aws_step4_lvl2_v3_evaluate-and-monitor.png" alt="AWS evaluate and monitor" width="240"><br><a href="aws/aws_step4_lvl2_v3_evaluate-and-monitor.drawio">aws_step4_lvl2_v3_evaluate-and-monitor.drawio</a> |

### Azure

[Azure notes](azure/README.md)

| Flow | Diagram |
| --- | --- |
| Document ingestion | <img src="azure/azure_step1_lvl2_v2_document-ingestion.png" alt="Azure document ingestion" width="240"><br><a href="azure/azure_step1_lvl2_v2_document-ingestion.drawio">azure_step1_lvl2_v2_document-ingestion.drawio</a> |
| Embed and index | <img src="azure/azure_step2_lvl2_v2_embed-and-index.png" alt="Azure embed and index" width="240"><br><a href="azure/azure_step2_lvl2_v2_embed-and-index.drawio">azure_step2_lvl2_v2_embed-and-index.drawio</a> |
| Retrieve, generate, cite, stream, authorize | <img src="azure/azure_step3_lvl2_v2_retrieve-generate-stream.png" alt="Azure retrieve and generate" width="240"><br><a href="azure/azure_step3_lvl2_v2_retrieve-generate-stream.drawio">azure_step3_lvl2_v2_retrieve-generate-stream.drawio</a> |
| Evaluate and monitor | <img src="azure/azure_step4_lvl2_v2_evaluate-and-monitor.png" alt="Azure evaluate and monitor" width="240"><br><a href="azure/azure_step4_lvl2_v2_evaluate-and-monitor.drawio">azure_step4_lvl2_v2_evaluate-and-monitor.drawio</a> |

### Kubernetes

[Kubernetes notes](k8s/README.md)

| Flow | Diagram |
| --- | --- |
| Document ingestion | <img src="k8s/k8s_step1_lvl2_v2_document-ingestion.png" alt="Kubernetes document ingestion" width="240"><br><a href="k8s/k8s_step1_lvl2_v2_document-ingestion.drawio">k8s_step1_lvl2_v2_document-ingestion.drawio</a> |
| Embed and index | <img src="k8s/k8s_step2_lvl2_v2_embed-and-index.png" alt="Kubernetes embed and index" width="240"><br><a href="k8s/k8s_step2_lvl2_v2_embed-and-index.drawio">k8s_step2_lvl2_v2_embed-and-index.drawio</a> |
| Retrieve, generate, cite, stream, authorize | <img src="k8s/k8s_step3_lvl2_v2_retrieve-generate-stream.png" alt="Kubernetes retrieve and generate" width="240"><br><a href="k8s/k8s_step3_lvl2_v2_retrieve-generate-stream.drawio">k8s_step3_lvl2_v2_retrieve-generate-stream.drawio</a> |
| Evaluate and monitor | <img src="k8s/k8s_step4_lvl2_v2_evaluate-and-monitor.png" alt="Kubernetes evaluate and monitor" width="240"><br><a href="k8s/k8s_step4_lvl2_v2_evaluate-and-monitor.drawio">k8s_step4_lvl2_v2_evaluate-and-monitor.drawio</a> |

### GCP

[GCP notes](gcp/README.md)

| Flow | Diagram |
| --- | --- |
| Document ingestion | <img src="gcp/gcp_step1_lvl2_v1_document-ingestion.png" alt="GCP document ingestion" width="240"><br><a href="gcp/gcp_step1_lvl2_v1_document-ingestion.drawio">gcp_step1_lvl2_v1_document-ingestion.drawio</a> |
| Embed and index | <img src="gcp/gcp_step2_lvl2_v1_embed-and-index.png" alt="GCP embed and index" width="240"><br><a href="gcp/gcp_step2_lvl2_v1_embed-and-index.drawio">gcp_step2_lvl2_v1_embed-and-index.drawio</a> |
| Retrieve, generate, cite, stream, authorize | <img src="gcp/gcp_step3_lvl2_v1_retrieve-generate-stream.png" alt="GCP retrieve and generate" width="240"><br><a href="gcp/gcp_step3_lvl2_v1_retrieve-generate-stream.drawio">gcp_step3_lvl2_v1_retrieve-generate-stream.drawio</a> |
| Evaluate and monitor | <img src="gcp/gcp_step4_lvl2_v1_evaluate-and-monitor.png" alt="GCP evaluate and monitor" width="240"><br><a href="gcp/gcp_step4_lvl2_v1_evaluate-and-monitor.drawio">gcp_step4_lvl2_v1_evaluate-and-monitor.drawio</a> |

## Local prototype

[Local prototype notes](local/README.md)

| Flow | Diagram |
| --- | --- |
| Document ingestion | <img src="local/local_step1_lvl2_v1_document-ingestion.png" alt="Local document ingestion" width="240"><br><a href="local/local_step1_lvl2_v1_document-ingestion.drawio">local_step1_lvl2_v1_document-ingestion.drawio</a> |
| Embed and index | <img src="local/local_step2_lvl2_v1_embed-and-index.png" alt="Local embed and index" width="240"><br><a href="local/local_step2_lvl2_v1_embed-and-index.drawio">local_step2_lvl2_v1_embed-and-index.drawio</a> |
| Retrieve, generate, cite, stream, authorize | <img src="local/local_step3_lvl2_v1_retrieve-generate-stream.png" alt="Local retrieve and generate" width="240"><br><a href="local/local_step3_lvl2_v1_retrieve-generate-stream.drawio">local_step3_lvl2_v1_retrieve-generate-stream.drawio</a> |
| Evaluate and monitor | <img src="local/local_step4_lvl2_v1_evaluate-and-monitor.png" alt="Local evaluate and monitor" width="240"><br><a href="local/local_step4_lvl2_v1_evaluate-and-monitor.drawio">local_step4_lvl2_v1_evaluate-and-monitor.drawio</a> |
