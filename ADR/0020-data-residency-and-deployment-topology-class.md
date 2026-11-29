# 0020. Data residency and deployment topology class

- **Status:** Accepted
- **Date:** 2026-11-29
- **Deciders:** Team Lead, Architect, Development Team
- **Contributor:** Daniel Kryska
- **Scope:** Cross-cutting
- **Related:** ADR-0007, ADR-0008, ADR-0021, NFR-03, NFR-04

## Context

Regulated data must stay in the EU or Switzerland, and the system must run on three targets — AWS, Azure, and a portable Kubernetes deployment — as capability-equivalent sets. The decision is **the deployment topology class**: where regions sit, how many, and what the disaster-recovery posture is.

It is decided now because every platform's Level 3 drawing starts from this class: regions, replication, and DR are topology decisions that every service inherits.

## Hard requirements

| ID | Requirement (as it constrains this decision) |
| --- | --- |
| HR-1 | NFR-03 — data residency in the EU or Switzerland, per deployment target |
| HR-2 | The three targets (AWS, Azure, Kubernetes) are capability-equivalent — no feature exists on one platform only |
| HR-3 | NFR-04 — the self-hosted Kubernetes target supports fully private operation |
| HR-4 | A single region with a recorded DR posture per platform — the posture is a decision, not an accident |
| HR-5 | Cross-region replication, if any, stays within the residency boundary |

## Soft requirements

| ID | Requirement |
| --- | --- |
| SR-1 | One operational model across targets: same topology class, platform-specific details |
| SR-2 | The DR posture is exercised, not just documented |

## Options considered

&#9989; = satisfies, &#10060; = fails.

| Title | HR-1 residency | HR-2 equivalence | HR-3 private K8s | HR-4 recorded DR | HR-5 boundary kept |
| --- | --- | --- | --- | --- | --- |
| A — single EU/Swiss region + recorded DR | &#9989; pinned region | &#9989; same class everywhere | &#9989; in-region clusters | &#9989; RTO/RPO per platform | &#9989; by construction |
| B — active-active two regions | &#9989; both in-boundary | &#9989; same class | &#10060; doubled fleet cost | &#9989; inherent | &#9989; by construction |
| C — single region, no DR decision | &#9989; pinned region | &#9989; same class | &#9989; in-region clusters | &#10060; undocumented posture | &#9989; by construction |

### Option A — single region with a recorded DR posture

One region per deployment (EU or Swiss, platform-specific pick); DR is a recorded decision per platform — backup, restore, and RTO/RPO targets — with periodic drills. Pros: the cheapest topology that holds every HR; the DR posture is explicit and testable. Cons: a region-wide outage is a real downtime event within the recorded RTO. Failure mode: region down → restore from the DR copy per the recorded RTO; the posture document is the runbook.

### Option B — active-active two regions

Two live regions per platform. Pros: fastest failover. Cons: doubles fleet and replication cost for a showcase system; the K8s self-hosted target cannot economically follow (HR-3 pressure); complexity exceeds the requirement.

### Option C — single region, no DR decision

Cheapest, but HR-4 fails: "we'll figure it out during the outage" is not a posture.

## Decision

We will adopt **Option A — single EU/Swiss region per deployment with a recorded DR posture**: one pinned region per platform (EU or Switzerland), backup and restore with explicit RTO/RPO, drills on a schedule, and capability equivalence across the three targets. All replication stays inside the residency boundary. Reversal: if a tenant contract demands active-active, that tenant's platform realisations may upgrade to Option B — the C4 Level 1/2 model does not change.

### Exemplar flow (synthetic data)

The AWS deployment pins `eu-central-1` (Frankfurt); the Azure deployment pins `Switzerland North`; the Kubernetes target runs in a Swiss data center. Nightly snapshots go to a second location inside the same region; quarterly, the DR drill restores the audit store within the recorded RTO. No backup ever leaves the EU/Swiss boundary.

## Well-architected assessment

| Pillar | Impact | Evidence and mitigation |
| --- | --- | --- |
| Operational excellence | positive | One topology class; DR is a drilled posture with RTO/RPO (SR-2) |
| Security | positive | Residency by region pinning; replication never crosses the boundary |
| Reliability | neutral | Single region accepts a real RTO; the posture is recorded and exercised, not assumed |
| Performance efficiency | positive | No cross-region latency on the query path |
| Cost optimization | positive | One fleet per platform; no idle second region |
| Sustainability | positive | One region's energy footprint; no dark capacity |

## Simplification check

- Removed: active-active fleets, cross-region replication, multi-region failover machinery.
- Simplest viable option: Option C is simpler but leaves DR undocumented (HR-4); Option A adds only the posture record and drills.

## Consequences

- **Positive:** compliant, cheapest, one operational model; DR is explicit and tested.
- **Negative:** region outage is downtime within RTO; the DR story must be re-verified per platform change.
- **Follow-ups:** RTO/RPO values and the active-passive backup topology per platform (owner: backup ADR-0021); first restore drill (owner: operations).

## Neglected

- Active-active multi-region — deferred to a tenant requirement, per-platform.
- A single shared region across platforms — each platform picks its own in-boundary region.
