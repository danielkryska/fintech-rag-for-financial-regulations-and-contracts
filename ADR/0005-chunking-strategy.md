# 0005. Chunking strategy

- **Status:** Accepted
- **Date:** 2026-11-29
- **Deciders:** Team Lead, Architect, Development Team
- **Contributor:** Daniel Kryska
- **Scope:** Cross-cutting
- **Related:** ADR-0003, ADR-0009, FR-02, FR-05, NFR-08

> Revised 2026-12 (v1 plan, item A11): the pipeline order follows the Level 2 and Level 3 drawings — the extractor chunks the document, and PII redaction runs on the chunks before the processed store.

## Context

Retrieved passages must be coherent enough to cite, small enough to fit context budgets, and complete enough that the model never guesses across a missing boundary. Documents have structure — titles, sections, chapters, clauses — and that structure should drive where chunks begin and end. The decision is **how documents are split into chunks**: hierarchical splitting that respects structure, and what happens when a structural unit is still too large.

It is decided now because every chunk boundary is frozen into the index: changing the strategy later means re-chunking and re-embedding the whole corpus.

## Hard requirements

| ID | Requirement (as it constrains this decision) |
| --- | --- |
| HR-1 | FR-02 — chunking respects section hierarchy; a chunk never starts mid-clause |
| HR-2 | FR-05 — every chunk maps to a precise, citable location in the source document |
| HR-3 | NFR-08 — chunks fit the context budget end to end |
| HR-4 | A chapter that is still too large is split further by a fixed token count |
| HR-5 | 10% overlap between adjacent chunks so no boundary information is lost |
| HR-6 | Chunk metadata carries the document ID, ACL, and position for query-time filtering |

## Soft requirements

| ID | Requirement |
| --- | --- |
| SR-1 | Median chunk size stays inside the embedding model's input limit |
| SR-2 | Re-chunking a single document does not invalidate the rest of the corpus |

## Options considered

&#9989; = satisfies, &#10060; = fails.

| Title | HR-1 hierarchy | HR-2 citable | HR-3 budget fit | HR-4 fixed split | HR-5 10% overlap | HR-6 metadata |
| --- | --- | --- | --- | --- | --- | --- |
| A — hierarchical, fixed-token fallback split | &#9989; sections first | &#9989; position-anchored | &#9989; capped by split | &#9989; when too large | &#9989; on fixed splits | &#9989; carried on every chunk |
| B — fixed-size chunks only | &#10060; ignores structure | &#9989; position-anchored | &#9989; uniform | &#9989; always | &#9989; always | &#9989; carried |
| C — semantic (model-cut) chunks only | &#9989; reads structure | &#10060; boundaries drift per run | &#9989; model-aware | &#10060; model decides | &#10060; irregular | &#9989; carried |

### Option A — hierarchical chunking with a fixed-token fallback split

Split by document structure first (title → chapter → section → clause). A unit that is still too large after structural splitting is cut by a fixed token count, with 10% overlap between the fixed splits. Pros: structure-aware, deterministic, citable, budget-capped (HR-3/HR-4/HR-5 all hold). Cons: needs a lightweight structure parser per format. Failure mode: a document with no detectable structure degrades gracefully to fixed splits — which is the documented behavior, not an error.

### Option B — fixed-size chunks only

Every chunk is N tokens regardless of structure. Pros: trivial to implement. Cons: clauses split mid-sentence; citations become fuzzy; retrieval loses the section context (HR-1 fails).

### Option C — semantic chunking by a model

A model decides the boundaries. Pros: reads meaning. Cons: boundaries differ between runs, so citations and cache keys drift; per-document model cost; nondeterminism breaks re-chunking (HR-2/HR-4 fail).

## Decision

We will adopt **Option A — hierarchical chunking**: structural splitting first; when a chapter is still too large, split it by a fixed token count with 10% overlap. Parent-child links connect a chapter chunk to its sub-chunks, and every chunk carries document ID, ACL, and position metadata. Reversal: if a document class shows retrieval gains from semantic boundaries in the evaluation set, that class alone may adopt Option C — never the whole corpus.

### Exemplar flow (synthetic data)

Chapter 12 of a 60-page policy PDF ("Discretionary mandates", 9,400 tokens) is too large for the budget. The structural split yields three clauses; the first clause (5,100 tokens) is still too large and is cut at the fixed 1,024-token boundary into five chunks with 10% overlap. Result: `doc-77 / ch-12 / cl-1 / part-3-of-5`, each chunk citable to a page range, all carrying the Geneva private-banking ACL.

## Diagram

The chunking decision point in the step-1 flow:

```mermaid
flowchart TD
    subgraph BE["Step 1 — ingestion"]
        CHUNK["Extractor + chunker<br/>[worker]"]
        RED["PII redaction stage<br/>[service]"]
    end
    subgraph REPOS["Repositories"]
        PROC["Processed store"]
        META["Chunk store (DynamoDB)"]
    end
    CHUNK -->|"[in-process] structure split"| Q{"unit ≤ budget?"}
    Q -->|"[in-process] yes"| OK["chunk ready"]
    Q -->|"[in-process] no: chapter too large"| FIX["fixed-token split<br/>+10% overlap"]
    FIX -->|"[in-process] overlap the splits"| OK
    OK -->|"[http] chunks + parent links"| RED
    OK -->|"[http] chunk id · ACL · position"| META
    RED -->|"[http] redacted chunks"| PROC
```

## Well-architected assessment

| Pillar | Impact | Evidence and mitigation |
| --- | --- | --- |
| Operational excellence | positive | Deterministic, versionable chunking; re-chunking is a documented, per-document operation |
| Security | neutral | ACL metadata rides on every chunk — enforced at query time (ADR-0011) |
| Reliability | positive | Deterministic boundaries mean cache keys and citations stay stable |
| Performance efficiency | positive | Budget-capped chunks keep retrieval and prompt assembly predictable (HR-3) |
| Cost optimization | positive | No model cost for boundaries; fewer oversized chunks waste fewer tokens |
| Sustainability | neutral | Chunking is CPU-only, negligible footprint |

## Simplification check

- Removed: semantic chunker, adaptive per-type strategies — one strategy with a fallback covers all formats.
- Simplest viable option: Option B is simpler but breaks citations (HR-1/HR-2).

## Consequences

- **Positive:** coherent, citable, budget-fitting chunks; deterministic re-processing; overlap preserves boundary context.
- **Negative:** a structure parser per format to maintain; fixed splits can still cut a long paragraph (mitigated by overlap).
- **Follow-ups:** tune the fixed token count and overlap on the evaluation set (owner: offline evaluation ADR-0018).

## Neglected

- Semantic (model-cut) boundaries for the whole corpus — deferred per document class.
- Per-format chunk sizes — one budget keeps the retrieval math simple.
