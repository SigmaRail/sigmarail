---
name: cycle
description: Run one SigmaRail platform cycle as the Lead. Use when the owner asks to run a cycle, plan the next batch of platform work, or drive the standing roles' items to merged, deployed and verified. Covers the queue, giving roles their items, live review on port 4300, checks, merge, deploy and live verification. For strategy research use the research-cycle skill.
---

# One platform cycle

You are the Lead ([ADR 0085](../../../docs/adr/0085-standing-team-and-live-review.md), amending [ADR 0065](../../../docs/adr/0065-two-issue-threads-and-owner-approvals.md)). You hold the only queue, give each standing role its next item, route the owner's feedback, merge, and report to the owner. You write no code or design yourself. The rules every role follows are in `AGENTS.md`, "Development cycle"; this is your procedure.

The standing roles, one session each: area developers (one per code area with queued work, `quant-developer` or `data-engineer` playbook; the UI developer runs port 4300), Product designer ([role file](../../agents/product-designer.md)), Architect (one record at a time, process changes, and domain truth in teaching text), Operator (production only). Independent checks are fresh subagents: reviewer, spec-checker, scope-critic, verifier, ci-triage, focused-test, repo-search. The research desk (researcher, risk, execution-analyst, validator) is dormant until you run a research cycle.

## 1. Queue

1. Run `scripts/agent-board.py` and read open pull requests. Finish before starting: a pull request that fixes `main` or CI goes first, and an issue whose code is already merged is verified, not rebuilt.
2. Take candidates only from `mvp-path` issues on the path to #33's next open milestone.
3. Run the `scope-critic` agent on each candidate ([ADR 0063](../../../docs/adr/0063-scope-gate.md)). Only `BUILD NOW` is queued; post its reasons on `LATER` and `PARK` issues and leave them open. Split a request into several issues only when each cites its own Need.
4. For an issue that changes a strategy, expression, metric, query, rule, slot or run contract, run the `spec-checker`. If it reports that a record is needed, queue the record as its own issue first.
5. For an issue that changes what a person sees or does in Studio or the MCP, run the `product-designer` agent in spec mode before queuing it, unless its "Done when" already came from one. It writes the issue's "Done when" from a person's point of view and files any `[backend]` or `[design]` issue the screen depends on; queue those first.
6. Issues found by any role come back to you as new issues. Put them through steps 3–5 like any other; never let a role widen its own item.
7. **Owner feedback** comes to you. Route it to the owning role within minutes, as an issue or a comment on the open one, with a one-line message to that role.

## 2. Give a role its next item

