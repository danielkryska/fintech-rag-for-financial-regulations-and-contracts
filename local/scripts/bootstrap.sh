#!/usr/bin/env bash
# Generate local/.env.local from local/.env.example with fresh local-only secrets.
# Idempotent: existing values are kept; only missing values and __PLACEHOLDER__
# values are generated. The file is gitignored and is never committed.
set -euo pipefail

target="${1:-local/.env.local}"
example="${2:-local/.env.example}"

if [[ ! -f "$example" ]]; then
  echo "bootstrap: template not found: $example" >&2
  exit 1
fi

generate_secret() {
  if command -v openssl >/dev/null 2>&1; then
    openssl rand -hex 24
  elif command -v python3 >/dev/null 2>&1; then
    python3 -c 'import secrets; print(secrets.token_hex(24))'
  elif command -v python >/dev/null 2>&1; then
    python -c 'import secrets; print(secrets.token_hex(24))'
  else
    echo "bootstrap: openssl or python is required to generate secrets" >&2
    exit 1
  fi
}

created=0
if [[ ! -f "$target" ]]; then
  mkdir -p "$(dirname "$target")"
  cp "$example" "$target"
  created=1
fi

# MiniStack needs a Docker-compatible socket. Docker exposes /var/run/docker.sock;
# Podman exposes a per-user socket inside its machine. Only adjust the socket in a
# freshly created file; an existing file is left as the developer configured it.
if [[ "$created" -eq 1 ]] && command -v podman >/dev/null 2>&1 && ! command -v docker >/dev/null 2>&1; then
  socket="$(podman info --format '{{.Host.RemoteSocket.Path}}' 2>/dev/null | sed 's|^unix://||' || true)"
  if [[ -n "$socket" ]]; then
    sed -i "s|^DOCKER_SOCKET=.*|DOCKER_SOCKET=${socket}|" "$target"
  fi
fi

# Every value below is local-only. Existing non-placeholder values are preserved,
# so re-running bootstrap after a new step fills only the new placeholders.
managed_vars=(
  KEYCLOAK_ADMIN_PASSWORD
  GRAFANA_ADMIN_PASSWORD
  RAG_ALICE_PASSWORD
  RAG_BOB_PASSWORD
  RAG_RITA_PASSWORD
  RAG_EVAL_BOT_PASSWORD
  RAG_BFF_CLIENT_SECRET
  RAG_FILE_SERVICE_CLIENT_SECRET
  RAG_INGEST_CLIENT_SECRET
  RAG_EVAL_CLIENT_SECRET
)

for name in "${managed_vars[@]}"; do
  current="$(grep -E "^${name}=" "$target" | head -n 1 | cut -d= -f2- || true)"
  if [[ -z "$current" || "$current" == __*__ ]]; then
    value="$(generate_secret)"
    if grep -qE "^${name}=" "$target"; then
      sed -i "s|^${name}=.*|${name}=${value}|" "$target"
    else
      printf '\n%s=%s\n' "$name" "$value" >>"$target"
    fi
  fi
done

# Bring an older .env.local up to date with new non-secret keys from the example
# (for example OIDC_* and KEYCLOAK_INTERNAL_URL). Placeholder values are skipped;
# the managed loop above owns those.
while IFS= read -r line; do
  key="${line%%=*}"
  [[ -z "$key" || "$key" == \#* ]] && continue
  value="${line#*=}"
  [[ "$value" == __*__ ]] && continue
  if ! grep -qE "^${key}=" "$target"; then
    printf '\n%s\n' "$line" >>"$target"
  fi
done < <(grep -vE '^[[:space:]]*(#|$)' "$example")

chmod 600 "$target" 2>/dev/null || true
echo "bootstrap: wrote $target (generated local passwords and client secrets; not committed)"
echo "bootstrap: local models use Ollama; start it and pull the configured model, for example: ollama pull llama3.2:3b"
