---
description: Check and update every Markdown document for consistency with the ADRs and the C4 index, sync the indexes, and report contradictions
argument-hint: "[check|fix] (default: fix)"
allowed-tools: Read, Grep, Glob, Edit, Write, Bash
---

# Documentation consistency pass

Maintain the documentation system: one fact, one canonical home; no contradictions; indexes match reality; the architecture summary and the C4 index stay current.

This is the mechanical pass. Run `/update-docs` first to reconcile decisions across the Markdown
files; this command then checks the ADR/C4 indexes, the C4 mechanical rules, and the document
checks below. The local, gitignored plan is out of scope except where a check says otherwise.

Mode: `$ARGUMENTS` — `check` reports only; `fix` or empty applies safe fixes and reports.

## 1. Inventory

List every Markdown file, tracked and untracked:

```bash
git ls-files '*.md'
git ls-files --others --exclude-standard '*.md'
```

Read every file. Also inventory drawing assets:

```bash
git ls-files 'ADR/*.xml' 'ADR/*.png' 'architecture/**/*.drawio' 'architecture/**/*.png'
git ls-files --others --exclude-standard 'ADR/*.xml' 'ADR/*.png' 'architecture/**/*.drawio' 'architecture/**/*.png'
```

Confirm the folder move:

```bash
test -d architecture && test ! -d c4-architecture && test ! -d ARCHITECTURE
```

## 2. Precedence when documents disagree

1. `ADR/NNNN-*.md` — decisions. Highest authority.
2. `ARCHITECTURE.md` — the summary, register, and the v1 repository layout, store configuration,
   and CI/test fixtures.
3. `REQUIREMENTS.md` — what must be true.
4. `SECURITY.md` — the v1 security baseline.
5. `DECISIONS.md` — v1 fixed implementation choices, scope cuts, and the open alignment item. ADRs win over this file; it never edits an accepted decision.
6. `.claude/commands/create-c4.md` — the canonical C4 drawing standard.
7. `README.md` — landing page; `architecture/README.md` — the C4 index table.
8. Subfolder READMEs — local layout and scope.

The local, gitignored `docs/plans/v1/` is a working plan, not a committed source. Root documents
and ADRs win over it; the committed reference is `ARCHITECTURE.md`, `SECURITY.md`, and
`DECISIONS.md`. `PLAN.md` and `docs/plans/` are in `.gitignore` and must not be linked from tracked
Markdown.

`AGENTS.md` and `CLAUDE.md` only route; they must not contain rules that contradict the documents
above. `AGENTS.md` is the context router for the `/implement` loop; detailed agent contracts live
in `.claude/agents/*.md`.

If two sources disagree, the ADR wins and the lower source is corrected. If the ADR is wrong, do not edit it: propose a superseding ADR and report it.

## 3. Checks

