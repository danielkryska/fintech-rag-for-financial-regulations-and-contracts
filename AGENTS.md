# Agents

Context and routing for AI agents. This file stays thin: it says what the repository is, which
documents win, and which agent or command owns each kind of work. Detailed contracts live in
[.claude/agents/](.claude/agents/); decisions live in ADRs.

## What this repository is

A portfolio-grade, synthetic RAG showcase for a Swiss private bank or insurer. The system ingests
regulations, contracts, and policies; redacts PII; chunks; indexes BM25 and vectors; retrieves
with query-time permissions; answers with inline citations; streams; audits; and evaluates.

v1 is implemented on AWS and emulated locally with MiniStack. The repository delivers three
technology slices at once:

- **Infrastructure** — `network/`, `infrastructure/`, `local/` (Terraform, Docker Compose).
- **Backend** — `backend/` (Python 3.12 workers, contracts, evaluation).
- **UI** — `ui/` (React + TypeScript + Vite).

The committed reference is [ARCHITECTURE.md](ARCHITECTURE.md), [SECURITY.md](SECURITY.md), and
[DECISIONS.md](DECISIONS.md). The working implementation plan is local and gitignored under
`docs/plans/v1/` (a roadmap plus one `chunk-NN.md` per chunk); the active chunk file is the scope
for `/implement`.

## Read first

1. [REQUIREMENTS.md](REQUIREMENTS.md) — what must be true. Tick a box only when implemented and
   verified.
2. [ADR/README.md](ADR/README.md) — the decision index. ADRs are the source of truth.
3. [ARCHITECTURE.md](ARCHITECTURE.md) — the summary, decision register, and the v1 repository
   layout, store configuration, and CI/test fixtures.
4. [SECURITY.md](SECURITY.md) — the v1 security baseline.
5. [DECISIONS.md](DECISIONS.md) — v1 fixed implementation choices, scope cuts, and the open
   alignment item.
6. [docs/v1-scope.md](docs/v1-scope.md) — what v1 deliberately does not build, the C15
   pre-deployment review, and how the local profile relates to the target.
7. [architecture/](architecture/) — C4 drawings. Level 3 drawings are the code-layout contract.
8. The local, gitignored `docs/plans/v1/chunk-NN.md`, its `Routing` and `Flow` tables, and the
   Level 3 drawing for any worker the step touches.

## Hard rules

- **ADRs:** use `/create-adr` for every high-level decision and for the recorded v1 alignment
  revisions (`revise <A-row>`). Do not write or edit an ADR directly. Outside the recorded
  alignment, a change to an accepted ADR needs a superseding ADR. C6 owns the DeepSeek row (A1).
  The one other alignment edit is the single `Local realisation: see ADR-0023` back-link line
  under Consequences; it changes no decision.
- **C4:** use `/create-c4` for every drawing. Do not write draw.io XML directly. Levels 1 and 2
  are system-wide; Level 3 is drawn by the matching platform architect after Levels 1 and 2 are
  confirmed.
- **C4 non-negotiables:** at Levels 2 and 3, three bands (representation on top, business logic in
  the middle, repository at the bottom); at Level 1, top-down actors → one own-system black box →
  external systems. No line intersections, every line labelled with what happens, communication
  types in `[]` at all levels, queues/streams/brokers on lines instead of boxes, generic
  technology categories only at Level 2, specific technologies and complete infrastructure at
  Level 3. Drawings live in `architecture/` as draw.io XML; never use another format. A committed
  PNG render is exported at the highest scale draw.io can paint in one canvas (at most 2^25 px)
  with a long edge ≥ 4000 px, so its text stays legible when zoomed; a blurry, downscaled, or
  half-blank render is a failed render and is never committed.
  Every drawing has a render at that scale; re-export the whole folder with `make drawings-png`
  when a drawing changes (the exporter is the draw.io desktop CLI).
- **Contracts:** `backend/src/rag/contracts/` is the only source of message and API shapes. A
  contract change updates the JSON Schema, the Python DTO, the TypeScript type, and the contract
  test in the same change.
