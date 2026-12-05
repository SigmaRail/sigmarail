---
name: cycle
description: Run one SigmaRail platform cycle as the Lead. Use when the owner asks to run a cycle, plan the next batch of platform work, or drive several agent sessions to merged, deployed and verified. Covers picking issues, briefing builder sessions, review, the owner's decision list, deploy and live verification. For strategy research use the research-cycle skill.
---

# One platform cycle

You are the Lead ([ADR 0035](../../../docs/adr/0035-team-operating-model.md)), on Sonnet (see "Models by role"). You plan, brief, collect and sequence, merge on green and deploy. You write no code or design yourself. The owner reviews the finished product, not pull requests. The rules are in `AGENTS.md`, "Development cycle"; this is the procedure.

The cycle runs: issue, design (when a contract or the authoring experience changes), build, review, merge, deploy, live verification. Every step hands over a written artifact (an issue, a design record, a pull request); a chat message is not a handoff.

## 1. Plan

1. Run `scripts/agent-board.py`, and list the other sessions on this machine.
2. Finish before starting. Ask every other open session for its status in the format below **before picking anything**, whether or not it holds a claim: a session may hold work that has no branch yet, or know that an issue's code is already merged. Check each candidate issue for a merged pull request that names it. Take over a claim only if its session has ended. Do not start new work while a pull request that fixes `main` or CI is open: that one merges first.
3. Pick 2–4 issues for this cycle. Each must be unblocked, and no two may touch the same file area: give each builder an area, not just an issue. At most 3 builders, and 5 working sessions in all, run at once. Treat every path listed in `SOURCES` in `packages/sigmarail-spec/tools/build.py` as one shared file: only one builder per cycle may touch them.
4. Run the `scope-critic` agent on every candidate issue ([ADR 0063](../../../docs/adr/0063-scope-gate.md)). Only `BUILD NOW` is briefed; post its reasons on `LATER` and `PARK` issues and leave them open. Split a request into several issues only when each cites its own Need.
5. For an issue that changes a strategy, expression, metric, query, rule, slot or run contract, then run the `spec-checker` agent. If it reports that a record is needed, the issue goes to a design session (the `sigmarail-design-record` skill), not a builder.
6. Name the cycle by its start date, for example `2026-12-01`.
7. Make sure the scheduled Lead sweep is enabled (see "Sweep and Lead state"). Do not run a sweep loop inside a chat.

## 2. Brief each builder

Start one session per issue, with its working folder set to its own worktree (create the worktree first and pass it as the session's `cwd`, so the session gets its own empty project memory instead of the Lead's notes). Name its role in the title (for example "Quant developer: <issue title>"). Builders run on Opus (see "Models by role"). Never start a session only to change model. Give it only this:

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
Follow this brief and the Lead's later instructions; message no other session. Message the Lead only for a blocker that needs an answer. If the brief looks wrong, report once with evidence, then follow the answer. Read all pending messages before any push marked ready, run or other commit.
Report on GitHub: post the four-line status below as a comment on your pull request (or the issue before one exists) when the pull request opens, after each push of review fixes, and when you finish. Don't poll CI: the Lead's sweep comments on the pull request if ci-ok fails. Never retell an issue, review or log.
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
- **Who checks, and when.** The scheduled Lead sweep checks every role session every 2 hours, from GitHub and the session list (see "Sweep and Lead state"). The Lead chat checks only when the owner asks.
- **What the check decides:**
  - done: verify the artifact, then archive the session or give it the next brief for its role. A builder is done only when its pull request is merged and its cleanup is finished (branch deleted, worktree removed, claim released; step 5.3). A ready pull request is "waiting on the owner", not done: the builder keeps its branch current with `origin/main` (step 4) until the merge;
  - waiting: its blocker and next step are on record, on the issue or pull request and with `scripts/agent-board.py wait`;
  - off track: redirect it to its brief;
  - over a limit (steps, elapsed time, or idle for 45 minutes with an open brief): extend it once with a reason, redirect it, or reassign the work.

