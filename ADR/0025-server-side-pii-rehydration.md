# 0025. Server-side, entitlement-gated PII re-hydration

- **Status:** Accepted
- **Date:** 2026-12-09
- **Deciders:** Team Lead, Architect, Development Team
- **Contributor:** Daniel Kryska
- **Scope:** Cross-cutting
- **Related:** Supersedes ADR-0004 on acceptance; ADR-0007, ADR-0011, ADR-0015, ADR-0016; REQUIREMENTS.md FR-05, FR-07, NFR-03, NFR-06; C5 contracts `context-requested`, `answer-requested`, `stream-event`

## Context

ADR-0004 decided deterministic pseudonymization with an encrypted in-boundary token map, and placed
re-hydration at the viewer/browser rendering layer. That decision's core — deterministic tokens,
an encrypted map inside the tenant boundary, no PII in embeddings or model prompts — stands
unchanged and is not revisited here.

Since ADR-0004 was accepted, the current Level 2 drawing
`step3_lvl2_v10_retrieve-generate-stream.drawio` and the C5 contracts place resolution inside the
answer pipeline instead: `ContextRequested.piiBlock` is an opaque encrypted string, while
`AnswerRequested.piiBlock` is the resolved placeholder → value map, and the answer worker
substitutes placeholders in the streamed output. The drawing itself records the conflict —
"ADR-0004 puts re-hydration in the browser … revise ADR-0004".

Browser-side re-hydration now conflicts with two recorded constraints. First, it would require
shipping the token map, or a decryption endpoint keyed to the browser session, out of the service
boundary to a client the system does not control. Second, the UI rule keeps client state in memory
only and forbids caches and stored credentials, so the browser cannot hold a map between events
without weakening the front-end security posture. The decision is therefore **where** the entitled
substitution happens; the redaction model itself is unchanged.

The concrete v1 placeholder spelling is `<Type_n>` (for example `<Person_17>`), as recorded in
`docs/v1-scope.md` and used by the C5 contracts and drawings. That spelling realises ADR-0004's
deterministic-token model; it is not a change to the model.

## Hard requirements

| ID | Requirement (as it constrains this decision) |
| --- | --- |
| HR-1 | NFR-03 — PII never reaches an embedding or a model call; redaction happens upstream, always |
| HR-2 | Redaction is deterministic: the same value always maps to the same token |
| HR-3 | The token map lives inside the tenant boundary, encrypted, and is never sent to a model |
| HR-4 | Re-hydration happens only server-side: after the entitlement check when the context builder resolves the map for the asking caller, and with the edge verifying the caller owns the message before delivery. The model sees placeholders only |
| HR-5 | FR-05 — citations survive redaction: a cited passage maps back to the original document text |
| HR-6 | Every redaction and re-hydration event is auditable |

## Soft requirements

| ID | Requirement |
| --- | --- |
| SR-1 | Redacted text remains readable enough for retrieval and for the model to reason over |
| SR-2 | Redaction adds < 200 ms per document page |
| SR-3 | Re-hydration adds no visible latency to the first streamed token |

## Options considered

&#9989; = satisfies, &#10060; = fails.

| Title | HR-1 no PII to models | HR-2 deterministic | HR-3 map in-boundary | HR-4 entitled-only, server-side | HR-5 citations intact | HR-6 auditable |
| --- | --- | --- | --- | --- | --- | --- |
| A — answer worker substitutes | &#9989; upstream stage | &#9989; deterministic tokens | &#9989; map resolved in-message | &#9989; after entitlement/ownership | &#9989; position-anchored | &#9989; both events |
| B — browser re-hydration (ADR-0004) | &#9989; upstream stage | &#9989; deterministic tokens | &#10060; map or key exposed to the client | &#9989; entitled only | &#9989; position-anchored | &#9989; both events |
| C — edge service substitutes | &#9989; upstream stage | &#9989; deterministic tokens | &#9989; map stays internal | &#9989; but the key sits at the most user-facing service | &#9989; position-anchored | &#9989; both events |

### Option A — the answer worker substitutes from a resolved map

The context builder resolves the encrypted block into a placeholder → value map for the entitled
message (the model still receives placeholders only); the answer worker substitutes placeholders in
the generated answer before the tokens enter the stream. The browser never holds the map or a key.
Pros: PII stays inside the service boundary; one audited re-hydration event per answer; no new
client-side service; reuses the existing streaming path. Cons: resolved values transit the internal
answer queue and are briefly in the answer worker's memory — both encrypted in transit and at rest,
both in-boundary. Failure mode: if decryption or the entitlement check fails, the answer streams
with placeholders, never with wrong names.

