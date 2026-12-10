#!/bin/sh
# Render the committed realm template into the Keycloak import directory using
# the local-only secrets from the container environment, then start Keycloak.
# Keycloak 26.8 does not substitute ${env.*} placeholders in --import-realm, so
# this wrapper does it explicitly. The rendered file lives only in the container.
set -eu

src="/opt/rag/realm-rag.json"
dst="/opt/keycloak/data/import/realm-rag.json"

mkdir -p "$(dirname "$dst")"
cp "$src" "$dst"

for name in \
  RAG_ALICE_PASSWORD \
  RAG_BOB_PASSWORD \
  RAG_RITA_PASSWORD \
  RAG_EVAL_BOT_PASSWORD \
  RAG_BFF_CLIENT_SECRET \
  RAG_FILE_SERVICE_CLIENT_SECRET \
  RAG_INGEST_CLIENT_SECRET \
  RAG_EVAL_CLIENT_SECRET \
  RAG_PII_HYDRATION_CLIENT_SECRET \
  RAG_QUERY_PREP_CLIENT_SECRET \
  RAG_RETRIEVE_CLIENT_SECRET \
  RAG_CONTEXT_BUILDER_CLIENT_SECRET \
  RAG_ANSWER_CLIENT_SECRET; do
  eval "value=\${$name}"
  if [ -z "$value" ]; then
    echo "render-realm: $name is not set; run make bootstrap and make up" >&2
    exit 1
  fi
  escaped=$(printf '%s' "$value" | sed 's/[&|]/\\&/g')
  sed -i "s|\${env.$name}|$escaped|g" "$dst"
done

if grep -q '\${env\.' "$dst"; then
  echo "render-realm: unresolved \${env.*} placeholder in $src" >&2
  exit 1
fi

exec /opt/keycloak/bin/kc.sh start-dev --import-realm