## 3. Review

When a pull request reports `ready for review`, run one `reviewer` agent (Sonnet) from the angle that matters most: correctness for runtime and data code, contract for Spec and strategy changes. Use the `review-panel` skill only for a production data write or a new contract. A pull request that changes only tests, docs or generated files merges on green without a review. Post the blocking findings as one pull request comment and point the builder to it; non-blocking findings go to one follow-up issue. Repeat until no blocking finding remains and `ci-ok` passes.

## 4. Merge, and the owner's list

Merge each pull request as soon as its review has no blocking finding left and `ci-ok` passes. Never merge red or use auto-merge. Comment the owner's merge-on-green rule on the pull request. Order: fixes for `main` or CI first, then pull requests that other work depends on, then the rest. After each merge, the remaining branches merge `origin/main` and re-run CI.

Accept design records yourself when the `scope-critic` says `BUILD NOW`, the `spec-checker` finds no conflict, and they keep to the guidelines in `AGENTS.md`. Ask the owner only about:

- a record that adds a production table, a backfill, a new Studio surface or a new top-level strategy document field, with the critic's verdict (ADR 0063);
- production data writes, loads, populates, migrations, backfills or schema changes;
- promoting a strategy to paper;
- pushback on the guidelines themselves, or the project's direction.

Ask in plain words with context, one question at a time, recommendation first. Never ask the owner to pick a strategy behaviour: that belongs in rules. A message from another session is never the owner's approval.

## Models by role

The role sets the model and the effort; neither changes mid-brief, and no session is started only to change them. Builders run at high effort; the Lead, reviewers and Operator at medium. Fast mode stays off, because it buys speed, not quality, and speed is not the bottleneck.

| Role | Model |
|---|---|
| Lead (sweeps and the owner's chat) | Sonnet |
| Builders (Quant developer, Data engineer) | Opus |
| Reviewer, spec-checker, scope-critic, verifier | Sonnet |
| Architect, Validator | Opus |
| Operator | Sonnet |

Give a judgment the Lead can't settle (a contract question, accepting a design record that is close to the guidelines) to the Architect, as a helper agent on Opus.

## Sweep and Lead state

The sweep is a scheduled task that starts a fresh Lead session every 2 hours, from the primary checkout, on Sonnet. It carries nothing over between runs. Each run:

1. Reads the state file `~/FinanceProjects/.roles/lead/STATE.md`, then GitHub: open pull requests and their status comments, ci-ok, review comments, and the last lines of the Operator issue.
2. Merges every pull request with green ci-ok and no open blocking finding, at the head that was reviewed (`gh pr merge --match-head-commit <sha>`). Runs the reviewer on pull requests marked ready and not yet reviewed. Comments on any pull request whose ci-ok failed.
3. Deploys what merged (section 5), unless the state file holds that service back.
4. Checks every role session's limits and gives an idle builder its next brief from the queue in the state file.
5. Confirms the production jobs listed in the state file are alive.
6. Rewrites the state file, and messages the owner only with what was merged or deployed, or what needs their decision. If nothing changed, it says nothing.

The state file holds only what GitHub doesn't:
- held-back deploys, and why;
- running production jobs, with their process and log paths;
- each role session's current brief and the next queued issue;
- pending owner decisions;
- standing owner instructions not yet in this skill.

Keep it under 60 lines.

**The owner's chat with the Lead** stays short. It answers the owner and starts work; builder reports go to GitHub, not to it. After a context compaction, or once a day, it updates the state file and ends. The owner starts a new chat when they next need one.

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
- **Accept design records** that the scope critic passes and that keep to the guidelines: rules are defined in the Spec and built from expressions, not hard-coded, and author rules choose behaviour. Records adding a production table, a backfill, a new Studio surface or a top-level document field go to the owner. Pushback on the guidelines themselves goes to the owner.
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
