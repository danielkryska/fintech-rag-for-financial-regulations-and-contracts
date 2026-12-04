---
description: Deliver one chunk of the v1 plan — route each step to the right technology agent, review it, commit per step, and open the pull request.
argument-hint: "[chunk-id] (e.g. C0, C6, C13; default: next unblocked chunk)"
---

# Implement one chunk

You are the orchestrator. Stay light: do not read source code, diffs, or implementation files
yourself. `flow-router` tracks the flow; `chunk-planner` is not needed because every chunk file
already carries its steps and routing. Step agents hold their own context. You route, ask the
user, commit, and update the flow.

Pass each agent only what it needs: the chunk file, the step, the previous step's `HANDOFF`, and
the ADR/C4 paths the step cites. Continue the same agent instance with `SendMessage` for the same
kind of work. Subagents cannot ask the user: when an agent returns `QUESTIONS:`, ask with
`AskUserQuestion` and resume it with the answers.

## Scope

The scope is `docs/plans/v1/chunk-NN.md`. The chunk table, dependencies, and statuses are in
`docs/plans/v1/roadmap.md`. There is no ticket system, no task input, and no external API. Do not
start a chunk whose dependencies are not `done` unless the user explicitly directs a parallel
wave. Never work on `master`; one branch per chunk: `feat/c<N>-<slug>`.

## 0. Route

Call `flow-router` with the argument. It returns `STATE`, `CHUNK`, `STEP`, `NEXT_AGENT`,
`CONTEXT`, `BRANCH`, and `PR`.

| STATE | Action |
| --- | --- |
| `DIRTY` | Ask the user how to proceed; stop. |
| `BLOCKED` | Report the missing dependency or missing step; stop. |
| `DONE` | Tell the user the chunk is done; stop. |
| `PLANNED` | Go to 1. |
| `IMPLEMENTING` | Go to 2 at the reported step. |
| `IN_REVIEW` | Go to 3 (review) or 4 (fixes) as reported. |

Never decide state yourself.

## 1. Start the chunk

- Create or check out `feat/c<N>-<slug>` from `master`.
- Set the chunk's status to `implementing` in `docs/plans/v1/roadmap.md` and in the chunk file.
- If the chunk has no steps, stop and report it.

## 2. Implement step by step

For each implementation row in the chunk's `Routing` table (every row except `review`), in order:

1. Read the step text and the `NEXT_AGENT` from `flow-router`. Mark the row `in-progress` in the
   chunk's `Flow` table before dispatch.
2. Dispatch to exactly one route:

| Row | Dispatch |
| --- | --- |
| `infra-dev` | `Agent(subagent_type: "infra-dev")` |
| `backend-dev` | `Agent(subagent_type: "backend-dev")` |
| `frontend-dev` | `Agent(subagent_type: "frontend-dev")` |
| `docs-writer` | `Agent(subagent_type: "docs-writer")` |
| `reviewer` | `Agent(subagent_type: "reviewer")` |
| `adr` | Invoke the `/create-adr` skill; for C0 A1–A18 pass `revise <A-row>` |
| `c4` | Invoke the `/create-c4` skill for the drawing |

Never use `general-purpose`, `Explore`, `Plan`, or `claude` for a step.

3. Give the agent the chunk file path, the step, the previous step's `HANDOFF`, and the ADR/C4
   paths the step cites. For `adr` and `c4`, the skill owns its own read-first and review loop;
   pass it the chunk, the A-row, and the target file.
4. The agent must return `DONE:` with changed files and the real command output, or `QUESTIONS:` /
   `PLAN_MISMATCH:`.
5. On `DONE` with green gates: commit the step's files with
   `<type>(<scope>): <outcome>` as defined in the commit-message rule in `AGENTS.md`. The subject
   is business-readable and free of item codes, file names, version numbers, and chunk ids; the
   body carries the technical detail and the recorded item ids. Tick the row in the chunk's
   `Flow` table and store the agent's `HANDOFF` there. Never commit a red gate.
6. On `QUESTIONS:` or `PLAN_MISMATCH:`: ask the user, then resume the agent or re-route. Do not
   guess.

### Parallel waves and the wiring pass

Steps in one chunk are not always sequential. When the user directs a parallel wave, or when the
chunk's steps are plainly file-disjoint, group the remaining implementation rows into waves before
dispatching:

