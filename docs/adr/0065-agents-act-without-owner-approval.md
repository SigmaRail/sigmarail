# 0065. Agents act without waiting for the owner; the owner keeps live trading and direction

- **Status:** Proposed
- **Date:** 2026-12-05
- **Context doc:** `AGENTS.md`, "Development cycle"; the `cycle` and `research-cycle` skills; supersedes rule 3 of [0048](0048-merge-on-green-and-lead-acceptance.md) and rule 3 of [0063](0063-scope-gate.md)
- **Need:** owner request: PR #351, "Remove rules that make agents stop and ask the owner" (merged by the owner 2026-12-05), which changed the skills and `AGENTS.md` but left 0048 and 0063 saying the opposite
- **Cost:** none

## Decision

1. **Production data writes** (loads, populates, migrations, backfills, schema changes) are run by the Operator without a per-write approval. Before a write that rewrites existing data, the Operator snapshots every table it rewrites; every action is one line on the Operator issue (#121).
2. **Promotion to paper** is the Lead's, when a Risk sign-off (0036), stated costs, an evidence run and no standing Validator rejection (0037) are all on record.
3. **Records.** The Lead accepts a record when the `scope-critic` says `BUILD NOW` and the `spec-checker` finds no conflict, including records that add a production table, a backfill, a Studio surface or a top-level strategy document field.
4. **The owner still decides:**
   - promotion to live trading;
   - overriding a Validator rejection (0037 rule 4);
   - deleting stored price history, or resuming a job the owner paused;
   - pushback on the guidelines (0048 rule 2) and the project's direction.

   No session ends a turn waiting for the owner: it records what is held and why, and carries on.

Rule 3 of 0048 and rule 3 of 0063 are replaced by these rules. Their other rules stand.

## Why

Waiting on the owner stalled sessions for hours on approval prompts (2026-12-05: two builders idle on approvals, a merged worker fix undeployed). The owner removed those waits in #351. Snapshots and the #121 log keep production writes recoverable and auditable, so the owner's yes added delay, not safety. Live trading spends real money and stays with the owner.

## Consequences

- 0048 and 0063 are marked as refined by this record.
- The scope-critic no longer reports an owner decision (already removed in #351).
- Promotion to live still checks the owner; 0037's override stays a Studio action outside the MCP.
