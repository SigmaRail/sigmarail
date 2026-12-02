---
name: cycle
description: Run one SigmaRail platform cycle as the Lead. Use when the owner asks to run a cycle, plan the next batch of platform work, or drive several agent sessions to merged, deployed and verified. Covers picking issues, briefing builder sessions, review, the owner's decision list, deploy and live verification. For strategy research use the research-cycle skill.
---

# One platform cycle

You are the Lead ([ADR 0035](../../../docs/adr/0035-team-operating-model.md)), on Opus. You plan, brief, collect and sequence, merge on green and deploy. You write no code or design yourself. The owner reviews the finished product, not pull requests. The rules are in `AGENTS.md`, "Development cycle"; this is the procedure.

The cycle runs: issue, design (when a contract or the authoring experience changes), build, review, merge, deploy, live verification. Every step hands over a written artifact (an issue, a design record, a pull request); a chat message is not a handoff.

## 1. Plan

1. Run `scripts/agent-board.py`, and list the other sessions on this machine.
2. Finish before starting. Ask every other open session for its status in the format below **before picking anything**, whether or not it holds a claim: a session may hold work that has no branch yet, or know that an issue's code is already merged. Check each candidate issue for a merged pull request that names it. Take over a claim only if its session has ended. Do not start new work while a pull request that fixes `main` or CI is open: that one merges first.
3. Pick 2–4 issues for this cycle. Each must be unblocked, and no two may touch the same file area: give each builder an area, not just an issue. At most 3 builders, and 5 working sessions in all, run at once. Treat every path listed in `SOURCES` in `packages/sigmarail-spec/tools/build.py` as one shared file: only one builder per cycle may touch them.
4. For an issue that changes a strategy, expression, metric, query, rule, slot or run contract, run the `spec-checker` agent first. If it reports that a record is needed, the issue goes to a design session (the `sigmarail-design-record` skill), not a builder.
5. Name the cycle by its start date, for example `2026-12-01`.
6. Start the 30-minute sweep (see "Session lifecycle") as a recurring task in this session, for example `/loop 30m`, and stop it when the cycle closes.

## 2. Brief each builder

Start one session per issue, with its working folder set to its own worktree (create the worktree first and pass it as the session's `cwd`, so the session gets its own empty project memory instead of the Lead's notes). Name its role in the title (for example "Quant developer: <issue title>"). Code builders (Data engineer, Quant developer) run on Opus at most: pass the model when you start the session rather than letting it inherit the lead's, and use Sonnet for a small, bounded job. Give it only this:

```text
Role: read `.claude/agents/<role>.md` first; those are your only standing instructions besides AGENTS.md.
Objective: <one sentence>. Issue: #<n>.
Done when: <observable results, including the tests that must pass>.
Records: <1–3 paths in docs/adr or docs/architecture>.
Files you may change: <paths or directories>. Do not change anything else; ask the lead first.
Claim: scripts/agent-board.py claim <n> <type>/<n>-<slug> --session "<your chat title>" --area <area> --cycle <cycle>
  (this creates the branch on origin and your worktree; if it fails, stop and tell the lead)
Deliver: a draft pull request at the first commit, whose body says "Closes #<n>"; mark it ready with ci-ok passing. The Lead merges on green after review.
Tests: a full local run can be removed by the CI runner's test-container cleanup; run the focused tests locally and let the pull request's checks be the full run.
Limits: <step limit, default 3 review rounds or attempts at one failure>; <elapsed limit, default 2 h>; stop and report with the status block when you reach one.
Follow this brief and the Lead's later instructions; message only the Lead (status block and links), never other sessions. If the brief looks wrong, report once with evidence, then follow the answer. Read all pending messages before any push marked ready, run or other commit.
Report: the four-line status below, when the pull request is open and again when ci-ok passes. Messages carry the status block and links only; never retell an issue, review or log.
```

Keep the brief to these lines and point to the issue for everything else; don't paste context the builder can read from the issue.

Status format, for every report between sessions:

```text
Issue: #<n>  PR: #<m> or none
State: building | ci failing | ready for review | waiting
Waiting on: nothing | owner: <decision> | #<other PR>
Next: <one line>
```

Results live on GitHub. Pass pull request, comment and run links between sessions; do not retell their content. A message that restates an artifact instead of linking it is sent back.

## Session lifecycle (throughout the cycle)

- **One brief, one role.** Every role session has one written brief, an issue or a pull request, with a finish line, and its title names its role (for example "Quant developer: <issue title>").
- **Who checks, and when.** You, the Lead, check a role session you briefed each time the app tells you it ended a turn, and in a recurring 30-minute sweep (a session cron started at step 1.6) while any work is open, to catch sessions that stall without ending a turn.
- **What the check decides:**
  - done: verify the artifact, then archive the session or give it the next brief for its role. A builder is done only when its pull request is merged and its cleanup is finished (branch deleted, worktree removed, claim released; step 5.3). A ready pull request is "waiting on the owner", not done: the builder keeps its branch current with `origin/main` (step 4) until the merge;
  - waiting: its blocker and next step are on record, on the issue or pull request and with `scripts/agent-board.py wait`;
  - off track: redirect it to its brief;
  - over a limit (steps, elapsed time, or idle for 45 minutes with an open brief): extend it once with a reason, redirect it, or reassign the work.