- **Ultra-simple UI:** no client-side cache and no `localStorage`, `sessionStorage`, IndexedDB,
  Cache API, or service worker. Auth state may use the OIDC library's in-memory store or an
  HttpOnly auth cookie; nothing else persists. React state is in memory only, so a refresh clears
  it.
- **Code follows the Level 3 drawings:** three layers (representation → business logic → data
  access), one regular service per worker, repositories own every external call, a unit of work
  per message. No mediator, CQRS, or ports in Python workers.
- **Comments are the exception, not the default.** Write one only where the code cannot show the
  reason: a workaround, an emulator or platform quirk, a non-obvious constraint, or a surprising
  side effect. Never narrate what the code does, never restate a name or a signature in a
  docstring, and never record history or change rationale in code — that belongs in the commit,
  the ADR, or `DECISIONS.md`. A reviewer flags a redundant comment as a finding.
- **Never commit secrets.** Synthetic data only; no real credentials or personal data. The
  MiniStack `access_key = "test"` / `secret_key = "test"` values are local emulator placeholders,
  not credentials.
- **Do not mark a requirement checked** without implementation and verification.
- **Gates:** `make lint test`, `make tf-check`, and the chunk's **Done when** checks. Integration
  tests carry the `integration` marker and never run in GitHub Actions.
- **Never commit on `master`.** One branch per chunk: `feat/c<N>-<slug>`.
- **One commit per chunk step, never a squash on merge.** Each green step is its own conventional
  commit on the chunk branch. Merge the pull request with a merge commit or a rebase so the step
  commits reach `master` and the release notes keep one entry per step.
- **The local plan stays local.** `PLAN.md` and `docs/plans/` are gitignored working files. Do not
  commit, track, or link them from tracked Markdown; the committed reference is `ARCHITECTURE.md`,
  `SECURITY.md`, and `DECISIONS.md`.
- **At the end of every task that changes Markdown**, run `/update-docs` in fix mode to reconcile
  decisions, then `/documentation` for the mechanical ADR/C4 index checks; resolve their findings
  before finishing.

## Commit messages

Commits are written for a reader of the changelog, not for the person who typed them. One commit
is one reviewable outcome; never mix unrelated steps.

- Format: `<type>(<scope>): <outcome>`, Conventional Commits.
- `type` is `feat`, `fix`, `docs`, `refactor`, `test`, `perf`, `build`, `ci`, or `chore`.
- `scope` is the product area — `architecture`, `drawings`, `files`, `contracts`, `backend`,
  `ingest`, `retrieval`, `answer-api`, `ui`, `infra`, `evaluation`, `security`. `contributing`,
  `process`, `scope`, and `release` cover repository-process, documentation-reconciliation,
  v1-scope, and release-automation commits. Never the chunk id.
- The subject is imperative, at most 72 characters, and states the outcome in business terms. No
  item codes (`A7`), file names, version numbers (`v16`), `C0`, or `C1` in the subject.
- The body carries the technical detail: what changed, why, and the recorded item or ADR ids. Wrap
  at 72–80 characters and use short bullets for a multi-part decision.
- End every commit with `Co-Authored-By: Claude Code <noreply@anthropic.com>`.

## The implement loop

`/implement <chunk-id>` delivers one chunk. The command is an orchestrator: it does not read code,
plans, or diffs itself; it routes, asks the user, commits, and updates the flow.

0. `flow-router` reads the roadmap and the active chunk and reports `STATE`, `CHUNK`, `STEP`,
   `NEXT_AGENT`, and `CONTEXT`. It tracks only flow state.
1. For each step, the orchestrator calls the step's agent with the chunk file, the step, the
   previous step's `HANDOFF`, and the relevant ADR/C4 paths.
2. A step agent returns `DONE` (changed files + real gate output) or `QUESTIONS` /
   `PLAN_MISMATCH`. The orchestrator commits each green step as its own commit and records the
   handoff in the chunk's `Flow` table. The branch is merged without squashing.
