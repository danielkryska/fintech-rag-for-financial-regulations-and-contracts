# 0008. Network access to the web app: VPN / private-only ingress

- **Status:** Accepted
- **Date:** 2026-11-29
- **Deciders:** Team Lead, Architect, Development Team
- **Contributor:** Daniel Kryska
- **Scope:** Cross-cutting
- **Related:** ADR-0007, ADR-0011, NFR-06

## Context

Employees ask questions about client documents, and every answer carries regulated content. Whether the web app is reachable from the public internet is therefore a security decision before it is a convenience decision. The decision is **how the app is reached**: private-only via corporate VPN or private link, or publicly exposed behind single sign-on.

It is decided now because the ingress path is drawn into every platform's Level 3 topology and changing it later redraws the network boundary.

## Hard requirements

| ID | Requirement (as it constrains this decision) |
| --- | --- |
| HR-1 | NFR-06 — the app and its API are not reachable from the public internet |
| HR-2 | Access requires corporate identity (SSO, OIDC) with multi-factor authentication |
| HR-3 | The gateway keeps WAF and rate limiting even inside the private boundary (defense in depth) |
| HR-4 | The streaming path (ADR-0015) is equally private — no public SSE endpoint |
| HR-5 | Access from branch offices and home offices works through the corporate VPN |

## Soft requirements

| ID | Requirement |
| --- | --- |
| SR-1 | No split-brain: one ingress topology across the three deployment targets |
| SR-2 | The private path adds no perceptible latency to the P95 ≤ 3 s budget |

## Options considered

&#9989; = satisfies, &#10060; = fails.

| Title | HR-1 no public reach | HR-2 SSO + MFA | HR-3 WAF kept | HR-4 private stream | HR-5 remote access |
| --- | --- | --- | --- | --- | --- |
| A — private-only: VPN / private link ingress | &#9989; by construction | &#9989; corporate IDP | &#9989; inside the boundary | &#9989; same path | &#9989; corporate VPN |
| B — public with SSO + WAF | &#10060; internet-reachable | &#9989; corporate IDP | &#9989; at the edge | &#10060; public SSE | &#9989; anywhere |
| C — public with IP allow-lists | &#10060; reachable, filtered | &#10060; list, not identity | &#9989; at the edge | &#10060; filtered only | &#9989; office IPs only |

### Option A — private-only ingress via VPN or private link

The app lives behind the corporate VPN or a private network link; the gateway, the streaming edge, and every API are reachable only from inside. SSO (OIDC) with MFA sits on top; WAF and rate limiting stay enabled as defense in depth. Pros: the entire attack surface of the public internet disappears; HR-1 to HR-5 hold. Cons: remote work depends on the corporate VPN's quality. Failure mode: VPN outage → employees cannot reach the app, but no data is exposed — an availability trade, not a security trade.

### Option B — public with SSO and WAF

Publicly reachable, protected by SSO and WAF. Pros: access from anywhere without VPN. Cons: the app is a permanent target for credential attacks and zero-days; HR-1/HR-4 fail by definition.

### Option C — public with IP allow-lists

Public but filtered to office IP ranges. Pros: cheap. Cons: identity is replaced by IP address — weakest option, HR-1/HR-2/HR-4 fail.

## Decision

We will adopt **Option A — private-only ingress**: the web app is reachable exclusively through the corporate VPN or private network link, with IDP SSO (OIDC) and MFA, and WAF plus rate limiting retained inside the boundary. No public endpoints exist, including for answer streaming. Reversal: only a product requirement for public reach (e.g., a client-facing portal) would reopen this — as a separate tenant surface, not by exposing the employee app.

### Exemplar flow (synthetic data)

A Geneva adviser connects to the corporate VPN from home, opens the web app, and signs in with SSO + MFA (OIDC). The question travels over the VPN to the gateway — WAF inspects, rate limits apply — and the answer streams back over the same private path. A probe from the public internet reaches nothing: no DNS, no listener, no error page.

## Diagram

The access path into the system:

```mermaid
flowchart TD
    subgraph ACTORS["Users"]
        EMP["Employee<br/>office or VPN from home"]
    end
    subgraph BOUNDARY["Private network boundary"]
        VPN["Corporate VPN / private link"]
        GW["API gateway<br/>[api gateway]<br/>JWT · rate limit · WAF"]
        APP["Web app<br/>[web ui]"]
        EDGE["Edge streaming service<br/>[service]"]
    end
    subgraph EXT["External systems"]
        IDP["Corporate identity provider<br/>OIDC"]
    end
    EMP -->|"[vpn] connect"| VPN
    VPN -->|"[https] SSO + MFA"| IDP
    VPN -->|"[https] submit question"| GW
    GW -->|"[http] to app"| APP
    APP -->|"[https] stream"| EDGE
    EDGE -.->|"[SSE] answer stream"| VPN
    VPN -.->|"[SSE] to employee"| EMP
```

## Well-architected assessment

| Pillar | Impact | Evidence and mitigation |
| --- | --- | --- |
| Operational excellence | neutral | VPN dependency tracked in the runbook; WAF rules stay managed even without public exposure |
| Security | positive | No internet attack surface at all; identity + MFA; defense in depth kept inside |
| Reliability | negative | VPN becomes a single point of availability — mitigated by redundant VPN gateways recorded in Level 3 |
| Performance efficiency | neutral | Private-path latency is within the streaming budget (SR-2) |
| Cost optimization | neutral | No public CDN/WAF spend beyond the internal WAF |
| Sustainability | neutral | No meaningful footprint |

## Simplification check

- Removed: public DNS records, public certificates for the app, public WAF rulesets, IP allow-lists.
- Simplest viable option: Option C looks simple but weakens identity to IP addresses; Option A removes the entire public surface.

## Consequences

- **Positive:** the public attack surface is zero; identity-based access with MFA; one topology across targets (SR-1).
- **Negative:** availability couples to the corporate VPN; remote onboarding needs VPN accounts first.
- **Follow-ups:** VPN redundancy and private-link topology in each Level 3 drawing (owner: platform architects); MFA enforcement policy (owner: security review).
- **Local realisation:** see ADR-0023 (local prototype profile). This decision is unchanged.

## Neglected

- A public, read-only client portal — out of scope; a future tenant surface, not the employee app.
- Zero-trust per-request posture checks beyond VPN + MFA — deferred until the VPN layer is re-evaluated.
