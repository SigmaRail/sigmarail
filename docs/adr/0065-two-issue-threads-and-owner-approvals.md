# 0065. At most two issue threads, each owning one issue end to end; agents don't wait on the owner

- **Status:** Accepted (2026-12-05, #352), by the owner; rule 8 refined by [0066](0066-contract-changes-and-principles.md) (removals, renames and redefinitions of a contract surface need the owner); rules 2 and 4 superseded by [0085](0085-standing-team-and-live-review.md) (standing roles, one record and one goal in flight, live review on port 4300)
- **Date:** 2026-12-05
- **Refined by:** [0149](0149-paper-without-sign-off.md) (2026-12-27, #1543, the owner): rule 8: promotion to paper needs no Risk sign-off. The other conditions stay.
- **Refined by:** [#1636](https://github.com/SigmaRail/sigmarail/issues/1636) (2026-12-28, the owner): rules 1 and 2: a record is not queued or merged ahead of its build. The approvals in rule 8 stay.
- **Context doc:** [`working-rules.md`](../architecture/working-rules.md), "Development cycle" (moved from `AGENTS.md`, #1061); the `cycle` and `research-cycle` skills. Refines [0035](0035-team-operating-model.md); supersedes rule 3 of [0048](0048-merge-on-green-and-lead-acceptance.md) and rule 3 of [0063](0063-scope-gate.md)
- **Need:** owner requests: PR #351, "Remove rules that make agents stop and ask the owner" (merged 2026-12-05), and the owner's approval of the two-thread model on 2026-12-05 ("Ok I want you to implement that"), after nine role sessions and five concurrent sessions drifted from scope
- **Cost:** none

## Decision

1. **One queue.** The Lead holds the only queue and fills it from `mvp-path` issues on the path to #33's next open milestone. It runs the `scope-critic` and `spec-checker` before an issue starts. No other session starts work or opens a design record on its own.
2. **At most two issue threads.** Each owns one issue end to end: record (when the Lead queued one), build, pull request, fixes, merge on green, deploy request and verification. A third starts only when one finishes.
3. **The issue is the contract.** It has written done criteria. Anything found outside them becomes a new issue for the Lead, not extra work.
4. **Role files are playbooks.** A thread follows the `.claude/agents/` file for the step it is on (architect, quant-developer, data-engineer, researcher). Roles are no longer separate sessions.
5. **Checks are fresh subagents.** The scope-critic, spec-checker, reviewer, verifier, Risk, Execution analyst and Validator run as new subagents with only their brief, never as the thread whose work they check (0035 rule 2 holds).
6. **The Operator stays separate:** one thread on the production machine, one holder at a time, for deploys and production jobs. It does not count toward rule 2.
7. **Hard stop.** At 3 attempts on one failure or 2 hours, a thread stops and reports instead of improvising.
8. **No one waits on the owner.**
   - Production data writes run after the Operator snapshots every table they rewrite, logged one line per action on #121.
   - The Lead promotes to paper when a Risk sign-off (0036), stated costs, an evidence run and the Validator's standing `accept` (0037, amended 2026-12-11 by the owner; before that, only no standing rejection), or an owner override of a rejection, are on record, and accepts any record that passes the critic and the spec-checker.
   - The owner still decides live trading, Validator overrides (0037 rule 4), deleting stored price history, resuming a job the owner paused, and pushback on the guidelines or direction.

## Why

Nine role sessions, up to five at once, plus a 2-hourly sweep produced scope drift and sessions stalled on approval prompts (2026-12-05: two builders idle on approvals, a merged worker fix undeployed). Fewer threads with one owner per issue keep each change small and finished. Fresh subagents keep checks independent without a standing session per role. Snapshots and the #121 log keep production writes recoverable, so a per-write yes added delay, not safety.

## Consequences

- 0035's role table becomes a list of playbooks and checks; 0048 rule 3 and 0063 rule 3 are replaced by rule 8.
- `AGENTS.md` and the `cycle` and `research-cycle` skills describe this model; the scheduled Lead sweep and the per-role session folders are retired.