| ID | Check |
| --- | --- |
| DOC-01 | `README.md` is a landing page: no repository layout tree, no requirement list, no architecture decisions. It links to `ADR/README.md`, `REQUIREMENTS.md`, and `architecture/`. |
| DOC-02 | `REQUIREMENTS.md` uses `- [ ]` / `- [x]` checkboxes, IDs are unique and sequential, no service or library prescriptions, and no box is checked without implementation evidence. |
| DOC-03 | `ARCHITECTURE.md` register has one row per ADR and no stale rows. Number, one-line decision, scope, status, and date match the ADR files. No decision appears that is not in an ADR. Open decisions are labelled Open. |
| DOC-04 | `ADR/README.md` holds the decisions table with one row per ADR file and no stale rows. Columns are Nr, Title, Context, Decided, and Source file; Context and Decided stay high-level (at most ~150 words per cell). Rows are sorted by number. Status, scope, date, deciders, and contributor live in the ADR files. A Candidate decisions table, if present, is a backlog, not the index: candidate rows are not ADR rows and are not synced from ADR files. |
| DOC-05 | ADR filenames match `NNNN-kebab-title.md`; numbers are unique, four digits, and sequential without unexplained gaps; required header fields (Status, Date, Deciders, Contributor, Scope, Related) and sections (Context, Options considered, Decision, Well-architected assessment, Simplification check, Consequences) exist; status and scope values are valid; dates are ISO. |
| DOC-06 | ADRs are high-level and platform-agnostic: flag implementation detail, a specific AWS/Azure/Kubernetes service choice in a high-level ADR, missing alternatives, missing negatives in Consequences, an assessment that ignores security, reliability, or cost, missing simplification, or a settled decision recorded outside an ADR. Implementation detail belongs in code or the C4 drawings in `architecture/`. |
| DOC-07 | Every referenced `.drawio`, `.xml`, or `.png` exists. ADR sketches use `NNNN-<drawing-name>.xml` and `.png`; every PNG has its XML source; no claimed render is missing; inline XML is a complete `<mxfile>` in a fenced `xml` block. C4 files are complete `<mxfile>` documents with one `<diagram>` page. |
| DOC-08 | Every relative Markdown link resolves, case-sensitively, including anchors when the anchor target is checkable. |
| DOC-09 | Terminology is consistent: drawings live in `architecture/` (system-wide in `architecture/c4/`, including the AWS-specific Level 3 drawings, platform-specific in `architecture/<aws\|azure\|k8s>/`, local-profile realisation copies in `architecture/local/`); there is no `c4-architecture/` or `ARCHITECTURE/` folder and no link to one; "C4" is uppercase; "draw.io" is spelled consistently; Level 3 technology tokens in filenames are lowercase (`aws`, `azure`, `k8s`); no stale `kubernetes/` path or `template.md` reference. |
| DOC-10 | `CLAUDE.md` imports `AGENTS.md`; `AGENTS.md` stays a context router (repository context, canonical documents, hard rules, `/implement` loop, routing table), points to `.claude/agents/*.md` for detailed contracts, directs ADR creation to `/create-adr`, C4 creation to `/create-c4`, does not restate the detailed plan reference, and does not contradict the canonical documents. |
| DOC-11 | No secrets, credentials, tokens, account IDs, or real personal data. Synthetic data only. |
| DOC-12 | The canonical ADR template lives in `.claude/commands/create-adr.md`; ADR files use its fields and sections. The platform agents must not contain a competing template, and `ADR/template.md` must not exist. The canonical C4 standard lives in `.claude/commands/create-c4.md`; agents and commands must not contain a competing drawing standard. |
| DOC-13 | `architecture/` exists and holds the current drawings: system-wide C4 XML sources with their PNG renders and the walkthrough PDF under `architecture/c4/`, platform drawings under `architecture/<aws\|azure\|k8s>/` (plus `gcp/`), and the local profile's realisation copies under `architecture/local/`; `c4-architecture/` and `ARCHITECTURE/` do not exist. The system-wide C4 index is the table in `architecture/README.md` with one row per `architecture/c4/` drawing; each platform README indexes its own drawings with one row per file; `architecture/local/README.md` indexes the realisation copies. No stale rows. |
| DOC-14 | Requirement IDs cited by ADRs exist. A requirement affected by a decision is referenced; no ADR cites a nonexistent ID. |
| DOC-15 | Each ADR's `## Well-architected assessment` covers operational excellence, security, reliability, performance efficiency, cost optimization, and sustainability. Each row has an impact and evidence, or an explicit `N/A` reason. `## Simplification check` names removed, merged, or deferred components and the simplest viable option. Material gaps are in Consequences → Follow-ups with severity and owner. |
| DOC-16 | The platform agent files own only C4 Level 3 drawings for their target. They reference `/create-adr` for high-level decisions and `/create-c4` plus `.claude/commands/create-c4.md` for the C4 process. They do not own Levels 1 or 2, do not contain an ADR template, and do not contain a competing drawing standard. |
| DOC-17 | `.claude/commands/create-adr.md` exists and contains the platform-agnostic scope gate, the ADR template, and the review/fix loop with `adr-reviewer` that asks which findings to fix and repeats until no Blocking or Major findings remain. |
| DOC-18 | `.claude/commands/create-c4.md` exists and contains the draw → review → fix → user confirmation gate, the level sequence, and the Level 3 handoff. `.claude/agents/c4-reviewer.md` exists, is read-only, blocks confirmation on Blocking or Major findings, and performs the mechanical checks from the review checklist in `.claude/commands/create-c4.md` (there is no static validator). |
| DOC-19 | C4 naming and versioning: system-wide Level 1 files match `lvl1_v<K>_<drawing_name>.drawio` and Level 2 files match `step<K>_lvl2_v<N>_<drawing_name>.drawio`; existing platform-specific Level 2 visualizations match `<platform>_step<K>_lvl2_v<N>_<drawing_name>.drawio`; Level 3 files match `lvl3_v<K>_<aws\|azure\|k8s>_<drawing_name>.drawio`, except the AWS-specific Level 3 drawings, which stay in `architecture/c4/` and match `step<K>_lvl3_v<N>_<container>.drawio` (the exception recorded in `ARCHITECTURE.md`); version numbers are not reused; confirmed versions are not overwritten; the index row matches the file's level, version, drawing name, and status. |
| DOC-20 | Every `architecture/**/*.drawio` is well-formed XML with one `<diagram>` page, and the mechanical rules of the review checklist in `.claude/commands/create-c4.md` hold (naming, ids, title block, colours, shapes, type tags, edge directions, no crossings or overlaps), or the Blocking findings are reported for `/create-c4` to fix. The semantic review belongs to `c4-reviewer`; this pass checks presence, naming, indexing, and mechanical well-formedness. |
| DOC-21 | When the local, gitignored `docs/plans/v1/` exists, `roadmap.md` has exactly one row per `chunk-NN.md`, every file link resolves, every status is one of `planned`, `implementing`, `in-review`, `done`, `blocked`, and every dependency names an existing chunk. No chunk file is orphaned and no table row points to a missing file. |
| DOC-22 | When the local, gitignored `docs/plans/v1/` exists, every chunk file carries `Status`, `Depends on`, `Parallel with`, `Agents`, a numbered `Scope`, a `Routing` table, and a `Flow` table. The `Routing` and `Flow` step sets match; a routed step may use a sub-label (`2a`, `2b`) when one numbered scope step spans two technologies. Every routed agent is one of `infra-dev`, `backend-dev`, `frontend-dev`, `docs-writer`, `reviewer`, `adr`, `c4`, and every non-command agent file exists in `.claude/agents/`. |
| DOC-23 | When the local, gitignored `docs/plans/v1/` exists, the roadmap status and the chunk file `Status` agree. A chunk marked `done` has every `Flow` row `done`; a chunk with any `in-progress` row is `implementing`; a chunk with a passed review but no merge is `in-review`. Never mark a chunk done from code alone. |
| DOC-24 | The routing tables in `AGENTS.md` and `.claude/commands/implement.md` use the same agent names, with two documented exceptions: `flow-router` is the state step and is not a step agent, and `architect-*` is reached through `/create-c4`. No command or agent describes a superseded route, a removed agent, or a second implementation command. |
| DOC-25 | When the local, gitignored `docs/plans/v1/` exists, its chunks may name specific technologies (implementation guidance), but they must not silently contradict an accepted ADR or C4 drawing. The applied alignment revisions (A2–A18) are in the ADRs; the one open item, A1, is recorded in `DECISIONS.md` under **Open alignment (A1)** with its target file and change. The ADR wins; a change routes through `/create-adr` or `/create-c4`. |
| DOC-26 | `PLAN.md`, if present, is a local gitignored pointer, not a duplicate: it links to the local plan and contains no chunk scope, no store configuration, and no decision text. It is not linked from tracked Markdown. |
| DOC-27 | The ultra-simple UI constraint is stated in `AGENTS.md` and `.claude/agents/frontend-dev.md`; when the local UI chunks (`chunk-01`, `chunk-02`, `chunk-05`, `chunk-07`) exist, they also state it. No client-side cache and no `localStorage`, `sessionStorage`, IndexedDB, Cache API, or service worker; auth may use the OIDC library's in-memory store or an HttpOnly auth cookie. No plan or agent introduces another persistence mechanism. |
| DOC-30 | `PLAN.md` and `docs/plans/` are in `.gitignore`; no tracked Markdown links to either. The committed reference is `ARCHITECTURE.md`, `SECURITY.md`, and `DECISIONS.md`. |
| DOC-31 | `ARCHITECTURE.md` contains the v1 repository layout, store configuration, and CI/test fixtures; `SECURITY.md` contains the security baseline; `DECISIONS.md` contains the fixed decisions, scope cuts, and the open alignment item. Each names its authoritative ADRs and does not replace them. |
| DOC-28 | Agent and command skill references use the manifest-name prefix `superpowers:<skill>` and name one of the plugin's skills: `using-superpowers`, `writing-plans`, `executing-plans`, `test-driven-development`, `systematic-debugging`, `verification-before-completion`, `requesting-code-review`, `receiving-code-review`, `dispatching-parallel-agents`, `subagent-driven-development`, `using-git-worktrees`, `finishing-a-development-branch`, `writing-skills`. The plugin id `superpowers@local` is only the enablement key in `.claude/settings.json`, not a skill prefix. No agent invents a skill. |
| DOC-29 | `.claude/settings.json` enables `superpowers@local`, and `AGENTS.md` documents the local marketplace path and the exact skill namespace. The marketplace folder exists at the documented path with `.claude-plugin/marketplace.json` and `superpowers/.claude-plugin/plugin.json`. |

