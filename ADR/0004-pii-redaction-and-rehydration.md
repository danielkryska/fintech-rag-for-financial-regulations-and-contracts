# 0004. PII redaction and re-hydration model

- **Status:** Superseded by ADR-0025
- **Date:** 2026-11-29
- **Deciders:** Team Lead, Architect, Development Team
- **Contributor:** Daniel Kryska
- **Scope:** Cross-cutting
- **Related:** ADR-0003, FR-05, NFR-03

## Context

Documents and questions contain personal data: client names, phone numbers, personnel records. Regulation (NFR-03) demands that PII be detected and redacted before embedding and before any model call — and yet the final answer shown to an entitled employee should read naturally, with the real names back in place. The decision is **how redaction and re-hydration work together**: what gets replaced, how it is reversible, where the mapping lives, and who may ever see the re-hydrated answer.

It is decided now because the token format appears in every document, chunk, prompt, and answer downstream — changing it later means re-processing the corpus.

## Hard requirements

| ID | Requirement (as it constrains this decision) |
| --- | --- |
| HR-1 | NFR-03 — PII never reaches an embedding or a model call; redaction happens upstream, always |
| HR-2 | Redaction is deterministic: the same value always maps to the same token |
| HR-3 | The token map lives inside the tenant boundary, encrypted, and is never sent to a model |
| HR-4 | Re-hydration happens only at the final rendering step, only for entitled users |
| HR-5 | FR-05 — citations survive redaction: a cited passage maps back to the original document text |
| HR-6 | Every redaction and re-hydration event is auditable |

## Soft requirements

| ID | Requirement |
| --- | --- |
| SR-1 | Redacted text remains readable enough for retrieval and for the model to reason over |
| SR-2 | Redaction adds < 200 ms per document page |

## Options considered

&#9989; = satisfies, &#10060; = fails.

| Title | HR-1 no PII to models | HR-2 deterministic | HR-3 map in-boundary | HR-4 entitled-only re-hydration | HR-5 citations intact | HR-6 auditable |
| --- | --- | --- | --- | --- | --- | --- |
| A — deterministic pseudonymization + token map | &#9989; upstream stage | &#9989; hash-derived tokens | &#9989; encrypted map in tenant store | &#9989; viewer-layer only | &#9989; position-anchored | &#9989; both events |
| B — full redaction, no re-hydration | &#9989; upstream stage | &#9989; blanked | &#9989; no map at all | &#10060; answers stay redacted | &#10060; citations show blanks | &#9989; redaction only |
| C — model-side redaction | &#10060; PII already sent | &#10060; model-dependent | &#9989; no map | &#9989; model output | &#10060; unreliable | &#10060; model logs |

### Option A — deterministic pseudonymization with an in-boundary token map

Detection replaces each PII value with a deterministic token (`[PERSON-7f3a]`); the mapping lives in an encrypted store inside the tenant boundary. The browser-side rendering layer re-hydrates tokens for entitled users only. Pros: safe for retrieval and models, reversible, auditable, citations stay intact. Cons: the map is a high-value target — it needs the same encryption and access control as the corpus. Failure mode: map unavailable → answers render with tokens, never with wrong names.

### Option B — full redaction without re-hydration

PII is blanked permanently. Pros: no map to protect. Cons: answers read as "Dear [REDACTED]" — unusable for the adviser's daily work, and citations show blanks (HR-4/HR-5 fail).

### Option C — let the model redact

The model is instructed to redact input/output. Pros: no pipeline stage. Cons: PII has already left the boundary (HR-1 fails), and a model cannot be relied on for security guarantees (HR-2/HR-5/HR-6 fail).

## Decision

We will adopt **Option A — deterministic pseudonymization with an in-boundary token map** and viewer-layer re-hydration for entitled users only. Redaction is a mandatory pipeline stage in step 1 and a mandatory query-preparation stage in step 3; re-hydration happens once, at final rendering, and never in any store or model call. Reversal: if a regulator forbids even pseudonymous data in prompts, degrade to Option B for the affected document classes only.

### Exemplar flow (synthetic data)

A contract chunk contains "Client **Anna Meier** agreed to …". The redaction stage emits "Client `[PERSON-9c21]` agreed to …" and stores `[PERSON-9c21] → Anna Meier` in the encrypted token map. The chunk is embedded and later retrieved for a Geneva adviser's question. The answer arrives at the browser with the token; the rendering layer checks the adviser's entitlement, re-hydrates "Anna Meier", and logs the re-hydration event. A Zürich adviser without the entitlement sees the token — and could not have retrieved the chunk in the first place.

## Diagram

The redaction and re-hydration positions across the flow:

```mermaid
flowchart TD
    subgraph INGEST["Step 1 — ingestion"]
        RED1["PII redaction stage<br/>[service]"]
        MAP["Token map<br/>[encrypted store]"]
    end
    subgraph QUERY["Step 3 — question path"]
        RED2["Query preparation<br/>[service]<br/>redact question"]
        MODEL["Model call<br/>[external]"]
        VIEW["Rendering layer<br/>[web ui]<br/>re-hydrate for entitled users"]
    end
    RED1 -->|"[http] tokens + mapping"| MAP
    RED2 -->|"[http] lookup tokens"| MAP
    RED2 -.->|"[https] redacted prompt"| MODEL
    MODEL -.->|"[SSE] tokenized answer"| VIEW
    VIEW -->|"[http] re-hydrate (entitlement check)"| MAP
```

## Well-architected assessment

| Pillar | Impact | Evidence and mitigation |
| --- | --- | --- |
| Operational excellence | neutral | One detection model to maintain and version; re-processing runbook for detection updates |
| Security | positive | No PII to models or embeddings; the map is encrypted, in-boundary, least-privilege; re-hydration is entitlement-gated and audited |
| Reliability | positive | Degrades to token display when the map is unavailable — never wrong data |
| Performance efficiency | positive | Deterministic tokens are cheap; detection is the dominant cost (SR-2 budget) |
| Cost optimization | neutral | Detection cost per page; no per-call cost at query time |
| Sustainability | neutral | No additional always-on services |

## Simplification check

- Removed: model-side redaction, per-format redaction variants, separate re-hydration services.
- Simplest viable option: Option B is simpler but makes answers unusable (HR-4/HR-5).

## Consequences

- **Positive:** compliant by construction; reversible for entitled users; citations map back to original text; auditable.
- **Negative:** the token map is a new high-value store with its own encryption, backup, and access control; detection quality must be measured (NER recall is tracked in step 4).
- **Follow-ups:** detection model selection and NER recall target (owner: online evaluation ADR-0019); map rotation procedure (owner: encryption ADR-0007).

## Neglected

- Format-preserving encryption instead of tokens — tokens are simpler and sufficient for retrieval.
- Per-user pseudonyms — one map per tenant boundary, not per user.
