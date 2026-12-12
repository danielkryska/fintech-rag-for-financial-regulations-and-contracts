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
  RAG_PII_HYDRATION_CLIENT_SECRET
  RAG_QUERY_PREP_CLIENT_SECRET
  RAG_RETRIEVE_CLIENT_SECRET
  RAG_CONTEXT_BUILDER_CLIENT_SECRET
  RAG_ANSWER_CLIENT_SECRET
  VALKEY_PASSWORD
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

# Compose interpolates VALKEY_PASSWORD, but host-facing tools read the URL
# directly, so fold the generated password into the host-facing VALKEY_URL.
valkey_password="$(grep -E '^VALKEY_PASSWORD=' "$target" | head -n 1 | cut -d= -f2- || true)"
if [[ -n "$valkey_password" ]] && grep -q '__VALKEY_PASSWORD__' "$target"; then
  sed -i "s|__VALKEY_PASSWORD__|${valkey_password}|g" "$target"
fi

# Podman's host-gateway address is not reachable from WSL in every setup. Write
# the WSL default gateway (the Windows host) so compose maps host.docker.internal
# to an address the containers can reach; the value is refreshed on each run.
if command -v podman >/dev/null 2>&1; then
  host_gateway="$(podman machine ssh "ip route show default" 2>/dev/null | awk 'NR==1 {print $3}' || true)"
  if [[ -n "$host_gateway" ]]; then
    if grep -qE '^HOST_GATEWAY_IP=' "$target"; then
      sed -i "s|^HOST_GATEWAY_IP=.*|HOST_GATEWAY_IP=${host_gateway}|" "$target"
    else
      printf '\nHOST_GATEWAY_IP=%s\n' "$host_gateway" >>"$target"
    fi
  fi
fi

chmod 600 "$target" 2>/dev/null || true
echo "bootstrap: wrote $target (generated local passwords and client secrets; not committed)"
echo "bootstrap: local models use Ollama; pull the tiers with: ollama pull qwen2.5:7b-instruct && ollama pull llama3.2:3b"