### Option B — browser-side re-hydration

The browser or a rendering layer fetches the map, or decrypts tokens, for the signed-in user.
Pros: no resolved values in internal queues. Cons: the map or a decryption capability leaves the
service boundary; the browser must hold state across stream events, which conflicts with the
in-memory-only UI rule; a new entitlement-gated client lookup path is required. This is the model
ADR-0004 recorded and the one the current Level 2 drawing already flagged for revision.

### Option C — edge-service substitution

The edge service that terminates SSE decrypts and substitutes after the JWT and ownership checks.
Pros: substitution happens as close as possible to the user on a controlled service. Cons: the
dedicated PII key would sit at the private network edge — the most user-facing service behind the
private ingress — enlarging the blast radius; the edge already owns transport, quota, and ownership
checks, and adding decryption concentrates sensitive operations in one service. It splits
re-hydration away from the answer worker that owns the output validator.

## Decision

We will adopt **Option A — the answer worker substitutes from a resolved map, server-side and
entitlement-gated**. The context builder resolves the encrypted `piiBlock` for the entitled message
and passes the placeholder → value map in `AnswerRequested`; the answer worker substitutes
placeholders in the streamed answer and streams counts-only re-hydration audit events. The model
sees placeholders only, and the browser never receives the map.

Only the **PII redaction, PII hydration and context-builder roles** may decrypt the dedicated PII
map key (named `alias/rag-pii-map-<env>` in the AWS realisation). The answer worker receives the
resolved map in the message and does not hold the key. Every re-hydration writes one audit event
per answer — message id, tenant, counts by PII type, and outcome, never the values — joining the
final answer audit. That counts-only per-answer event is what satisfies HR-6; per-placeholder
events are deliberately not recorded.

ADR-0004's deterministic pseudonymization, encrypted in-boundary token map, position-anchored
citations, and audited redaction stand. Only the re-hydration location and the key-role list
change; the concrete v1 placeholder spelling `<Type_n>` follows the existing realisation.

ADR-0004's "never in any store or model call" is read as: the resolved values never enter a
persistent store and never reach a model. The resolved map travels in one transient, encrypted
queue message between the context builder and the answer worker; it is not written to a persistent
data store, and the SQS message is encrypted at rest and removed after consumption.

ADR-0015's SSE exemplar shows an "answer worker → PII re-hydration → edge" hop. It is realised as
substitution inside the answer worker before the stream is published; there is no separate
re-hydration service on the SSE path. The edge relays the already-substituted stream after its
ownership check.

**What would reverse this.** If a tenant contract forbids resolved values entering an internal
queue, that tenant's deployment uses the browser-side Option B variant, recorded as an explicit
per-tenant C4 and UI exception; the default model is unchanged. If a regulator forbids even
pseudonymous data in prompts, the affected document classes degrade to ADR-0004's Option B
(blanked). On any decryption or entitlement failure, answers render with placeholders — never with
wrong names.

### Exemplar flow (synthetic data)

A contract chunk contains "Client **Anna Meier** agreed to …". The redaction stage emits
"Client `<Person_17>` agreed to …" and stores `<Person_17> → Anna Meier` in the encrypted token
map. A Geneva adviser asks a question; retrieval returns the chunk; the context builder resolves
the message's encrypted block into a map for that entitled message. The model sees `<Person_17>`
only and generates the answer with the placeholder. The answer worker substitutes `Anna Meier`
before the final stream events, writes the counts-only re-hydration audit event, and the edge
relays the answer to the adviser after verifying the adviser owns the message. A Zürich adviser
without the entitlement could not have retrieved the chunk in the first place.

## Diagram

The current Level 2 drawing is
[step3_lvl2_v10_retrieve-generate-stream.drawio](../architecture/c4/step3_lvl2_v10_retrieve-generate-stream.drawio).
The server-side positions in the question path:

```mermaid
flowchart TD
    subgraph INGEST["Step 1 — ingestion"]
        RED1["PII redaction stage<br/>[service]"]
        MAP["Token map<br/>[encrypted store]"]
    end
    subgraph QUERY["Step 3 — question path"]
        RED2["PII hydration<br/>[service]<br/>redact question"]
        QP["Query preparation<br/>[service]"]
        RET["Retrieval<br/>[service]"]
        CTX["Context builder<br/>[service]<br/>resolve map for the entitled message"]
        ANS["Answer worker<br/>[service]<br/>substitute before streaming"]
        MODEL["Model call<br/>[external]<br/>placeholders only"]
        EDGE["Edge stream<br/>[service]<br/>ownership check"]
        BROWSER["Browser<br/>[web ui]"]
    end
    RED1 -->|"[http] tokens + mapping"| MAP
    RED2 -->|"[http] lookup tokens"| MAP
    CTX -->|"[http] resolve map"| MAP
    RED2 -.->|"[message] redacted QueryMessage"| QP
    QP -.->|"[message] PreparedQueryMessage"| RET
    RET -.->|"[message] ContextRequested"| CTX
    CTX -.->|"[message] AnswerRequested with resolved map"| ANS
    ANS -->|"[https] placeholders only"| MODEL
    MODEL -.->|"[tokens] generated answer"| ANS
    ANS -.->|"[stream] substituted stream"| EDGE
    EDGE -.->|"[SSE] answer"| BROWSER
```

## Well-architected assessment

| Pillar | Impact | Evidence and mitigation |
| --- | --- | --- |
| Operational excellence | neutral | One detection model to version; the substitution path rides the existing OpenTelemetry spans; the only new runbook is the key-outage path already owned by ADR-0007 |
| Security | positive | No PII to models or embeddings; the map is encrypted, in-boundary, and accessible to three roles only; entitlement is checked when the map is resolved and ownership at the edge; re-hydration is audited; the browser never holds the map. Network, secrets, and supply-chain controls are inherited from ADR-0008 and the platform baselines |
| Reliability | positive | Degrades to token display when decryption or entitlement fails — never wrong data; quotas and backup/RTO/RPO are inherited from ADR-0012 and ADR-0021 |
| Performance efficiency | positive | Deterministic tokens are cheap; substitution is linear in answer length (SR-3); no extra network hop and no change to throughput against ADR-0004; the throughput target is inherited from ADR-0012 and substitution is not a bottleneck |
| Cost optimization | neutral | Detection cost per page; no per-call cost at query time; substitution CPU is negligible. Unit economics are unchanged from ADR-0004 |
| Sustainability | neutral | No additional always-on services |

## Simplification check

- Components removed, merged, or deferred: the browser-side rendering/re-hydration path and its entitlement-gated lookup endpoint are removed from the default model; one map store and one dedicated key remain.
- Simplest viable option considered: Option B needs no server-side code but exposes the map or a decryption capability to the browser and requires client state the UI rule forbids.
- Why the chosen option is no more complex than necessary: the context builder already receives the encrypted block and already assembles the answer request; substitution is one linear pass in the answer worker that already owns the output validator.

## Consequences

- **Positive:** PII stays inside the service boundary end to end; the browser never holds the map or a key; one audited re-hydration event per answer; the model contract remains placeholder-only.
- **Negative:** resolved values transit the internal answer queue and are briefly held in answer-worker memory; both paths are encrypted in transit and at rest and stay in-boundary. The context-builder role gains KMS use and must be added to the key policy.
- **Follow-ups:**
  - Update the dedicated key's role list in SECURITY.md to the PII redaction, PII hydration and context-builder roles, and remove the answer role (Major; owner: security review, at acceptance).
  - Update the role panels and ADR citations in `step3_lvl3_v2_context-builder.drawio`, `step3_lvl3_v2_pii-hydration-worker.drawio`, and the step-3 Level 3 drawings, and annotate the current Level 2 v10 drawing to cite this ADR (Major; owner: `/create-c4`).
  - Reword `context-requested.schema.json` so the PII block is "not read by retrieval; never logged; the context builder decrypts it to build the answer map" (Minor; owner: backend-dev).
  - Reconcile the ADR-0015 SSE exemplar wording through `/update-docs` (Minor; owner: `/update-docs`).
  - Record the re-hydration audit event fields in ADR-0016 (Minor; owner: audit design).
  - Map rotation and key-access audit remain with ADR-0007 (inherited).

## Neglected

- Per-placeholder re-hydration audit events — counts per answer meet the compliance trace without the volume.
- Browser-side encryption with a tenant key — still ships a decryption capability to the client.
