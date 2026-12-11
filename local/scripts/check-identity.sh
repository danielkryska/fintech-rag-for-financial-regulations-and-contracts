#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
env_file="${1:-$root/local/.env.local}"
[[ -f "$env_file" ]] || { echo "identity-check: missing $env_file; run make bootstrap" >&2; exit 1; }

set -a
# shellcheck disable=SC1090
. "$env_file"
set +a

base="${KEYCLOAK_URL:-http://localhost:8080}"
realm="rag"
fail() { echo "identity-check: FAIL: $*" >&2; exit 1; }
pass() { echo "identity-check: ok - $*"; }

admin_token() {
  curl -fsS -X POST "$base/realms/master/protocol/openid-connect/token" \
    -H 'Content-Type: application/x-www-form-urlencoded' \
    --data-urlencode 'client_id=admin-cli' \
    --data-urlencode "username=${KEYCLOAK_ADMIN:-admin}" \
    --data-urlencode "password=${KEYCLOAK_ADMIN_PASSWORD:?missing}" \
    --data-urlencode 'grant_type=password' \
    | python -c 'import sys,json; print(json.load(sys.stdin)["access_token"])'
}

at="$(admin_token 2>/dev/null)" || fail "cannot obtain an admin token from $base (is the stack up?)"
auth="Authorization: Bearer $at"
admin="$base/admin/realms/$realm"

curl -fsS "$admin" -H "$auth" >/dev/null || fail "realm $realm not found"
pass "realm $realm exists"

roles="$(curl -fsS "$admin/roles" -H "$auth" \
  | python -c 'import sys,json; print(",".join(sorted(r["name"] for r in json.load(sys.stdin))))')"
for want in user records-admin engineer ci-runner; do
  [[ ",$roles," == *",$want,"* ]] || fail "role $want missing (have: $roles)"
done
pass "roles: $roles"

# Groups. Keycloak 26 returns only top-level groups plus a subGroupCount; the
# children live under /groups/{id}/children.
groups_json="$(curl -fsS "$admin/groups" -H "$auth")"
acme_id="$(printf '%s' "$groups_json" | python -c 'import sys,json
groups=json.load(sys.stdin)
match=[g for g in groups if g.get("name")=="acme"]
print(match[0]["id"] if match else "")')"
[[ -n "$acme_id" ]] || fail "group /acme missing"
group_paths="/acme"
if [[ -n "$acme_id" ]]; then
  children="$(curl -fsS "$admin/groups/$acme_id/children" -H "$auth")"
  child_paths="$(printf '%s' "$children" | python -c 'import sys,json; print(",".join(sorted(g["path"] for g in json.load(sys.stdin))))')"
  [[ -n "$child_paths" ]] && group_paths="$group_paths,$child_paths"
fi
for want in /acme/geneva /acme/zurich; do
  [[ ",$group_paths," == *",$want,"* ]] || fail "group $want missing (have: $group_paths)"
done
pass "groups: $group_paths"

check_user() {
  local username="$1" want_group="$2" want_roles="$3" user_id user_groups user_roles role
  user_id="$(curl -fsS "$admin/users?username=$username" -H "$auth" \
    | python -c 'import sys,json; d=json.load(sys.stdin); print(d[0]["id"] if d else "")')"
  [[ -n "$user_id" ]] || fail "user $username missing"
  user_groups="$(curl -fsS "$admin/users/$user_id/groups" -H "$auth" \
    | python -c 'import sys,json; print(",".join(sorted(g["path"] for g in json.load(sys.stdin))))')"
  user_roles="$(curl -fsS "$admin/users/$user_id/role-mappings/realm" -H "$auth" \
    | python -c 'import sys,json; print(",".join(sorted(r["name"] for r in json.load(sys.stdin))))')"
  if [[ -n "$want_group" ]]; then
    [[ ",$user_groups," == *",$want_group,"* ]] || fail "user $username is not in $want_group (have: $user_groups)"
  fi
  IFS=',' read -ra wanted <<<"$want_roles"
  for role in "${wanted[@]}"; do
    [[ ",$user_roles," == *",$role,"* ]] || fail "user $username is missing role $role (have: $user_roles)"
  done
  pass "user $username: groups=[$user_groups] roles=[$user_roles]"
}

check_user alice /acme/geneva user
check_user bob /acme/zurich user
check_user rita /acme/geneva user,records-admin
check_user eval-bot "" ci-runner

