# Rebuild the chunks index

The chunks index is derived data. The read alias `rag-chunks` and the write alias `rag-chunks-write`
point at one physical index `rag-chunks-v<n>`; the DynamoDB chunk store is the text source of truth
and the embedding cache holds every vector keyed by `EMB#<embeddingModel>#<contentHash>`
([ADR-0010](../../ADR/0010-hybrid-retrieval-engine-and-index-topology.md),
[ADR-0024](../../ADR/0024-embedding-cache-ownership-and-placement.md)). Rebuild after an
embedding-model change, a mapping change, or HNSW tuning; the cache means a rebuild does not
re-embed ([ADR-0009](../../ADR/0009-embedding-model-and-dimension-policy.md)).

## Before you start

- Confirm the target embedding model's cached vectors exist for every child chunk. A missing vector
  aborts the rebuild, so run the embed step first.
- Confirm `OPENSEARCH_URL`, `CHUNKS_INDEX_ALIAS` (default `rag-chunks`),
  `CHUNKS_INDEX_WRITE_ALIAS` (default `rag-chunks-write`), `CHUNKS_INDEX_VERSION` (the current
  version), and the AWS endpoint and credentials used for the `rag-chunks` table.
- Pick `NEW_VERSION` greater than the current version; the command refuses to reuse or go back.
- Announce the window: the read alias flips in one call, so queries see the old or the new index,
  never a mix.

## Run

```bash
cd backend
poetry run python -m rag.index_writer.rebuild --new-version "$NEW_VERSION" --embedding-model "$EMBEDDING_MODEL"
```

Locally, `make index-rebuild NEW_VERSION=<n>` from the repository root wraps the same command with
the local environment and credentials. Against the target profile, set the same variables and
credentials as the indexing slice.

The command creates `rag-chunks-v$NEW_VERSION` with `refresh_interval: -1` and 0 replicas, loads
every child chunk and its cached vector into bulk requests of at most 500 actions or 5 MB, restores
`refresh_interval: 1s` and the environment replica count, swaps both aliases in one `_aliases` call,
and verifies each alias resolves to exactly the new index. It prints the old index and the retention
period (default 7 days, `INDEX_OLD_VERSION_RETENTION_DAYS`).

## Verify

```bash
curl -s "$OPENSEARCH_URL/_alias/$CHUNKS_INDEX_ALIAS" | jq 'keys'
curl -s "$OPENSEARCH_URL/_alias/$CHUNKS_INDEX_WRITE_ALIAS" | jq 'keys'
curl -s "$OPENSEARCH_URL/rag-chunks-v$NEW_VERSION/_count" | jq '.count'
```

Each alias must return exactly `rag-chunks-v$NEW_VERSION`; the count must match the chunk store's
child count.

## Roll back

The old index still exists during the retention window. Swap both aliases back in one call:

```http
POST /_aliases
{"actions": [
  {"remove": {"index": "rag-chunks-v$NEW_VERSION", "alias": "rag-chunks"}},
  {"add":    {"index": "rag-chunks-v$OLD_VERSION", "alias": "rag-chunks"}},
  {"remove": {"index": "rag-chunks-v$NEW_VERSION", "alias": "rag-chunks-write"}},
  {"add":    {"index": "rag-chunks-v$OLD_VERSION", "alias": "rag-chunks-write", "is_write_index": true}}
]}
```

Then let the writer resume; do not rebuild into the old version number.

## After the retention window

Delete the old index (`DELETE /rag-chunks-v$OLD_VERSION`). The WORM source in S3 and the chunk store
are untouched ([ADR-0006](../../ADR/0006-data-lifecycle.md)).

## Tuning notes

- HNSW build parameters live in
  `backend/src/rag/workers/index_writer/data/index_template.json` (`m: 16`, `ef_construction: 128`).
  They are set at index creation, so changing them requires a rebuild.
- Query-time `ef_search` is `OPENSEARCH_KNN_EF_SEARCH` (default 100; the client raises it to at least
  `k`). `OPENSEARCH_QUERY_TIMEOUT_MS` (default 500) bounds each OpenSearch query. Raise `ef_search`
  for recall, lower it for latency, and measure on the golden set.
- Dense-only debugging: set `RETRIEVAL_DENSE_ONLY=true` to skip BM25 and rank by raw dense score
  (the worker logs `mode=denseOnly`). Set it back to `false`; hybrid retrieval is the production
  path.
