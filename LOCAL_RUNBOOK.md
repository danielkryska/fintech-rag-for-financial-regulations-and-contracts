# Local runbook

The local profile runs the same code, contracts, stores, queues, and security rules on local
stand-in infrastructure ([ADR-0023](ADR/0023-local-prototype-profile.md)). You need Docker (or
Podman), GNU Make, Python 3.12 with Poetry, and Node.js 22.

1. `make bootstrap` creates the gitignored `local/.env.local` with generated local secrets. `make up`
   runs it for you; run it first if you want to inspect the generated values.
2. `make up` starts MiniStack (AWS emulation), Keycloak, OpenSearch, the NER service, Jaeger, the
   OTel collector, Prometheus, and Grafana, and prints their endpoints.
3. Deploy the backend into MiniStack: `make tf-bootstrap` (one-time state bucket), then
   `make tf-network`, then `make tf-apply`. `make tf-apply` stages the Lambda dependencies, lets
   Terraform pack the handler and layer artifacts, and creates the API Gateway routes;
   `make identity-check` verifies the Keycloak realm, clients, and users. It also creates the
   `rag-pii-map-local` entity registry and the `alias/rag-pii-map-local` key. Terraform supplies
   the local PII Lambda's `NER_URL`, `PII_MAP_TABLE`, and `PII_KEY_ALIAS` from `terraform.tfvars`
   and module outputs; `local/.env.local` carries the matching values for host-facing runs such as
   the integration tests.
4. Run the backend gates with `make lint` and `make test` (they also run the UI lint, type check,
   and tests when `ui/package.json` exists). `make test` excludes the `integration` marker; the
   integration tests need the running stack from step 3.
5. Run the UI dev server with `cd ui && npm install && npm run dev`, then open
   <http://localhost:5173>.

The UI reads `ui/.env.example`; copy it to `ui/.env.local` to override the defaults.

| Setting | Local default |
| --- | --- |
| API base URL (`VITE_API_BASE_URL`) | `terraform -chdir=infrastructure/envs/local output -raw api_local_invoke_url` |
| OIDC issuer (`VITE_OIDC_ISSUER`) | `http://localhost:8080/realms/rag` |
| Client id (`VITE_OIDC_CLIENT_ID`) | `rag-web` |
| Mocks (`VITE_ENABLE_MOCKS`) | `true` (MSW mocks; set `false` to call the local API) |

The OIDC issuer is the Keycloak realm `rag`; the local users, roles, and clients are described in
[local/keycloak/README.md](local/keycloak/README.md).

## Local model prerequisite

The embedding worker runs inside MiniStack and reaches host Ollama through `host.docker.internal`.
When Podman/WSL is in use, `make bootstrap` writes `HOST_GATEWAY_IP` (the Podman/WSL host gateway,
the Windows host) into `local/.env.local`, and `local/docker-compose.yml` maps
`host.docker.internal` to it (falling back to `host-gateway` under Docker). Start Ollama on the host
and pull the embedding model with `ollama pull bge-m3`. If the embedding worker logs
`DEPENDENCY_UNAVAILABLE`, verify this path first: Ollama listening on the host, the model present,
and `HOST_GATEWAY_IP` reachable from the MiniStack container.

## Index rebuild

`make index-rebuild NEW_VERSION=<n>` rebuilds the chunk index into a new physical index. It runs
`rag.index_writer.rebuild` against the local chunk store and embedding cache, creates
`rag-chunks-v<n>`, swaps both the read and write aliases in one call, and reports the old index to
keep for seven days (`INDEX_OLD_VERSION_RETENTION_DAYS`, default 7). It reads `OPENSEARCH_URL`,
`CHUNKS_TABLE=rag-chunks-local`, and `EMBEDDING_MODEL=bge-m3` from `local/.env.local` (the defaults
in `local/.env.example`). A missing cached vector stops the rebuild with `DEPENDENCY_UNAVAILABLE`
rather than re-embedding.

## Observability

`make up` also starts the local observability stack. Jaeger and Prometheus are open; Grafana uses
the admin credentials generated into `local/.env.local` by `make bootstrap`
(`GRAFANA_ADMIN_USER`, `GRAFANA_ADMIN_PASSWORD`).

| Tool | URL | Use it for |
| --- | --- | --- |
| Grafana | <http://localhost:3000> | Provisioned dashboards and alerting |
| Jaeger | <http://localhost:16686> | Distributed traces for an ingestion or question path |
| Prometheus | <http://localhost:9090> | Scrape targets and the raw metrics behind the dashboards |

Open Grafana at <http://localhost:3000>, sign in with the `local/.env.local` credentials, open the
**RAG** folder, and select **RAG local overview**; use Prometheus for ad-hoc metric queries and
Jaeger to follow one trace across services.

Dashboards are code: JSON files in `local/grafana/dashboards/`, provisioned by
`local/grafana/provisioning/dashboards/dashboards.yml` into the Grafana folder `RAG` and polled
every 30 seconds without a restart. The committed dashboard is **RAG local overview**
(`rag-overview.json`: OTel collector and Prometheus scrape health). Alerting is provisioned from
`local/grafana/provisioning/alerting/`; rule files placed there load when Grafana starts. Access,
layout, datasources, and how to add a dashboard or alert rule are in
[local/grafana/README.md](local/grafana/README.md).

Logs are the Compose service and function output: `make logs` follows all services. Log lines
carry ids, codes, and counts only; tokens, request bodies, and filenames are never logged, so a
document's display name is not searchable in the logs. Resolve the name to its document id with
the file list (`GET /documents?q=<name>` in the UI or API), then filter the stream by that id:

```bash
make logs | grep 'doc_id=<document-id>'          # Bash / Git Bash
make logs | Select-String 'doc_id=<document-id>' # PowerShell
```

Registration and HTTP lines also carry `message_id` and `request_id`, which follow one request.
v1 has no log store or Loki datasource; use Jaeger for the request-level trace across services.
