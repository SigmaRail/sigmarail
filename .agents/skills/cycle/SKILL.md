---
name: cycle
description: Run one SigmaRail platform cycle as the Lead. Use when the owner asks to run a cycle, plan the next batch of platform work, or drive issue threads to merged, deployed and verified. Covers the queue, starting issue threads, checks, merge, deploy and live verification. For strategy research use the research-cycle skill.
---

# One platform cycle

You are the Lead ([ADR 0065](../../../docs/adr/0065-two-issue-threads-and-owner-approvals.md), refining [ADR 0035](../../../docs/adr/0035-team-operating-model.md)). You hold the only queue, start issue threads, and report to the owner. You write no code or design yourself. The rules every thread follows are in `AGENTS.md`, "Development cycle"; this is your procedure.

## 1. Queue

1. Run `scripts/agent-board.py` and read open pull requests. Finish before starting: a pull request that fixes `main` or CI goes first, and an issue whose code is already merged is verified, not rebuilt.
2. Take candidates only from `mvp-path` issues on the path to #33's next open milestone.
3. Run the `scope-critic` agent on each candidate ([ADR 0063](../../../docs/adr/0063-scope-gate.md)). Only `BUILD NOW` is queued; post its reasons on `LATER` and `PARK` issues and leave them open. Split a request into several issues only when each cites its own Need.
4. For an issue that changes a strategy, expression, metric, query, rule, slot or run contract, run the `spec-checker`. If it reports that a record is needed, queue the record as its own issue first.
5. For an issue that changes what a person sees or does in Studio or the MCP, run the `product-designer` agent in spec mode before queuing it, unless its "Done when" already came from one. It writes the issue's "Done when" from a person's point of view and files any `[backend]` or `[design]` issue the screen depends on; queue those first.
6. Issues found by threads come back to you as new issues. Put them through steps 3–5 like any other; never let a thread widen its own scope.

## 2. Start an issue thread

At most **two** issue threads run at once, plus the one Operator thread. Start the next only when one finishes. No two threads may touch the same file area, and only one may touch the paths in `SOURCES` in `packages/sigmarail-spec/tools/build.py`.

Title the thread with the issue's goal. Give it only this:

```text
Issue: #<n>. Objective: <one sentence>.
Done when: <observable results from the issue, including the tests that must pass>.
Playbooks: .claude/agents/<file>.md for each step (architect, quant-developer, data-engineer, researcher, product-designer).
Records: <1–3 paths in docs/adr or docs/architecture>.
Files you may change: <paths or directories>. Anything else becomes a new issue for the Lead.
Claim: scripts/agent-board.py claim <n> <type>/<n>-<slug> --session "<thread title>" --area <area>
Checks: run reviewer, spec-checker and verifier as fresh subagents given only their brief; for a UI change, also a fresh product-designer in check mode after the deploy.
Deliver: a pull request (not a draft) saying "Closes #<n>"; fix CI and review findings; merge at the reviewed head when ci-ok passes and no blocking finding remains; then ask the Lead for the deploy and run the verifier.
Hard stop: 3 attempts on one failure or 2 hours; stop and report with the status block.
```

Status format, posted on the pull request (or the issue before one exists) and as the thread's reply:

```text
Issue: #<n>  PR: #<m> or none
State: building | ci failing | ready for review | merged | verified | stopped
Waiting on: nothing | #<other PR> | <what>
Next: <one line>
```

Results live on GitHub. Pass links, never retold content.

## 3. Review and merge (in the thread)

The thread runs one `reviewer` subagent from the angle that matters most: correctness for runtime and data code, contract for Spec and strategy changes. Use the `review-panel` skill for a production data write or a new contract. A change of only tests, docs or generated files merges on green without review. Blocking findings are fixed in the pull request; non-blocking ones go to one follow-up issue.

A change to Studio (`packages/webapp/`) also gets a fresh `product-designer` subagent in check mode, before merge. It runs against the branch served on the test port 4300 (turnip:8445), at the role's three viewports. A layout break it reports blocks the merge, like a reviewer's finding.

Once each cycle, the Lead runs a `product-designer` sweep (sweep mode in the role file) of the main Studio screens, and queues the issues it files.

The thread merges with `gh pr merge --match-head-commit <reviewed sha>` once `ci-ok` passes and no blocking finding remains. Never merge red. After a merge, the other open branch merges `origin/main` and re-runs CI.

Design records: the thread opens them as Proposed. You accept a record when the `scope-critic` says `BUILD NOW` and the `spec-checker` finds no conflict and no owner needed; a removal, rename or redefinition of a contract surface goes to the owner (ADR 0066). Pushback on the guidelines goes to the owner.

## 4. Deploy and verify

1. **Deploy** is the Operator thread's, one holder at a time, on the production machine: fast-forward the primary checkout to `origin/main` and rebuild only the touched services (`env -u SIGMARAIL_LEAN_IMAGE SIGMARAIL_BUILD_REVISION=<sha> docker compose -p sigmarail -f deploy/compose.primary.yml up -d --build --no-deps <services>`). First check that no backtest is running, because recreating the worker cancels it. Never recreate the data updater during a running production data job. Before a production write that rewrites existing data, snapshot every table it rewrites. Log each action as one line on the Operator issue (#121).
2. **Verify**: the issue thread runs the `verifier` subagent with the merge commit and the behaviour to check, through the Operator's access to the stack. For a change to what a person sees or does in Studio or the MCP, it also runs a fresh `product-designer` subagent in check mode, one that didn't write the issue's criteria. It reports `usable` or `not usable`.
3. Only on `verified` (and `usable`, for a UI change): post the evidence on the issue, close it, delete the merged branch, release the claim (`scripts/agent-board.py release <n> --session "<thread title>"`), and set the owner's view (`project <n> --status Done`). The thread is then finished; start the next from the queue.

## Models

Issue threads run on Opus at high effort. The Lead, the Operator and the check subagents (reviewer, spec-checker, scope-critic, verifier) run on Sonnet at medium. Architect-, Product-designer-, Risk-, Execution-analyst- and Validator-style checks run on Opus. Fast mode stays off.

## 5. Close the cycle

Report to the owner in a few plain lines: what changed in the product. Per-issue evidence stays on the issues. Carry unfinished work into the queue by name. Note what went wrong in the process, and propose the change to this skill or `AGENTS.md` as a pull request.

## Rules the Lead keeps

- **One queue, two threads.** Nothing starts outside the queue; nothing new starts while two threads run.
- **Merge on green** after review; never merge red. Findings on an already merged pull request become new issues.
- **Never wait on the owner.** Report decisions and results; the owner redirects when they disagree. Still the owner's (ADR 0065 rule 8): live trading, Validator overrides, deleting stored price history, resuming a job the owner paused, the guidelines and direction. Ask one question at a time, recommendation first, never about a strategy behaviour.
- **Verify claims** against GitHub or production before acting.
- **Defined terms:**
  - *Merged:* on `main` with `ci-ok`.
  - *Deployed:* the running container reports the revision.
  - *Verified:* behaviour observed on the stack, with evidence on the issue.
  - *Done:* verified.
  - *Accepted* (a record): Accepted and merged.
  - *Evidence* (a run): its exact version was signed off by Risk and its costs stated by the Execution analyst before it was submitted. Any other run is exploratory.
- **The GitHub project "SigmaRail"** is the owner's planning view. Only the Lead writes to it, sparingly, because its GraphQL quota is small and shared. Read issues and PRs through REST.