Self-scan note: this command file quotes the stale folder name, prohibited names, and the skill
namespace forms. When applying DOC-09, DOC-12, and DOC-28, treat those occurrences as instructions,
not content; do not flag this file for them.

## 4. Fix policy

Safe to fix without asking, in `fix` mode:

- Sync `ADR/README.md` and the `ARCHITECTURE.md` register from the ADR files.
- Sync the C4 index table in `architecture/README.md` from the XML files and their title blocks.
- Fix a broken relative link when the target is unambiguous.
- Sort tables by ADR number or by C4 level and version; normalize dates to ISO; normalize status and scope values.
- Fix stale terminology and folder names (`c4-architecture/` or `ARCHITECTURE/` to `architecture/`, `kubernetes/` to `k8s/`).
- Add missing canonical-document links to a README.
- Fix the ADR index or C4 index heading levels or table headers.
- Fix a broken `docs/plans/v1/` link and add a missing roadmap row when the chunk file exists.
- Normalize a plan status word to the allowed set when the intended value is unambiguous; do not
  change the chunk's flow position.

Ask before:

- Editing an accepted ADR's decision, context, or consequences.
- Deleting content or moving files.
- Changing a requirement or checking a box.
- Changing a C4 drawing's level, scope, or confirmed status.
- Changing a chunk's status, dependency, or routed agent.
- Marking a `Flow` row `done` or a chunk `done`.