- A step may join a wave only when it touches disjoint paths (different slice: `backend/`, `ui/`,
  `infrastructure/`, `local/`, docs) and does not consume another wave member's output.
- Dispatch every member of one wave in a single message so they run concurrently; mark each row
  `in-progress` first.
- Two agents must never edit the same file or module. Two steps in the same slice that share
  `commons`, `settings`, `pyproject.toml`, or a service package are sequential unless each runs in
  its own git worktree (`Agent(..., isolation: "worktree")`) and you merge the worktrees before
  the wiring pass.
- The `review` row is never part of a wave; review starts only after every implementation row and
  the wiring pass are `done`.

After each wave lands, run **one wiring pass** — a half-step, not a numbered chunk step — before
the next wave:

1. Dispatch the agent that owns the chunk's wiring step (usually `infra-dev` when Terraform, API
   Gateway, queues, or IAM are involved) with every wave member's `HANDOFF` and the outputs it
   must connect.
2. It wires outputs to consumers: routes → authorizer id, Lambda handlers and ARNs → integrations,
   env vars and secrets → functions, UI → API base URL, queues and topics → producers and
   consumers. It changes only wiring files and contract-free glue.
3. It runs `make lint test` and `make tf-check` and returns `DONE` with the real output. Commit the
   wiring as `<type>(<scope>): wire <wave subject>` with a product scope, never the chunk id, or
   fold it into the chunk's numbered wiring step when that step follows immediately.
4. Record in the next step's `HANDOFF` which wave it came from and what the wiring pass connected.
   The wiring pass gets no `Routing` row and never replaces the chunk's numbered wiring or test
   steps.

Steps exchange context only through the `HANDOFF` you pass forward. Agents never message each
other.

## 3. Review

When `flow-router` reports the `review` row, dispatch `reviewer` with the chunk file, the `Flow`
table, and the gate results. It returns numbered findings and `VERDICT: PASS | FAIL`.

Fix all findings by resuming the owning step agent, then re-review. Maximum three rounds. After
round three, ask the user: continue, re-scope, or ship as is.

The reviewer passes only when:

- every implementation row is `done` with a commit;
- the chunk's **Done when** checks pass against the local stack;
- `make lint test` and `make tf-check` pass;
- the code matches the Level 3 drawings and the contracts;
- no ADR or C4 contradiction, no secret, no real personal data, and no unchecked requirement.

## 4. Close

1. Set the chunk's roadmap status to `in-review`.
2. Push the branch: `git push -u origin HEAD`.
3. Ask the user for the pull-request link; record it in the roadmap. Tell the user to merge with a
   merge commit or a rebase, never a squash: the branch already carries one commit per step and
   the release notes read from that history.
4. When the user reports the pull request merged or approved: set the status to `done`, pull
   `master`, and tell the user to start a new conversation with `/implement <next-chunk>`.
5. Run `/update-docs` in fix mode to reconcile decisions, then `/documentation` for the mechanical
   ADR/C4 index checks; resolve their findings before finishing.

## Rules

- No external APIs: no ticket systems and no `gh`. The user opens pull requests and pastes review
  comments; merged is user-reported.
- ADRs and C4 drawings go through their commands. Never write or edit them directly.
- The plan files are the flow record: update the chunk's `Flow` table and the roadmap status as
  you go. No separate task tracker.
- `PLAN.md` and `docs/plans/` are gitignored working files. Never `git add` them; commit only the
  code and the tracked root reference docs (`ARCHITECTURE.md`, `SECURITY.md`, `DECISIONS.md`).
- If the conversation is compacted, resume from `docs/plans/v1/roadmap.md` and the active chunk
  file; never re-gather context from code.

## Skills

From the local `superpowers@local` plugin:

- `superpowers:subagent-driven-development` — the step-agent pattern for every implementation
  row.
- `superpowers:dispatching-parallel-agents` — for a wave of file-disjoint steps (or chunks)
  dispatched together; the roadmap's dependency table defines cross-chunk disjointness and the
  chunk's step scopes define within-chunk disjointness.
- `superpowers:using-git-worktrees` — when the user asks for an isolated worktree instead of a
  branch in the main checkout.
- `superpowers:verification-before-completion` — before committing a step or claiming a gate
  green.
- `superpowers:finishing-a-development-branch` — when the chunk is ready to push and close.
- `superpowers:receiving-code-review` — in the PR fix phase, before applying review comments.