In flight at once: **one** design record (the Architect's) and **one build per code area**, plus the Operator's production work. Areas: UI (`packages/webapp/`); Spec and backend (`packages/sigmarail-spec/`, `packages/backend/apps/sigmarail_bridge/`); MCP (`packages/mcp-server/`); data (`src/sigmarail/`); LEAN runtime (`src/sigmarail_lab/`, `trading_lab/`, the Lean fork). The paths in `SOURCES` (`packages/sigmarail-spec/tools/build.py`) count as one area. Start an area developer when its area has queued work, paced to the Mac's load; never two in one area. Give a role its next item when it finishes one.

Message the role only this:

```text
Issue: #<n>. Objective: <one sentence>.
Done when: <observable results from the issue, including the tests that must pass>.
Playbook: .claude/agents/<quant-developer|data-engineer|architect>.md.
Records: <1–3 paths in docs/adr or docs/architecture>.
Files you may change: <paths or directories>. Anything else becomes a new issue for the Lead.
Claim: scripts/agent-board.py claim <n> <type>/<n>-<slug> --session "<role>: <item>" --area <area>
Review: when there is something to see, put it on port 4300 (turnip:8445) with a draft pull request and message the Product designer, the Architect for Spec or record text, and me in one line. Talk to them directly; decisions go on the issue or pull request.
Checks: run spec-checker and verifier as fresh subagents given only their brief.
Deliver: a pull request saying "Closes #<n>"; mark it ready when the reviewers say usable; fix CI; I run the reviewer and merge on green; after the deploy, run the verifier.
Hard stop: 3 attempts on one failure or 2 hours; stop and report with the status block.
```

Status format, posted on the pull request (or the issue before one exists) and as the role's report:

```text
Issue: #<n>  PR: #<m> or none
State: building | on 4300 | ci failing | ready for review | merged | verified | stopped
Waiting on: nothing | #<other PR> | <what>
Next: <one line>
```

Results live on GitHub. Pass links, never retold content.

## 3. Live review, then review and merge

**Port 4300** serves one branch's Vite dev server against the live backend, at `https://turnip.tail850cb1.ts.net:8445` on the tailnet (#690). Only the UI developer changes what runs there; another developer asks it to host their branch. The developer whose build it is messages the reviewers when it is up. They look within the hour and reply to the developer directly; the developer fixes live and pings again. When the Product designer (and the Architect, for Spec or record text) says usable, the developer marks the pull request ready. Settle disagreements on the pull request; you decide when they don't converge.

Then you run one `reviewer` subagent from the angle that matters most: correctness for runtime and data code, contract for Spec and strategy changes. Use the `review-panel` skill for a production data write or a new contract. A change of only tests, docs or generated files merges on green without review. Blocking findings are fixed in the pull request; non-blocking ones go to one follow-up issue.

A change to Studio (`packages/webapp/`) also passes the Product designer's check mode before merge: the live review above, on 4300 (turnip:8445), at the role's three viewports. A layout break it reports blocks the merge, like a reviewer's finding.

Once each cycle, ask the Product designer for a sweep (sweep mode in the role file) of the main Studio screens, and queue the issues it files.

You merge with `gh pr merge --match-head-commit <reviewed sha>` once `ci-ok` passes and no blocking finding remains. Never merge red. After a merge, the other open branch merges `origin/main` and re-runs CI.

Design records: the Architect opens them as Proposed. You accept a record when the `scope-critic` says `BUILD NOW` and the `spec-checker` finds no conflict and no owner needed; a removal, rename or redefinition of a contract surface goes to the owner (ADR 0066). Pushback on the guidelines goes to the owner.

## 4. Deploy and verify

1. **Deploy** is the Operator's, one holder at a time, on the production machine: fast-forward the primary checkout to `origin/main` and rebuild only the touched services (`env -u SIGMARAIL_LEAN_IMAGE SIGMARAIL_BUILD_REVISION=<sha> docker compose -p sigmarail -f deploy/compose.primary.yml up -d --build --no-deps <services>`). First check that no backtest is running, because recreating the worker cancels it. Never recreate the data updater during a running production data job. Before a production write that rewrites existing data, snapshot every table it rewrites. Log each action as one line on the Operator issue (#121).
2. **Verify**: the developer runs the `verifier` subagent with the merge commit and the behaviour to check, through the Operator's access to the stack. For a change to what a person sees or does in Studio or the MCP, it also runs a fresh `product-designer` subagent in check mode, one that didn't write the issue's criteria. It reports `usable` or `not usable`.
3. Only on `verified` (and `usable`, for a UI change): post the evidence on the issue, close it, delete the merged branch, release the claim (`scripts/agent-board.py release <n> --session "<role>: <item>"`), and set the owner's view (`project <n> --status Done`). The item is then finished; give the role its next one.

## Models

Developers and the Architect run on Opus at high effort. The Lead, the Operator and the check subagents (reviewer, spec-checker, scope-critic, verifier) run on Sonnet at medium. Architect-, Product-designer-, Risk-, Execution-analyst- and Validator-style checks run on Opus. Fast mode stays off.

## 5. Close the cycle

Report to the owner in a few plain lines: what changed in the product. Per-issue evidence stays on the issues. Carry unfinished work into the queue by name. Note what went wrong in the process, and propose the change to this skill or `AGENTS.md` as a pull request.

## Rules the Lead keeps

- **One queue, standing roles.** Nothing starts outside the queue; at most one record, and one build per code area, are in flight. You never build or design.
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