Never:

- Invent a decision or an option.
- Mark a requirement done without evidence.
- Mark a chunk `done` without a passed `reviewer` verdict and a user-reported merge.
- Turn `PLAN.md` back into a second plan document; it stays a pointer.
- Change `Proposed` to `Accepted` without explicit user acceptance.
- Change a C4 drawing to `Confirmed` without explicit user confirmation.
- Fabricate a PNG or claim a render exists.
- Create `ADR/template.md`.
- Create, supersede, or deprecate an ADR. That belongs to `/create-adr`.
- Add or remove a row in the Candidate decisions table in `ADR/README.md`. Rows leave only when `/create-adr` realizes them as ADRs.
- Draw or edit a C4 diagram. That belongs to `/create-c4` and the platform architects.

## 5. Sync the indexes

For each ADR file, extract the title, status, scope, date, deciders, contributor, and the one-line decision. Ensure both `ADR/README.md` and the `ARCHITECTURE.md` decision register have the row. When an ADR is `Superseded by ADR-NNNN`, keep the row and show the status. Remove only rows whose ADR file no longer exists, after confirming the deletion was intentional.

For each `architecture/**/*.drawio`, extract the level and version from the filename, and the level, drawing name, version, status, requirements, and ADRs from the title block. Ensure the C4 index table in `architecture/README.md` has exactly one current row per drawing. Superseded versions are removed from the folder after the newer version is committed (git history keeps them). Do not change a `Confirmed` status without explicit user approval.

## 6. Run the mechanical C4 check

For each `architecture/**/*.drawio`, go through the review checklist in `.claude/commands/create-c4.md` by hand: parse the XML, check the file naming, one `<mxfile>`/one `<diagram>`, unique cell ids, edge endpoints and waypoints, title block, Level 1 ids/order/shapes/colours/type tags/edge directions/line styles/legend, Level 2/3 bands, `[technology]` and `[protocol]` tags, business bullets, vendor leakage, queue-on-edge, orphan boxes, overlaps, crossings, and edges through boxes.

Report Blocking findings as DOC-20. Report Major findings for `/create-c4` and `c4-reviewer` to resolve; this pass does not waive them. If there are no C4 drawing files yet, state that the check is not applicable.

## 7. Output

1. **Summary:** files checked, files changed, findings by severity.
2. **Findings table:** Check | File | Finding | Severity | Action.
3. **Changes:** files edited with a one-line reason, plus `git diff --stat`.
4. **C4 mechanical check summary:** drawings checked against the review checklist, Blocking/Major/Minor counts.
5. **Open questions** that need the user or a platform architect.
6. **Next action:** the smallest step that resolves the highest-severity finding (for example, "run `/create-c4` to draw Level 1" or "run `architect-azure` to settle the model provider").

In `check` mode, perform sections 1–3 and 6, report what section 5 would change, and produce section 7's output. Make no edits.