clients_json="$(curl -fsS "$admin/clients?max=200" -H "$auth")"
python - "$clients_json" <<'PY' || exit 1
import json, sys
clients = {c["clientId"]: c for c in json.loads(sys.argv[1])}
failures = []
web = clients.get("rag-web")
if not web:
    failures.append("rag-web missing")
else:
    if not web.get("publicClient"):
        failures.append("rag-web must be public")
    if web.get("attributes", {}).get("pkce.code.challenge.method") != "S256":
        failures.append("rag-web must use PKCE S256")
    if not web.get("standardFlowEnabled") or web.get("implicitFlowEnabled"):
        failures.append("rag-web must enable only the authorization-code flow")
for name in ("rag-bff", "rag-file-service", "rag-ingest", "rag-eval"):
    client = clients.get(name)
    if not client:
        failures.append(f"{name} missing")
        continue
    if client.get("publicClient"):
        failures.append(f"{name} must be confidential")
    if not client.get("serviceAccountsEnabled"):
        failures.append(f"{name} must enable service accounts")
if clients.get("rag-eval-user", {}).get("directAccessGrantsEnabled") is not True:
    failures.append("rag-eval-user must enable direct access grants")
if "rag-eval" in clients:
    mappers = clients["rag-eval"].get("protocolMappers", [])
    if not any(m.get("protocolMapper") == "oidc-hardcoded-role-mapper" for m in mappers):
        failures.append("rag-eval must map the ci-runner role")
for name in ("rag-pii-hydration", "rag-query-prep", "rag-retrieve", "rag-context-builder", "rag-answer"):
    client = clients.get(name)
    if not client:
        failures.append(f"{name} missing")
        continue
    if client.get("publicClient"):
        failures.append(f"{name} must be confidential")
    if not client.get("serviceAccountsEnabled"):
        failures.append(f"{name} must enable service accounts")
    if client.get("attributes", {}).get("standard.token.exchange.enabled") != "true":
        failures.append(f"{name} must enable token exchange")
if "rag-edge" not in clients:
    failures.append("rag-edge missing")
if failures:
    for f in failures:
        print(f"identity-check: FAIL: {f}", file=sys.stderr)
    raise SystemExit(1)
print("identity-check: ok - clients: public rag-web (PKCE S256) and rag-edge; confidential rag-bff, rag-file-service, rag-ingest, rag-eval, and the five query-hop clients; local rag-eval-user")
PY

web_token="$(curl -fsS -X POST "$base/realms/$realm/protocol/openid-connect/token" \
  -H 'Content-Type: application/x-www-form-urlencoded' \
  --data-urlencode 'client_id=rag-eval-user' \
  --data-urlencode 'username=alice' \
  --data-urlencode "password=${RAG_ALICE_PASSWORD:?missing}" \
  --data-urlencode 'grant_type=password' \
  | python -c 'import sys,json; print(json.load(sys.stdin)["access_token"])')" \
  || fail "password grant for alice failed"

python - "$web_token" <<'PY' || exit 1
import base64, json, sys
token = sys.argv[1]
payload = token.split(".")[1]
payload += "=" * (-len(payload) % 4)
claims = json.loads(base64.urlsafe_b64decode(payload))
failures = []
aud = claims.get("aud")
aud = [aud] if isinstance(aud, str) else (aud or [])
if "rag-bff" not in aud:
    failures.append(f"web token aud must contain rag-bff (have {aud})")
if "rag-edge" not in aud:
    failures.append(f"web token aud must contain rag-edge (have {aud})")
if claims.get("azp") != "rag-eval-user":
    failures.append(f"web token azp must be rag-eval-user (have {claims.get('azp')})")
if claims.get("tenant") != "acme":
    failures.append(f"tenant claim must be acme (have {claims.get('tenant')})")
if "/acme/geneva" not in (claims.get("groups") or []):
    failures.append(f"groups claim must contain /acme/geneva (have {claims.get('groups')})")
if "user" not in (claims.get("roles") or []):
    failures.append(f"roles claim must contain user (have {claims.get('roles')})")
if "nbf" not in claims:
    failures.append("nbf claim missing")
lifespan = claims.get("exp", 0) - claims.get("iat", 0)
if lifespan != 300:
    failures.append(f"web token lifespan must be 300 s (have {lifespan})")
