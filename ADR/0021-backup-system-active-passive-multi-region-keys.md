# 0021. Backup system: active-passive copies, multi-region keys, and restore drills

- **Status:** Accepted
- **Date:** 2026-11-29
- **Deciders:** Team Lead, Architect, Development Team
- **Contributor:** Daniel Kryska
- **Scope:** Cross-cutting
- **Related:** ADR-0006, ADR-0007, ADR-0020, NFR-03

## Context

Every store holds regulated data, and the system must survive a failure that takes down a whole region or cluster. A backup that cannot be restored — or worse, that cannot be decrypted at the restore location — is not a backup. The decision is **how the active-passive backup works**: where the passive copy lives, how often it is made, how the encryption keys travel with it, and how restore is proven by drills.

It is decided now because the backup and key-replication topology is part of every platform's Level 3 drawing, and because a restore story retrofitted after the first incident is too late.

## Hard requirements

| ID | Requirement (as it constrains this decision) |
| --- | --- |
| HR-1 | Every store is backed up: raw, processed, vector, keyword, chunk, metadata, audit, archived, and the PII token map |
| HR-2 | Active-passive: a full copy of each store exists in a second location, outside the primary region but inside the residency boundary (ADR-0020) |
| HR-3 | A point-in-time copy is made every 3 hours — RPO ≤ 3 h |
| HR-4 | The encryption keys are reusable across regions: the passive region can decrypt every backup it holds (multi-region keys / replicated vaults) |
| HR-5 | Backups are encrypted with the same envelope scheme (ADR-0007); no backup is ever plaintext |
| HR-6 | Backups of WORM data (audit, processed) preserve the data lock — a restored copy is still immutable |
| HR-7 | Restore is exercised: a restore drill runs quarterly, and the recorded RTO target is ≤ 8 h |

## Soft requirements

| ID | Requirement |
| --- | --- |
| SR-1 | Backup traffic stays inside the residency boundary |
| SR-2 | Backup cost scales with data volume, not with query traffic |

## Options considered

&#9989; = satisfies, &#10060; = fails.

| Title | HR-1 all stores | HR-2 passive copy | HR-3 3 h RPO | HR-4 cross-region keys | HR-5 encrypted | HR-6 WORM kept | HR-7 drills + RTO |
| --- | --- | --- | --- | --- | --- | --- |
| A — platform-native backup with multi-region keys | &#9989; service covers all | &#9989; second in-boundary region | &#9989; 3 h schedule | &#9989; multi-region KMS / vault replication | &#9989; envelope-encrypted | &#9989; lock survives restore | &#9989; quarterly drill |
| B — self-managed export jobs | &#9989; custom per store | &#9989; second region | &#9989; 3 h cron | &#9989; replicated keys | &#9989; envelope-encrypted | &#10060; lock re-applied, not preserved | &#9989; quarterly drill |
| C — continuous replication only | &#9989; all stores | &#9989; second region | &#9989; near-zero RPO | &#9989; replicated keys | &#9989; envelope-encrypted | &#9989; lock replicates | &#10060; no point-in-time restore |

### Option A — platform-native backup with multi-region keys

AWS Backup, Azure Backup, and the Kubernetes equivalent (e.g. Velero) take point-in-time snapshots of every store on a 3-hour schedule into a second in-boundary region; the KMS keys are multi-region (AWS) / the vault is replicated (Azure) / the key store replicates (K8s), so the passive region decrypts its copies; quarterly drills restore a sampled store within the 8-hour RTO. Pros: every HR holds with platform machinery; schedules and retention are declarative. Cons: per-platform backup dialects; snapshot costs tracked per platform. Failure mode: primary region lost → restore from the passive copies begins per runbook; the quarterly drill proves the runbook before it is needed.

### Option B — self-managed export jobs

Custom jobs export each store on a schedule. Pros: one codebase across platforms. Cons: we re-implement snapshot consistency per store; WORM semantics are re-applied rather than preserved (HR-6 fails); export jobs become the system's most safety-critical code.

### Option C — continuous replication only

Live replication to the passive region. Pros: near-zero RPO. Cons: replication mirrors corruption and accidental deletion instantly — there is no point in time to restore to (HR-3/HR-7 fail); cost is continuous, not batch.

## Decision

We will adopt **Option A — platform-native backup with multi-region keys**: point-in-time snapshots of every store every 3 hours (RPO ≤ 3 h) into a second in-boundary region (active-passive), multi-region KMS / replicated vaults so the passive region decrypts its copies, WORM semantics preserved through restore, and quarterly restore drills against the recorded RTO of ≤ 8 h. Reversal: if a platform's native backup cannot meet the 3-hour RPO on the largest store, that platform moves to store-level incremental exports — never to replication-only.

### Exemplar flow (synthetic data)

At 03:00 the backup service snapshots all stores and copies them to the passive region. The audit store's snapshot lands with its data lock intact and is decryptable there — the multi-region key is active in both regions. At 10:15 a storage failure corrupts the primary metadata DB. The runbook restores the 09:00 snapshot into the passive region and re-points the BFF: service resumes at 12:10, inside the 8-hour RTO, with 1 hour 15 minutes of writes recovered from the queue backlog (ID-only messages make replay safe). The quarterly drill had already rehearsed exactly this path.

## Diagram

The backup and key-replication topology:

```mermaid
flowchart TD
    subgraph PRIMARY["Primary region (in-boundary)"]
        STORES["All stores<br/>raw · processed · vector · keyword<br/>chunk · metadata · audit · archived · token map"]
        KMS1["KMS / Key Vault<br/>multi-region key"]
        BACKUP["Backup service<br/>[service]<br/>3 h snapshots"]
    end
    subgraph PASSIVE["Passive region (in-boundary)"]
        COPY["Passive copies<br/>point-in-time snapshots"]
        KMS2["Replicated key<br/>same key material"]
    end
    BACKUP -->|"[snapshot] 3 h schedule"| COPY
    KMS1 -->|"[key replication] same key"| KMS2
    COPY -->|"[restore] decrypts with replicated key"| KMS2
```

## Well-architected assessment

| Pillar | Impact | Evidence and mitigation |
| --- | --- | --- |
| Operational excellence | positive | Declarative schedules; quarterly drills prove the restore runbook before incidents |
| Security | positive | Backups never plaintext; keys travel as replicated key material, not as secrets in the data path |
| Reliability | positive | 3 h RPO bounds data loss; active-passive survives a full region failure; WORM survives restore |
| Performance efficiency | neutral | Backup traffic is scheduled and off-peak; query path unaffected |
| Cost optimization | neutral | Passive copies roughly double storage cost — budgeted; cost scales with data, not traffic (SR-2) |
| Sustainability | neutral | Passive storage in cold tiers where the platform allows |

## Simplification check

- Removed: custom export jobs, continuous replication, per-store backup scripts.
- Simplest viable option: Option A is the simplest design that keeps point-in-time restore AND cross-region decryptability (HR-3/HR-4/HR-6).

## Consequences

- **Positive:** bounded data loss (3 h); region-failure survival; decryptable-by-design passive copies; drilled restores.
- **Negative:** passive-copy storage cost; the multi-region key must be managed as carefully as the data itself.
- **Follow-ups:** per-platform backup services in the Level 3 drawings (owner: platform architects); first restore drill date (owner: operations).
- **Local realisation:** see ADR-0023 (local prototype profile). This decision is unchanged.

## Neglected

- Continuous replication for zero-RPO — rejected in Option C because it mirrors corruption.
- Cross-tenant backup isolation — one backup domain per tenant boundary; physical separation deferred.
