# 0003. Transformation worker model

- **Status:** Accepted
- **Date:** 2026-11-29
- **Deciders:** Team Lead, Architect, Development Team
- **Contributor:** Daniel Kryska
- **Scope:** Cross-cutting
- **Related:** ADR-0002, ADR-0004, FR-01, NFR-03

> Revised 2026-12 (v1 plan, item A11): the pipeline order follows the Level 2 and Level 3 drawings — the extractor extracts and chunks, PII redaction runs on the chunks, and the redacted chunks go to the processed store.

## Context

Uploaded documents come in several formats — PDF, DOCX, HTML, plain text, and scans without a text layer. Each format needs different extraction logic, scans need OCR, and everything must pass through PII redaction before embedding. The decision is **how the transformation stage is shaped**: one worker per format on a shared queue, versus one universal parser, versus outsourced SaaS parsing.

It is decided now because the worker shape determines how the pipeline scales, how new formats are added later, and where redaction and quarantine live — all of which the downstream steps depend on.

## Hard requirements

| ID | Requirement (as it constrains this decision) |
| --- | --- |
| HR-1 | FR-01 — PDF, DOCX, HTML, and text documents are extracted reliably |
| HR-2 | Scanned documents without a text layer are OCR-processed as a fallback |
| HR-3 | NFR-03 — PII detection and redaction happen inside the pipeline, before any embedding or model call |
| HR-4 | Malformed or poisoned documents never reach the processed store; they land in quarantine |
| HR-5 | NFR-02 — workers scale independently per format and degrade gracefully under load |
| HR-6 | New formats are added without touching existing workers |

## Soft requirements

| ID | Requirement |
| --- | --- |
| SR-1 | Workers are stateless containers — no local state to lose or back up |
| SR-2 | NFR-07 — per-document processing cost is measurable and attributed |

## Options considered

&#9989; = satisfies, &#10060; = fails.

| Title | HR-1 formats | HR-2 OCR fallback | HR-3 redaction inside | HR-4 quarantine | HR-5 scale | HR-6 extensible |
| --- | --- | --- | --- | --- | --- | --- |
| A — worker per format on a shared queue | &#9989; one per format | &#9989; ocr worker | &#9989; redaction stage | &#9989; quarantine store | &#9989; per-queue scaling | &#9989; new worker per format |
| B — one universal parser | &#9989; all in one | &#9989; embedded | &#9989; embedded | &#10060; one code path, all-or-nothing | &#10060; scales as one | &#9989; one codebase |
| C — outsourced SaaS parsing | &#10060; residency risk | &#9989; vendor OCR | &#10060; data leaves boundary | &#10060; vendor policy | &#9989; vendor scales | &#9989; vendor updates |

### Option A — worker per format on a shared queue

One stateless container per format (pdf, docx, html, text, ocr), all consuming the same queue with a DLQ; each extractor extracts and chunks, and a dedicated redaction stage runs on the chunks before the processed store; malformed documents go to a quarantine store with an audit event. Pros: per-format scaling, isolated blast radius, redaction and quarantine are pipeline stages with their own SLAs. Cons: more deployables to operate. Failure mode: one worker misbehaves — its queue backs up while the others keep processing.

### Option B — one universal parser

A single service handles all formats. Pros: one deployable, one codebase. Cons: the blast radius of a parsing bug is the whole pipeline; per-format scaling is impossible; quarantine logic is an afterthought in one code path (HR-4 fails).

### Option C — outsourced SaaS parsing

A vendor parses the documents. Pros: no parsing code to maintain. Cons: documents leave the data boundary (HR-3 and residency fail by default); vendor policy, not ours, decides quarantine.

## Decision

We will adopt **Option A — worker per format on a shared queue** with a dedicated PII redaction stage and a quarantine store. Malformed or poisoned documents raise an audit event and stop there; nothing unparsed reaches the processed store. Reversal: if a format proves to be a commodity with a residency-safe vendor, that single format may be outsourced without changing the worker shape.

### Exemplar flow (synthetic data)

`policy-2026-11.pdf` (ID `f-8841`) is picked up by the pdf worker. The text layer exists — no OCR. The extractor yields 41 pages of text and chunks it by document structure into 63 chunks; the chunks pass to the redaction stage, where two client names and one phone number are replaced with tokens. The redacted chunks proceed to the processed store. A second file, `scan-0033.pdf`, has no text layer: the ocr worker processes it at 260 DPI and chunks the result. A third file, `malformed-001.docx`, fails validation and lands in the quarantine store with the audit event `document.quarantined{reason: malformed}`.

## Diagram

The transformation segment of the step-1 flow:

```mermaid
flowchart TD
    subgraph BE["Backend"]
        WF["Workflow engine<br/>[orchestrator]"]
        PDF["pdf extractor + chunker<br/>[worker]"]
        DOCX["docx extractor + chunker<br/>[worker]"]
        OCR["ocr extractor + chunker<br/>[worker]<br/>fallback only"]
        RED["PII redaction stage<br/>[service]"]
    end
    subgraph REPOS["Repositories"]
        RAW["Raw store"]
        QUAR["Quarantine store"]
        PROC["Processed store"]
        AUDIT["Audit store"]
    end
    WF -->|"[queue message] job{id}"| PDF
    WF -->|"[queue message] job{id}"| DOCX
    WF -->|"[queue message] job{id}"| OCR
    PDF -->|"[http] fetch by id"| RAW
    DOCX -->|"[http] fetch by id"| RAW
    OCR -->|"[http] fetch by id"| RAW
    PDF -->|"[http] chunks[]"| RED
    DOCX -->|"[http] chunks[]"| RED
    OCR -->|"[http] chunks[]"| RED
    RED -->|"[http] redacted chunks[]"| PROC
    PDF -.->|"[event] document.quarantined{reason}"| QUAR
    QUAR -.->|"[event] audit event"| AUDIT
```

## Well-architected assessment

| Pillar | Impact | Evidence and mitigation |
| --- | --- | --- |
| Operational excellence | positive | One deployable per format; a bad worker is rolled back without touching others |
| Security | positive | Redaction is a mandatory stage with its own audit events; quarantine keeps poisoned documents out of the corpus |
| Reliability | positive | DLQ per queue; OCR fallback only when the text layer is missing (HR-2) |
| Performance efficiency | positive | Per-format scaling; OCR (the expensive path) scales independently |
| Cost optimization | neutral | Pay-per-execution workers; OCR cost attributed per document (SR-2) |
| Sustainability | neutral | Stateless containers; no always-on capacity beyond queue consumers |

## Simplification check

- Removed: universal-parser monolith, vendor contracts, embedded quarantine logic.
- Simplest viable option: one parser is simpler, but its blast radius and missing quarantine fail HR-4/HR-5.

## Consequences

- **Positive:** independent scaling and deployment per format; redaction and quarantine are first-class stages; new formats slot in as new workers.
- **Negative:** several deployables and queues to operate; worker images must share the common document-ID conventions.
- **Follow-ups:** define the shared extraction schema (owner: chunking ADR-0005); quarantine review procedure (owner: data lifecycle ADR-0006).

## Neglected

- Vendor parsing for any format, including OCR-as-a-Service — residency rules it out for now.
- Content-based format detection heuristics — the upload registration records the declared type.