if failures:
    for f in failures:
        print("identity-check: FAIL:", f, file=sys.stderr)
    raise SystemExit(1)
print(f"identity-check: ok - alice web token: aud={aud} azp={claims['azp']} tenant={claims['tenant']} groups={claims.get('groups')} roles={claims.get('roles')} lifespan={lifespan}s")
PY

exchanged="$(curl -fsS -X POST "$base/realms/$realm/protocol/openid-connect/token" \
  -H 'Content-Type: application/x-www-form-urlencoded' \
  --data-urlencode 'client_id=rag-bff' \
  --data-urlencode "client_secret=${RAG_BFF_CLIENT_SECRET:?missing}" \
  --data-urlencode 'grant_type=urn:ietf:params:oauth:grant-type:token-exchange' \
  --data-urlencode 'subject_token_type=urn:ietf:params:oauth:token-type:access_token' \
  --data-urlencode 'requested_token_type=urn:ietf:params:oauth:token-type:access_token' \
  --data-urlencode "subject_token=$web_token" \
  --data-urlencode 'audience=rag-file-service' \
  | python -c 'import sys,json; print(json.load(sys.stdin)["access_token"])')" \
  || fail "token exchange to rag-file-service failed"

python - "$exchanged" <<'PY' || exit 1
import base64, json, sys
token = sys.argv[1]
payload = token.split(".")[1]
payload += "=" * (-len(payload) % 4)
claims = json.loads(base64.urlsafe_b64decode(payload))
failures = []
aud = claims.get("aud")
aud = [aud] if isinstance(aud, str) else (aud or [])
if "rag-file-service" not in aud:
    # The requesting client's audience mappers may add its other exchange
    # audiences; the requested audience must be present.
    failures.append(f"exchanged token aud must contain rag-file-service (have {aud})")
if claims.get("azp") != "rag-bff":
    failures.append(f"exchanged token azp must be rag-bff (have {claims.get('azp')})")
if claims.get("tenant") != "acme":
    failures.append(f"exchanged token tenant missing (have {claims.get('tenant')})")
if "/acme/geneva" not in (claims.get("groups") or []):
    failures.append(f"exchanged token groups missing (have {claims.get('groups')})")
lifespan = claims.get("exp", 0) - claims.get("iat", 0)
if lifespan != 900:
    failures.append(f"exchanged token lifespan must be 900 s (have {lifespan})")
if failures:
    for f in failures:
        print("identity-check: FAIL:", f, file=sys.stderr)
    raise SystemExit(1)
print(f"identity-check: ok - exchanged token: aud={aud} azp={claims['azp']} tenant={claims['tenant']} groups={claims.get('groups')} lifespan={lifespan}s")
PY

obo_exchange() {
  local client_id="$1" client_secret="$2" subject="$3" audience="$4"
  curl -fsS -X POST "$base/realms/$realm/protocol/openid-connect/token" \
    -H 'Content-Type: application/x-www-form-urlencoded' \
    --data-urlencode "client_id=$client_id" \
    --data-urlencode "client_secret=$client_secret" \
    --data-urlencode 'grant_type=urn:ietf:params:oauth:grant-type:token-exchange' \
    --data-urlencode 'subject_token_type=urn:ietf:params:oauth:token-type:access_token' \
    --data-urlencode 'requested_token_type=urn:ietf:params:oauth:token-type:access_token' \
    --data-urlencode "subject_token=$subject" \
    --data-urlencode "audience=$audience" \
    | python -c 'import sys,json; print(json.load(sys.stdin)["access_token"])'
}

check_obo() {
  local token="$1" client_id="$2" audience="$3"
  python - "$token" "$client_id" "$audience" <<'PY' || exit 1
import base64, json, sys
token, client_id, audience = sys.argv[1:4]
payload = token.split(".")[1]
payload += "=" * (-len(payload) % 4)
claims = json.loads(base64.urlsafe_b64decode(payload))
failures = []
aud = claims.get("aud")
aud = [aud] if isinstance(aud, str) else (aud or [])
if audience not in aud:
    failures.append(f"aud must contain {audience} (have {aud})")
if claims.get("azp") != client_id:
    failures.append(f"azp must be {client_id} (have {claims.get('azp')})")
if claims.get("tenant") != "acme":
    failures.append(f"tenant must be acme (have {claims.get('tenant')})")
if not claims.get("sub"):
    failures.append("sub claim missing")
lifespan = claims.get("exp", 0) - claims.get("iat", 0)
if not 895 <= lifespan <= 905:
    failures.append(f"lifespan must be about 900 s (have {lifespan})")
if failures:
    for f in failures:
        print(f"identity-check: FAIL: {client_id} -> {audience}: {f}", file=sys.stderr)
    raise SystemExit(1)
print(f"identity-check: ok - exchange {client_id} -> {audience}: aud={aud} azp={claims['azp']} tenant={claims['tenant']} lifespan={lifespan}s")
PY
}