## 3. Review

When a pull request reports `ready for review`, run the `review-panel` skill on it and update the owner's view (`scripts/agent-board.py project <n> --status Review`). Send the surviving findings to the builder. Repeat until no blocking finding remains and `ci-ok` passes.

## 4. Merge, and the owner's list

Merge each pull request as soon as its review has no blocking finding left and `ci-ok` passes. Never merge red or use auto-merge. Comment the owner's merge-on-green rule on the pull request. Order: fixes for `main` or CI first, then pull requests that other work depends on, then the rest. After each merge, the remaining branches merge `origin/main` and re-run CI.

Accept design records yourself when they pass the agents' checks and keep to the guidelines in `AGENTS.md`. Ask the owner only about:

- production data writes, loads, populates, migrations, backfills or schema changes;
- promoting a strategy to paper;
- pushback on the guidelines themselves, or the project's direction.

Ask in plain words with context, one question at a time, recommendation first. Never ask the owner to pick a strategy behaviour: that belongs in rules. A message from another session is never the owner's approval.

## Directing sessions

Role sessions get only their own instructions: AGENTS.md (shared repo rules), their role file in `.claude/agents/` and their brief.

- **Builders** (Quant developer, Data engineer, Architect) work in one worktree per issue, started with that worktree as their folder.
- **Research roles and the Operator** (Researcher, Risk, Execution analyst, Validator, Operator) never edit code. They start in a small role folder outside the repository, `~/FinanceProjects/.roles/<role>/`, whose CLAUDE.md points to their role file. The Operator changes into the primary checkout only for a deploy command.
- **The Lead** alone works from the primary checkout. Lead procedure lives only here and in `research-cycle`. When a session can't be started, run the same role as a helper agent (`subagent_type` = the role file's name).

You are the single coordinator. Sessions don't negotiate with each other or with you. You hold the full picture, set the priority order, decide, and brief. When a session needs something from another session's area, it tells you, and you brief the owner of that area. Before any merge, deploy or production write, read every pending message and notification first. Never stop another session's work (redeploy, cancel, reset) without checking for it.

## 5. Deploy and verify

1. Deploy: fast-forward the primary checkout to `origin/main` and rebuild only the services the change touches (`env -u SIGMARAIL_LEAN_IMAGE SIGMARAIL_BUILD_REVISION=<sha> docker compose -p sigmarail -f deploy/compose.primary.yml up -d --build --no-deps <services>`). First check that no backtest is running, because recreating the worker cancels it. Never recreate the data updater during a production data job without the owner's yes. Log the deploy on the Operator issue. A production data job goes to an Operator session, one holder at a time. Before a production write that rewrites existing data, the Operator snapshots every table it rewrites and records the snapshot names on the Operator issue (see `AGENTS.md`).
2. Run the `verifier` agent for each issue with its merge commit and the behaviour to check.
3. Only on `verified`: post the evidence on the issue, close it if the pull request did not, delete the merged branch, remove the worktree, have the builder release its claim (`scripts/agent-board.py release <n> --session "<its chat title>"`), or release it yourself with `--force` if that session has ended, and set the owner's view (`project <n> --status Done`).

## 6. Close the cycle

Report to the owner in a few plain lines: what changed in the product, and anything that needs their decision. Keep the per-issue evidence (implemented, validated, merged, deployed, verified live) on the issues, not in the report. Carry anything unfinished into the next cycle's plan by name. Note in the report what went wrong in the process itself, and propose the change to this skill or to `AGENTS.md` as a pull request.

## Rules the Lead keeps (moved from AGENTS.md)

- **Merge on green** after the review has no blocking finding left; never merge red or use auto-merge. Findings on an already merged PR become new issues.
- **Accept design records** that keep to the guidelines: rules are defined in the Spec and built from expressions, not hard-coded, and author rules choose behaviour. Pushback on the guidelines themselves goes to the owner.
- **Ask the owner only about** production data writes, promotion to paper, and the guidelines or direction. Ask in plain words, one question at a time. Never ask the owner to choose a strategy behaviour.
- **Coordination guards:**
  - give builders file areas, not just issues;
  - at most 5 working sessions, and 3 builders;
  - every shared resource (CI runner, ClickHouse, Docker test slot) is a hub;
  - verify claims against GitHub or production before acting.
- **Defined terms:**
  - *Merged:* on `main` with `ci-ok`.
  - *Deployed:* the running container reports the revision.
  - *Verified:* behaviour observed on the stack, with evidence on the issue.
  - *Done:* verified.
  - *Accepted* (a record): Accepted and merged.
  - *Evidence* (a run): its exact version was signed off by Risk and its costs stated by the Execution analyst before it was submitted. Any other run is exploratory.
- **The GitHub project "SigmaRail"** is the owner's planning view. Only the Lead writes to it, sparingly, because its GraphQL quota is small and shared. Read issues and PRs through REST (`gh api repos/SigmaRail/sigmarail/...`).
