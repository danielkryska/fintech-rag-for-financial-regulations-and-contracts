# Local Keycloak realm

`realm-rag.json` is the committed realm template. The `keycloak` service in
`local/docker-compose.yml` runs `render-realm.sh`, which replaces the `${env.*}`
placeholders with the gitignored `local/.env.local` values and writes the rendered realm
into the container's import directory before `kc.sh start-dev --import-realm`. The rendered
file never touches the repository.

Keycloak imports a realm only when the realm does not already exist. The local container has
no persistent data volume, so `make up` recreates it and re-imports the realm; a running
container keeps its realm until it is recreated.

## What the realm provides

- Realm `rag`; issuer `http://localhost:8080/realms/rag` (`KC_HOSTNAME`).
- Roles `user`, `records-admin`, `engineer`, `ci-runner`.
- Groups `/acme/geneva`, `/acme/zurich`.
- Users: `alice` (geneva, `user`), `bob` (zurich, `user`), `rita` (geneva, `user` +
  `records-admin`), `eval-bot` (`ci-runner`, no group; entitlements fail closed).
- Clients: `rag-web` (public, authorization code + PKCE S256), `rag-bff`, `rag-file-service`,
  `rag-ingest`, `rag-eval` (confidential), `rag-eval-user` (local-only password grant for
  `eval-bot`, see `DECISIONS.md`), the five query-hop clients (`rag-pii-hydration`,
  `rag-query-prep`, `rag-retrieve`, `rag-context-builder`, `rag-answer`), and `rag-edge` (public
  audience for the browser stream token).
- Web access tokens live 5 minutes (realm `accessTokenLifespan`); exchanged and service tokens
  live 15 minutes (`access.token.lifespan = 900`, and the BFF allows the exchanged token to
  outlive the subject token so the 15-minute value is reachable).
- Audience mappers: `rag-web` and `rag-eval-user` emit `aud = rag-bff` and `aud = rag-edge`;
  `rag-bff` may request the `rag-file-service` and `rag-pii-hydration` audiences for token
  exchange; the other query-hop clients map the next hop's audience. Keycloak rejects a token
  exchange whose requested audience is not mapped on the requesting client.
- Token exchange chain: `rag-bff` → `rag-pii-hydration` → `rag-query-prep` → `rag-retrieve` →
  `rag-context-builder` → `rag-answer`. Each hop is a confidential client and carries the
  `rag-claims` scope, so the exchanged token keeps `sub` and `tenant`.
- The `rag-claims` client scope adds top-level `groups`, `roles` and `tenant` claims. Tenant is
  the fixed v1 tenant `acme` (single-tenant scope cut in `DECISIONS.md`) and `nbf` is a
  hardcoded `0`.

## Why `nbf` is hardcoded

The backend `AuthService.verify` requires an `nbf` claim. Keycloak 26 does not emit `nbf` on
access tokens and offers no dynamic `nbf` protocol mapper, so the local realm adds a hardcoded
`nbf = 0` claim. Expiry is still enforced by `exp`; a real corporate IdP supplies its own
`nbf`. This is a local emulator concession, not a production setting.

The realm also sets `sslRequired = none` because the local stack is plain HTTP inside the
Docker network and on localhost (the local-only exception recorded in `DECISIONS.md`, A16).
Production uses TLS everywhere.

## Passwords and secrets

`make bootstrap` fills the `${env.*}` placeholders in this file from the gitignored
`local/.env.local`. The placeholders are passed to the Keycloak container by
`local/docker-compose.yml`. No secret is committed.

## Internal JWKS URL

Services inside the compose network can fetch keys from
`http://keycloak:8080/realms/rag/protocol/openid-connect/certs`
(`KEYCLOAK_INTERNAL_URL`) while still validating the public issuer
`http://localhost:8080/realms/rag` (`OIDC_ISSUER`). `KC_HOSTNAME_BACKCHANNEL_DYNAMIC=true`
keeps backchannel URLs usable from both sides.

The hostname `keycloak` is the compose service alias. A container recreated outside
compose (for example with `podman run`) must keep the same network alias, or the
authorizer and workers fail closed with `INVALID_TOKEN` because the JWKS fetch fails.

## Verify

```bash
make bootstrap && make up
make identity-check
```

`make identity-check` calls the Keycloak Admin REST API and the token endpoint using the
generated local credentials and prints the realm, roles, groups, users, client types, token
lifetimes, audience and claims.