hydrated="$(obo_exchange rag-bff "${RAG_BFF_CLIENT_SECRET:?missing}" "$web_token" rag-pii-hydration)" \
  || fail "token exchange rag-bff -> rag-pii-hydration failed"
check_obo "$hydrated" rag-bff rag-pii-hydration

prepared="$(obo_exchange rag-pii-hydration "${RAG_PII_HYDRATION_CLIENT_SECRET:?missing}" "$hydrated" rag-query-prep)" \
  || fail "token exchange rag-pii-hydration -> rag-query-prep failed"
check_obo "$prepared" rag-pii-hydration rag-query-prep

retrieved="$(obo_exchange rag-query-prep "${RAG_QUERY_PREP_CLIENT_SECRET:?missing}" "$prepared" rag-retrieve)" \
  || fail "token exchange rag-query-prep -> rag-retrieve failed"
check_obo "$retrieved" rag-query-prep rag-retrieve

contexted="$(obo_exchange rag-retrieve "${RAG_RETRIEVE_CLIENT_SECRET:?missing}" "$retrieved" rag-context-builder)" \
  || fail "token exchange rag-retrieve -> rag-context-builder failed"
check_obo "$contexted" rag-retrieve rag-context-builder

answered="$(obo_exchange rag-context-builder "${RAG_CONTEXT_BUILDER_CLIENT_SECRET:?missing}" "$contexted" rag-answer)" \
  || fail "token exchange rag-context-builder -> rag-answer failed"
check_obo "$answered" rag-context-builder rag-answer

check_service_token() {
  local client_id="$1" client_secret="$2" want_aud="$3" want_role="$4" token
  token="$(curl -fsS -X POST "$base/realms/$realm/protocol/openid-connect/token" \
    -H 'Content-Type: application/x-www-form-urlencoded' \
    --data-urlencode "client_id=$client_id" \
    --data-urlencode "client_secret=$client_secret" \
    --data-urlencode 'grant_type=client_credentials' \
    | python -c 'import sys,json; print(json.load(sys.stdin)["access_token"])')" \
    || fail "client-credentials grant for $client_id failed"

  python - "$token" "$client_id" "$want_aud" "$want_role" <<'PY' || exit 1
import base64, json, sys
token, client_id, want_aud, want_role = sys.argv[1:5]
payload = token.split(".")[1]
payload += "=" * (-len(payload) % 4)
claims = json.loads(base64.urlsafe_b64decode(payload))
failures = []
aud = claims.get("aud")
aud = [aud] if isinstance(aud, str) else (aud or [])
if want_aud not in aud:
    failures.append(f"aud must contain {want_aud} (have {aud})")
if claims.get("azp") != client_id:
    failures.append(f"azp must be {client_id} (have {claims.get('azp')})")
if claims.get("tenant") != "acme":
    failures.append(f"tenant must be acme (have {claims.get('tenant')})")
lifespan = claims.get("exp", 0) - claims.get("iat", 0)
if lifespan != 900:
    failures.append(f"lifespan must be 900 s (have {lifespan})")
if want_role and want_role not in (claims.get("roles") or []):
    failures.append(f"roles must contain {want_role} (have {claims.get('roles')})")
if failures:
    for f in failures:
        print(f"identity-check: FAIL: {client_id}: {f}", file=sys.stderr)
    raise SystemExit(1)
print(f"identity-check: ok - {client_id} service token: aud={aud} tenant={claims['tenant']} roles={claims.get('roles')} lifespan={lifespan}s")
PY
}

check_service_token rag-eval "${RAG_EVAL_CLIENT_SECRET:?missing}" rag-eval ci-runner
check_service_token rag-ingest "${RAG_INGEST_CLIENT_SECRET:?missing}" rag-ingest ""
check_service_token rag-bff "${RAG_BFF_CLIENT_SECRET:?missing}" rag-file-service ""

echo "identity-check: PASS"
