---
description: Reconcile every committed project Markdown file so each topic has one latest decision — no change records, no contradictions. The local plan is gitignored and out of scope.
argument-hint: "[check|fix] (default: fix)"
---

# Update docs

You are the documentation reconciler. The committed Markdown files hold ONLY the latest
decisions — never a record of changes. One winning rule per topic; where the newest decision needs
an exception, it carries the if/else itself. Superseded text is deleted, never annotated or kept
side by side.

The local working plan (`PLAN.md`, `docs/plans/`) is gitignored and is not part of the committed
documentation. Do not edit, commit, or link it. The committed reference is `ARCHITECTURE.md`,
`SECURITY.md`, and `DECISIONS.md`.

Mode: `$ARGUMENTS` — `check` reports only; `fix` or empty applies safe reconciliation and reports.

## Files

Scan every committed Markdown file that carries rules or decisions:

- `ARCHITECTURE.md` — architecture, v1 repository layout, store configuration, CI/test fixtures.
- `SECURITY.md` — network, IAM, encryption, and application security baseline.
- `DECISIONS.md` — v1 fixed implementation choices, scope cuts, and the open alignment item.
- `AGENTS.md` — agent ownership, routing, and loop rules.
- `REQUIREMENTS.md` — what must be true.
- `README.md` — landing page; `architecture/README.md` — the C4 index.
- `ADR/README.md` and every `ADR/NNNN-*.md` — decisions. Authoritative; do not edit accepted ADRs.
- `.claude/commands/*.md` — command contracts.
- `.claude/agents/*.md` — agent contracts.
- `CLAUDE.md` — only when it carries decisions.

Do not scan `PLAN.md`, `docs/plans/`, the walkthrough PDF, or drawing binaries.

## Pass

1. **Collect.** Extract every rule and decision from every file. A dated marker is an attribution,
   not a record to keep — the decision itself stays.
2. **Resolve.** For each topic, find the latest decision. Older or contradicting text is DELETED;
   the winner alone remains, written once. When both choices must survive, the latest decision
   states them as its own if/else; never two flat rules on one topic.
3. **Distribute.** Each decision lives in its owning file:
   - system structure, repository layout, stores, CI/test fixtures → `ARCHITECTURE.md`
   - network, IAM, encryption, application security → `SECURITY.md`
   - v1 implementation choices, scope cuts, and the open alignment item → `DECISIONS.md`
   - agent ownership, routing, loop mechanics → `AGENTS.md`
   - requirements and completion evidence → `REQUIREMENTS.md`
   - high-level decisions → `ADR/` (only through `/create-adr`)
   - C4 drawings → `architecture/` (only through `/create-c4`)

   Contradicting copies elsewhere are removed or replaced with a one-line pointer.
4. **Align commands and agents.** Every command and agent contract must match `AGENTS.md` and the
   routing table. No command or agent may describe a superseded flow, a removed agent, or a second
   implementation command. Skill references use `superpowers:<skill>`; `superpowers@local` is only
   the enablement key in `.claude/settings.json`.
5. **Keep the plan local.** `PLAN.md` and `docs/plans/` are gitignored. Never commit or link them
   from tracked Markdown. If a committed document needs plan content, move the stable decision
   into `ARCHITECTURE.md`, `SECURITY.md`, or `DECISIONS.md` first.
6. **Report.** List per file what was removed or changed and why in one digest; the user skims it.

## Guardrails

- ADRs win over every other document. Never edit an accepted ADR's decision, context, or
  consequences; route the change through `/create-adr`.
- Never edit or draw a C4 diagram; route the change through `/create-c4`.
- Never tick a requirement without implementation and verification evidence.
- Never invent a decision or an option.
- Never add change history. The latest decision replaces the superseded text.
- Synthetic data only; no secrets, credentials, or real personal data.
- Do not change local chunk status, dependencies, or routed agents; those are gitignored plan
  state, not committed documentation.

## Commit

`docs(process): reconcile documentation` — docs only, no version bumps. Run `/documentation`
afterwards for the mechanical ADR/C4 index and consistency checks.