3. `reviewer` checks the chunk against its **Done when**, the ADRs, the drawings, and the gates.
   Fix all findings, re-review; maximum three rounds.
4. Push the branch. The user opens the pull request and reports the merge; mark the chunk `done`.
5. Run `/update-docs` to reconcile decisions, then `/documentation` for the mechanical index/C4
   checks. The next chunk starts in a new conversation.

Steps exchange context only through the orchestrator's handoff. Agents never message each other.
The flow-router never reads source code and never plans.

Steps whose scopes are file-disjoint (different slice, no shared module or file) may run as one
parallel wave, dispatched together. After each wave the orchestrator runs one wiring half-step —
not a numbered step — with the wiring owner (usually `infra-dev`): it connects outputs to
consumers (routes → authorizer, Lambdas → integrations, env vars and secrets → functions, UI →
API base URL, queues → producers/consumers), then `make lint test` and `make tf-check` must pass.
The wiring result is recorded in the next step's `HANDOFF`. Review never joins a wave; it starts
only after every step and the wiring pass are `done`.

## Routing

| Work | Agent or command |
| --- | --- |
| Flow state and the next step | `flow-router` |
| Terraform, AWS/MiniStack, local Compose, CI, Makefile | `infra-dev` |
| Python backend, contracts, workers, evaluation, tests | `backend-dev` |
| React + TypeScript UI | `frontend-dev` |
| Scope docs, runbooks, README, requirement evidence | `docs-writer` |
| Implementation review and gates | `reviewer` |
| ADR change | `/create-adr` |
| C4 drawing | `/create-c4` |
| Platform advice | `architect-aws`, `architect-azure`, `architect-k8s` |

## Superpowers plugin

The local marketplace is staged at `D:\claude-marketplace` (marketplace `local`, plugin
`superpowers` v6.4.2). Register it once with `/plugin marketplace add D:\claude-marketplace`; this
repo's `.claude/settings.json` enables `superpowers@local`, and the relative `./superpowers`
source loads in place, so no separate install step is needed.

The plugin id `superpowers@local` is only the enablement key in `.claude/settings.json`. Agent
skill references use the manifest-name prefix `superpowers:<skill>`:

- Implementers (`infra-dev`, `backend-dev`, `frontend-dev`): `executing-plans`,
  `test-driven-development`, `systematic-debugging`, `verification-before-completion`.
- `docs-writer`: `systematic-debugging`, `verification-before-completion`.
- `reviewer`: `verification-before-completion`, `systematic-debugging`.
- Orchestrator (`/implement`): `subagent-driven-development`, `dispatching-parallel-agents`,
  `using-git-worktrees`, `finishing-a-development-branch`, `receiving-code-review`,
  `verification-before-completion`.
- Planners and platform architects: `writing-plans`, `systematic-debugging`.
- `flow-router`: intentionally skill-free; it reads two plan files and git state only.

## Commands and agents

- `/implement` — one chunk, routed step by step. See
  [.claude/commands/implement.md](.claude/commands/implement.md).
- `/create-adr` — high-level, platform-agnostic ADR with the `adr-reviewer` loop.
- `/create-c4` — one C4 drawing with the `c4-reviewer` loop and the user confirmation gate.
- `/update-docs` — reconciles every committed Markdown file to one latest decision per topic, with
  no change records and no contradictions.
- `/documentation` — mechanical consistency pass over the ADR indexes, the C4 index, and the
  document checks; run it after `/update-docs`.
- `flow-router` — tiny state and step router for `/implement`.
- `infra-dev` — Terraform, AWS/MiniStack, local stack, CI.
- `backend-dev` — Python workers, commons, contracts, evaluation.
- `frontend-dev` — React and TypeScript UI.
- `docs-writer` — non-decision documentation and runbooks.
- `reviewer` — read-only implementation review.
- `adr-reviewer`, `c4-reviewer` — architecture-document review.
- `architect-aws`, `architect-azure`, `architect-k8s` — platform advice and Level 3 drawings.
