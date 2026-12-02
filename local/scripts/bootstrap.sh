#!/usr/bin/env bash
# Generate local/.env.local from local/.env.example with fresh local-only secrets.
# Idempotent: an existing .env.local is never overwritten.
set -euo pipefail

target="${1:-local/.env.local}"
example="${2:-local/.env.example}"

if [[ -f "$target" ]]; then
  echo "bootstrap: $target already exists; leaving it unchanged"
  exit 0
fi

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

# MiniStack needs a Docker-compatible socket. Docker exposes /var/run/docker.sock;
# Podman exposes a per-user socket inside its machine.
socket="/var/run/docker.sock"
if command -v podman >/dev/null 2>&1 && ! command -v docker >/dev/null 2>&1; then
  detected="$(podman info --format '{{.Host.RemoteSocket.Path}}' 2>/dev/null | sed 's|^unix://||' || true)"
  if [[ -n "$detected" ]]; then
    socket="$detected"
  fi
fi

keycloak_password="$(generate_secret)"
grafana_password="$(generate_secret)"

mkdir -p "$(dirname "$target")"
sed \
  -e "s|__KEYCLOAK_ADMIN_PASSWORD__|${keycloak_password}|g" \
  -e "s|__GRAFANA_ADMIN_PASSWORD__|${grafana_password}|g" \
  -e "s|^DOCKER_SOCKET=.*|DOCKER_SOCKET=${socket}|" \
  "$example" >"$target"

chmod 600 "$target" 2>/dev/null || true
echo "bootstrap: wrote $target (generated local passwords; not committed)"
echo "bootstrap: local models use Ollama; start it and pull the configured model, for example: ollama pull llama3.2:3b"
