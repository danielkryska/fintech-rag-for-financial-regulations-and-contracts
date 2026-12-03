# 0007. Encryption at rest and in transit

- **Status:** Accepted
- **Date:** 2026-11-29
- **Deciders:** Team Lead, Architect, Development Team
- **Contributor:** Daniel Kryska
- **Scope:** Cross-cutting
- **Related:** ADR-0006, ADR-0021, NFR-03, NFR-06

## Context

Every store — raw, temp, processed, vector, keyword, metadata, audit, and the PII token map — holds regulated content, and every hop between services carries it. The decision is **how data is encrypted while stored and while moving**, and who manages the keys.

It is decided now because encryption posture is invisible until it is missing, and retrofitting it means touching every store and every service-to-service path at once.

## Hard requirements

| ID | Requirement (as it constrains this decision) |
| --- | --- |
| HR-1 | NFR-06 — every store encrypts data at rest; no plaintext documents or PII tokens on disk |
| HR-2 | All traffic is encrypted in transit — client-to-service and service-to-service |
| HR-3 | Keys are managed centrally, rotated, and never stored next to the data they protect |
| HR-4 | The PII token map (ADR-0004) gets the strongest available key protection |
| HR-5 | Encryption never depends on application code remembering to do it — platform defaults, not discipline |

## Soft requirements

| ID | Requirement |
| --- | --- |
| SR-1 | Encryption overhead is invisible at the stated latency targets |
| SR-2 | Key access is auditable — every decrypt/encrypt key use is attributable |

## Options considered

&#9989; = satisfies, &#10060; = fails.

| Title | HR-1 at rest | HR-2 in transit | HR-3 central keys | HR-4 token map | HR-5 platform default |
| --- | --- | --- | --- | --- | --- |
| A — envelope encryption with platform-managed keys | &#9989; every store | &#9989; TLS 1.2+ | &#9989; KMS / Key Vault | &#9989; dedicated key | &#9989; service defaults on |
| B — customer-managed keys everywhere | &#9989; every store | &#9989; TLS 1.2+ | &#9989; KMS with import | &#9989; dedicated key | &#9989; but heavy ceremony |
| C — transport encryption only | &#10060; plaintext at rest | &#9989; TLS | &#10060; no KMS | &#10060; none | &#9989; minimal |

### Option A — envelope encryption with platform-managed keys

Each store gets server-side encryption with platform-managed keys (KMS on AWS, Key Vault on Azure, the K8s equivalent), plus TLS 1.2+ on every path. The token map gets its own dedicated key with strict access policy. Pros: HR-5 holds — encryption is a platform default, not application discipline; rotation is automated. Cons: keys are platform-managed, which some tenants may question — the customer-managed option remains available per tenant. Failure mode: key access outage → reads fail loudly, never fall back to plaintext.

### Option B — customer-managed keys everywhere

The institution imports and controls every key. Pros: strongest tenant control story. Cons: heavy operational ceremony — rotation, availability, and DR of keys become our problem; HR-5 is weakened because every new store must be onboarded correctly.

### Option C — transport-only encryption

TLS everywhere, nothing at rest. Pros: minimal. Cons: a single leaked disk or backup exposes everything; HR-1/HR-3/HR-4 fail.

## Decision

We will adopt **Option A — envelope encryption with platform-managed keys** for all stores, TLS 1.2+ for all traffic, and a dedicated, tightly-scoped key for the PII token map. Customer-managed keys remain an available tenant option, recorded per platform in the Level 3 drawings. Reversal: if a tenant contract demands customer-managed keys as a default, that tenant's platform realisations switch to Option B without changing the C4 model.

### Exemplar flow (synthetic data)

A chunk is written to the processed store: the store service fetches a data key from KMS, encrypts the object, and stores the ciphertext with the wrapped key reference. The indexing coordinator reads it back: TLS to the store, the store unwraps the data key via KMS (an audited key use), and the chunk is decrypted in memory only. No plaintext touches disk anywhere in the loop.

## Well-architected assessment

| Pillar | Impact | Evidence and mitigation |
| --- | --- | --- |
| Operational excellence | positive | Rotation and defaults are platform-owned; runbooks cover key outages |
| Security | positive | Defense at the platform level; the token map has its own key and access policy; key use is audited |
| Reliability | positive | Fail-loud behavior: key outages stop reads rather than falling back to plaintext |
| Performance efficiency | neutral | TLS and envelope overhead within the latency budgets (SR-1) |
| Cost optimization | neutral | Key operations are sub-cent per request |
| Sustainability | neutral | No meaningful footprint |

## Simplification check

- Removed: application-level crypto libraries, per-service key stores, custom TLS termination.
- Simplest viable option: Option C is simplest but leaves data plaintext at rest — rejected on HR-1.

## Consequences

- **Positive:** default-on protection across all stores; auditable key use; tenant-optional customer keys.
- **Negative:** dependency on the KMS availability for reads; key policies are per-platform to maintain.
- **Follow-ups:** KMS/Key Vault naming and policies in each Level 3 drawing (owner: platform architects); multi-region key replication for the passive backup region (owner: backup ADR-0021); token-map key rotation drill (owner: security review).
- **Local realisation:** see ADR-0023 (local prototype profile). This decision is unchanged.

## Neglected

- Field-level (column) encryption inside the metadata DB — envelope + RLS covers the threat model.
- Hardware security modules for tenant keys — customer-managed keys cover the stated requirement.
