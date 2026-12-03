# 0015. Streaming transport: SSE vs WebSocket

- **Status:** Accepted
- **Date:** 2026-11-29
- **Deciders:** Team Lead, Architect, Development Team
- **Contributor:** Daniel Kryska
- **Scope:** Cross-cutting
- **Related:** ADR-0001, ADR-0008, ADR-0012, NFR-01

> Revised 2026-12 (v1 plan, item A7): answer events use ElastiCache (Valkey) Streams instead of Amazon MSK — key `answer:{msgId}`, `XADD` per event, `MAXLEN ~ 2000`, TTL 1 h, SSE id = stream entry id so `Last-Event-ID` resumes with `XREAD`, and cancel is key `cancel:{msgId}`. This is a production decision change; MSK is the rejected option.

## Context

Answers stream token by token — a blocking dump of a full answer would break the latency requirement (NFR-01) and the user's trust in the system's responsiveness. The decision is **which transport carries the answer stream** from the edge streaming service to the browser, and what the edge checks before letting tokens flow.

It is decided now because the transport choice fixes the edge service's protocol, its authentication flow, and its timeout semantics — everything that renders the answer in the browser depends on it.

## Hard requirements

| ID | Requirement (as it constrains this decision) |
| --- | --- |
| HR-1 | NFR-01 — tokens arrive as they are generated; first token ≤ 3 s P95 |
| HR-2 | The stream goes directly from the edge streaming service to the browser — not through the gateway or BFF |
| HR-3 | The edge validates the JWT against the identity provider's public key before the first token |
| HR-4 | The edge checks quota itself before the stream starts (ADR-0012) |
| HR-5 | A 30 s idle timeout ends dead streams without user impact |

## Soft requirements

| ID | Requirement |
| --- | --- |
| SR-1 | The transport needs no server-side session state |
| SR-2 | Works over the private network path (ADR-0008) without extra ports |

## Options considered

&#9989; = satisfies, &#10060; = fails.

| Title | HR-1 streaming | HR-2 edge-direct | HR-3 JWT at edge | HR-4 quota at edge | HR-5 idle timeout | SR-1 stateless |
| --- | --- | --- | --- | --- | --- | --- |
| A — SSE over HTTP/2 | &#9989; one-way stream | &#9989; browser ↔ edge | &#9989; edge validates | &#9989; pre-stream check | &#9989; 30 s | &#9989; no session |
| B — WebSocket | &#9989; full duplex | &#9989; browser ↔ edge | &#9989; upgrade auth | &#9989; pre-stream check | &#9989; keepalive | &#10060; connection state |
| C — gateway-proxied streaming | &#9989; buffered chunks | &#10060; goes through gateway | &#9989; gateway validates | &#9989; gateway checks | &#9989; 30 s | &#9989; no session |

### Option A — SSE over HTTP/2, edge-direct

The edge streaming service holds an SSE connection to the browser; it validates the JWT against the IDP public key, checks the quota bucket, then relays tokens as the answer worker emits them; 30 s of idle ends the stream. Pros: exactly matches the drawn flow; one-way by nature; no session state; HTTP/2 multiplexes many streams per connection. Cons: reconnects on network drops restart the stream (acceptable for a one-shot answer). Failure mode: model stalls → idle timeout ends the stream and the UI offers a retry; the audit store keeps what was already delivered.

### Option B — WebSocket

Full duplex, upgrade-time auth. Pros: lowest per-token overhead, server push in both directions. Cons: the answer flow is strictly one-way — the duplex capability is unused surface; every connection is server state to babysit (SR-1 fails); proxies and the private network path (SR-2) need WebSocket-specific allowances.

### Option C — gateway-proxied streaming

The gateway buffers and relays. Pros: one public-ish entry point. Cons: the gateway becomes the streaming bottleneck and a single failure point for token delivery; it contradicts the drawn edge-direct path (HR-2 fails).

## Decision

We will adopt **Option A — SSE over HTTP/2, edge-direct**: the edge streaming service authenticates via the IDP public key, checks quota, streams tokens over SSE with a 30 s idle timeout, and never holds session state. Reversal: a future feature that needs full-duplex interaction would re-open this as a WebSocket upgrade for that feature alone — not for answer streaming. Cancellation of an open SSE stream is not such a feature: it is signalled by the `cancel:{msgId}` key.

### Answer event transport

Between the answer worker and the edge, answer events travel on **ElastiCache (Valkey) Streams**, one short-lived stream per message id:

- **Key:** `answer:{msgId}`; the answer worker `XADD`s each event, the edge `XREAD`s it.
- **Bounds:** `MAXLEN ~ 2000` and a 1-hour TTL clean the stream up without a cron job.
- **Resume:** the SSE `id` field is the stream entry id, so a reconnect with `Last-Event-ID` resumes from that entry.
- **Cancel:** a `cancel:{msgId}` key stops generation for that message.

