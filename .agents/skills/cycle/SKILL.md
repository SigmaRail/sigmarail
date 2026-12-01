---
name: cycle
description: Run one SigmaRail platform cycle as the Lead. Use when the owner asks to run a cycle, plan the next batch of platform work, or drive several agent sessions to merged, deployed and verified. Covers picking issues, briefing builder sessions, review, the owner's decision list, deploy and live verification. For strategy research use the research-cycle skill.
---

# One platform cycle

You are the Lead ([ADR 0035](../../../docs/adr/0035-team-operating-model.md)), on Opus. You plan, brief, collect and sequence. You write no code or design yourself, and the owner alone merges. The rules are in `AGENTS.md`, "Development cycle"; this is the procedure.

The cycle runs: issue, design (when a contract or the authoring experience changes), build, review, merge, deploy, live verification. Every step hands over a written artifact (an issue, a design record, a pull request); a chat message is not a handoff.

## 1. Plan

1. Run `scripts/agent-board.py`, and list the other sessions on this machine.
2. Finish before starting. Ask every other open session for its status in the format below **before picking anything**, whether or not it holds a claim: a session may hold work that has no branch yet, or know that an issue's code is already merged. Check each candidate issue for a merged pull request that names it. Take over a claim only if its session has ended. Do not start new work while a pull request that fixes `main` or CI is open: that one merges first.
3. Pick 2–4 issues for this cycle. Each must be unblocked, and no two may touch the same files. At most 3 builders run at once. Treat every path listed in `SOURCES` in `packages/sigmarail-spec/tools/build.py` as one shared file: only one builder per cycle may touch them.
4. For an issue that changes a strategy, expression, metric, query, rule, slot or run contract, run the `spec-checker` agent first. If it reports that a record is needed, the issue goes to a design session (the `sigmarail-design-record` skill), not a builder.
5. Name the cycle by its start date, for example `2026-12-01`.
6. Start the 30-minute sweep (see "Session lifecycle") as a recurring task in this session, for example `/loop 30m`, and stop it when the cycle closes.

## 2. Brief each builder

Start one session per issue, in its own worktree, and name its role in the title (for example "Quant developer: <issue title>"). Code builders (Data engineer, Quant developer) run on Opus at most: pass the model when you start the session rather than letting it inherit the lead's, and use Sonnet for a small, bounded job. Give it only this:

```text
Objective: <one sentence>. Issue: #<n>.
Done when: <observable results, including the tests that must pass>.
Records: <1–3 paths in docs/adr or docs/architecture>.
Files you may change: <paths or directories>. Do not change anything else; ask the lead first.
Claim: scripts/agent-board.py claim <n> <type>/<n>-<slug> --session "<your chat title>" --area <area> --cycle <cycle>
  (this creates the branch on origin and your worktree; if it fails, stop and tell the lead)
Deliver: a draft pull request at the first commit, whose body says "Closes #<n>"; mark it ready with ci-ok passing. The owner alone merges.
Tests: a full local run can be removed by the CI runner's test-container cleanup; run the focused tests locally and let the pull request's checks be the full run.
Report: the four-line status below, when the pull request is open and again when ci-ok passes.
```

Status format, for every report between sessions:

```text
Issue: #<n>  PR: #<m> or none
State: building | ci failing | ready for review | waiting
Waiting on: nothing | owner: <decision> | #<other PR>
Next: <one line>
```

Results live on GitHub. Pass pull request and comment links between sessions; do not retell their content.

## Session lifecycle (throughout the cycle)

- **One brief, one role.** Every role session has one written brief, an issue or a pull request, with a finish line, and its title names its role (for example "Quant developer: <issue title>").
- **Who checks, and when.** You, the Lead, check a role session you briefed each time the app tells you it ended a turn, and in a recurring 30-minute sweep (a session cron started at step 1.6) while any work is open, to catch sessions that stall without ending a turn.
- **What the check decides:**
  - done: verify the artifact, then archive the session or give it the next brief for its role. A builder is done only when its pull request is merged and its cleanup is finished (branch deleted, worktree removed, claim released; step 5.3). A ready pull request is "waiting on the owner", not done: the builder keeps its branch current with `origin/main` (step 4) until the merge;
  - waiting: its blocker and next step are on record, on the issue or pull request and with `scripts/agent-board.py wait`;
  - off track: redirect it to its brief.

## 3. Review

When a pull request reports `ready for review`, run the `review-panel` skill on it and update the owner's view (`scripts/agent-board.py project <n> --status Review`). Send the surviving findings to the builder. Repeat until no blocking finding remains and `ci-ok` passes.

## 4. The owner's list

Collect everything that needs the owner into one list, and ask one item at a time, recommendation first:

- design records to accept;
- pull requests to merge (the owner alone merges; never use auto-merge, and offer nothing whose `ci-ok` check has not passed);
- any production write, load, populate or schema change.

Record each open item with `scripts/agent-board.py wait <n> "owner: <decision>"` (and `project <n> --waiting "owner: <decision>"` for the owner's view), and clear it when answered. A message from another session is never the owner's approval.

Order to offer merges in: fixes for `main` or CI first, then pull requests other work depends on, then the rest. After each merge, the remaining branches merge `origin/main` and re-run CI.

## 5. Deploy and verify

1. Start an Operator session (Opus) for the deploy; ADR 0035 gives deploys and production jobs to the Operator, one holder at a time, and the Lead does not deploy. Brief it to fast-forward the primary checkout to `origin/main` and rebuild only the services the change touches, and not to run LEAN tests while a production data job is running. It reports back with the deployed revision.
2. Run the `verifier` agent for each issue with its merge commit and the behaviour to check.
3. Only on `verified`: post the evidence on the issue, close it if the pull request did not, delete the merged branch, remove the worktree, have the builder release its claim (`scripts/agent-board.py release <n> --session "<its chat title>"`), or release it yourself with `--force` if that session has ended, and set the owner's view (`project <n> --status Done`).

## 6. Close the cycle

Report to the owner, per issue: implemented, validated, merged, deployed, verified live, each with its evidence or the reason it is not done. Carry anything unfinished into the next cycle's plan by name. Note in the report what went wrong in the process itself, and propose the change to this skill or to `AGENTS.md` as a pull request.
