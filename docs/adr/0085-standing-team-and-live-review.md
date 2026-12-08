# 0085. A standing team, one agent per role, reviews work live on port 4300

- **Status:** Accepted (2026-12-08, #696), on the owner's request (#695), after a fresh spec-checker passed
- **Amended:** 2026-12-08 (#705), rules 1, 3, 4 and 7: developers share one goal branch, worktree and pull request. The owner's decision, relayed by the Lead on #705: developers "should all be working on the same branch addressing one issue together or a group of issues together to achieve a single PR"
- **Date:** 2026-12-08
- **Context doc:** `AGENTS.md`, "Development cycle"; the `cycle` skill. Supersedes rules 2 and 4 of [0065](0065-two-issue-threads-and-owner-approvals.md); its other rules hold. Refines [0035](0035-team-operating-model.md): roles are standing sessions again
- **Need:** owner request, 2026-12-08 (#695): "a few agents, one in each role, hand work back and forth, bring it up live on 4300 so the others review it on the spot and give the developer feedback; more communication between each other"; and the owner's correction the same day, relayed by the Lead on #695: four standing roles plus the Lead, refined to one developer per code area, with only the UI developer changing what runs on 4300
- **Cost:** none; documents only

## Decision

1. **Standing roles, not a session per issue.** The Lead gives each role its next item from the one queue (0065 rule 1). In flight at once: one design record and one goal (rule 7). Who covers what:

   | Kind | Who | Duty |
   |---|---|---|
   | Standing role (one session each) | Lead | queue, routing, the goal's branch, worktree and pull request, push and merge; never builds or designs |
   | | Area developer, one per code area with queued work | that area's code, by the `quant-developer` or `data-engineer` playbook; never two in one area |
   | | Product designer | UI quality; reviews on 4300 |
   | | Architect | one record at a time, process changes, and domain truth: teaching text says what the runtime really does, checked with a `lean-quant-expert` subagent when in doubt |
   | | Operator | production only |
   | Fresh subagent, for independent checks | reviewer, spec-checker, scope-critic, verifier, ci-triage, focused-test, repo-search | one brief each, never the author's context |
   | Research desk, dormant until a research cycle | researcher, risk, execution-analyst, validator | per the `research-cycle` skill |
2. **One developer per code area.** Areas: UI (`packages/webapp/`); Spec and backend (`packages/sigmarail-spec/`, `packages/backend/apps/sigmarail_bridge/`); MCP (`packages/mcp-server/`); data (`src/sigmarail/`); LEAN runtime (`src/sigmarail_lab/`, `trading_lab/`, the Lean fork). The paths in `SOURCES` (`packages/sigmarail-spec/tools/build.py`) count as one area. The Lead starts an area developer when that area's queue has work, paced to the Mac's load; it stays standing while the area has work. Several work on one goal at once, each only in its own area.
3. **Port 4300 is the live review slot** (#690): the goal worktree's Vite dev server against the live backend, served on the tailnet at turnip:8445, so reviewers see every developer's change live. The Lead owns it through the goal worktree; the UI developer may run the dev server.
4. **Review on the spot.** When a change has something to see on 4300, the developer messages the reviewers directly: the Product designer always, the Architect for Spec or record text, the Lead in one line. Reviewers look within the hour and reply to the developer, who fixes live and pings again. The goal's pull request carries one sign-off checklist: the designer's usable, the Architect's record and domain truth, the reviewer subagent, and `ci-ok`.
5. **Everyone talks to everyone directly** about the item at hand, the designer and Architect closely, in short messages with links. Decisions go on the issue or pull request, never only in a message.
6. **Owner feedback goes to the Lead,** who routes it to the owning role within minutes. The Lead never builds or designs.
7. **One goal at a time, one branch, one pull request.**
   - The Lead picks the goal: one issue, or a group of issues that lands as a single pull request. It claims the goal's first issue with `scripts/agent-board.py`, which creates the goal branch and the shared worktree `~/FinanceProjects/.worktrees/sigmarail-<goal branch>`. At its first push it opens the draft pull request listing every issue in the goal.
   - Every developer on the goal works in that folder, only in its own area's files (rule 2). Developers commit only their own paths (`git commit -- <their files>`, never `git add -A` or `git commit -a`), and never push, merge or touch the pull request.
   - The Lead pushes at each review checkpoint and when CI is needed. With every sign-off in (rule 4), it squash-merges with a clean message; then the deploy, the `verifier` subagent and the designer's live check follow. Then the Lead picks the next goal.
   - A design record stays its own pull request, unless the Lead puts it in the goal.

## Why

Up to 15 sessions, one per issue or record, worked without talking to each other, so layout and teaching problems surfaced only when the owner opened Studio on an iPad. Standing roles keep context between items, and a live review on the build under test catches what a diff review cannot see, before merge. Checks stay independent: the designer and Architect review work they did not build, and the reviewer, spec-checker and verifier still run as fresh subagents (0065 rule 5). The check after the deploy is still a fresh `product-designer` subagent that did not write the issue's criteria.

## Consequences

- `AGENTS.md`, the `cycle` skill and the developer and Architect playbooks describe this; the rule "message no other session" is gone.
- The Lead, not a developer, owns the goal's pull request: it pushes, merges and runs the verifier after the deploy.
- Records still pass the scope-critic and spec-checker before the Lead accepts them (0065 rule 8, 0066).