**Rejected: Amazon MSK.** A Kafka cluster is heavyweight for one short-lived stream per question: it needs cluster capacity, topic management, and retention policy for traffic that is naturally bounded by message id. Valkey Streams give the same ordered append, resume, and cleanup at lower cost, and the cache sits inside the same private VPC and RBAC model as the other stores (ADR-0008, ADR-0011). The trade-off accepted: stream retention is memory-bounded, which is acceptable because an answer stream is only useful while the user is connected.

### Exemplar flow (synthetic data)

The answer worker emits tokens for a Geneva adviser's question. The edge service has already validated the JWT (IDP public key) and confirmed quota headroom. Tokens flow: answer worker → PII re-hydration → edge → browser over SSE, at ~40 tokens/s. The adviser watches citations appear inline. Mid-answer, the model pauses 30 s on a network blip — the stream ends with a "reconnect to continue" notice; the partial answer remains in the audit log.

## Diagram

The streaming segment of the step-3 answer path:

```mermaid
flowchart TD
    subgraph UI["Web app UI"]
        BROWSER["Browser<br/>token-by-token rendering"]
    end
    subgraph BE["Backend"]
        AW["Answer worker<br/>[worker]"]
        EDGE["Edge streaming service<br/>[service]<br/>JWT · quota · 30 s idle"]
    end
    subgraph REPOS["Stores"]
        STREAM["ElastiCache (Valkey) Streams<br/>answer:{msgId} · MAXLEN ~ 2000 · TTL 1 h"]
    end
    subgraph EXT["External systems"]
        IDP["Identity provider<br/>public key"]
    end
    EDGE -->|"[https] fetch public key"| IDP
    AW -->|"[stream] XADD answer event"| STREAM
    STREAM -->|"[stream] XREAD / Last-Event-ID resume"| EDGE
    EDGE -->|"[stream] cancel:{msgId}"| STREAM
    EDGE -.->|"[SSE] tokens, edge-direct"| BROWSER
```

## Well-architected assessment

| Pillar | Impact | Evidence and mitigation |
| --- | --- | --- |
| Operational excellence | positive | Stateless edge; timeouts runbooked; reconnect behavior defined in the UI |
| Security | positive | JWT validated at the edge with the IDP public key; quota checked before tokens flow; the answer stream store is ElastiCache (Valkey) in the private VPC, encrypted at rest and in transit (ADR-0007), reachable only from the answer-worker and edge security groups (ADR-0008), with keys scoped per message id |
| Reliability | positive | One-way stream with idle timeout; drops degrade to retry, never to corruption; stream retention is memory-bounded (`MAXLEN ~ 2000`, TTL 1 h), so a lost stream degrades to a retry rather than to stale replay. Managed failover is the production behaviour and is not proven locally (ADR-0023) |
| Performance efficiency | positive | HTTP/2 multiplexing; no proxy hop on the token path; the edge reads the stream with `XREAD` and resumes from the last entry id |
| Cost optimization | positive | One ElastiCache (Valkey) stream store replaces a managed Kafka cluster; a stream per message id expires on its own, so no cluster to size or patch for this traffic |
| Sustainability | neutral | No meaningful footprint |

## Simplification check

- Removed: WebSocket gateways, session stores, gateway buffering.
- Replaced: Amazon MSK with ElastiCache (Valkey) Streams — one short-lived stream per message id, no cluster to size, patch, or retain.
- Simplest viable option: Option A is the simplest transport that satisfies HR-1 to HR-5.

## Consequences

- **Positive:** first-token latency preserved; auth and quota enforced at the only exit; no server session state; a short-lived Valkey stream per message id replaces a Kafka cluster, at lower cost and with self-cleaning retention.
- **Negative:** reconnect semantics to polish in the UI; SSE over private-network proxies needs a standard allowance (SR-2); the token path now depends on ElastiCache, with memory-bounded retention and managed failover to verify.
- **Follow-ups:** reconnect UX (owner: product); stream-level metrics in step 4 (owner: observability ADR-0017); managed failover and in-transit encryption of the answer stream store (owner: infrastructure); confirm `MAXLEN` and TTL under load (owner: observability ADR-0017).

- **Local realisation:** see ADR-0023 (local prototype profile). This decision is unchanged.

## Neglected

- Bidirectional features (live follow-up steering during generation) — deferred; would revisit WebSocket for that feature only. Stop-generation is not one of them: it uses the cancel key.
- Binary streaming formats — token text over SSE is sufficient and debuggable.
