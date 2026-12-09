# 0093. Risk can mark a position for a number of sessions, and pause entries in sessions

- **Status:** Proposed
- **Date:** 2026-12-09
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), sections 4.2 (namespaces) and 4.6 (slots). Adds a state field, as [0012](0012-strategy-state.md) requires, and one Risk action. Extends [0033](0033-market-regime-and-drawdown-pause.md) rule 3 (`pause_entries`) with a second unit. Follows `cooldown`'s session count (`state.py`).
- **Need:** #33 M3, the all-slots MVP (#267), through the Risk rule design pass (#761, step 2 gap rank 5).
  - **The 8-week hold (Risk C4)** can't be written today. A stock up 20% within 15 sessions of its breakout is held for 8 weeks, and the profit-taking rule (C3) is suppressed meanwhile. That needs memory of a condition met once, with a deadline.
  - **Limit #760:** `pause_entries` counts calendar days while `cooldown` counts sessions, so "10" means two lengths. The Lead placed it here because both are timers.
- **Cost:** none stored in the warehouse. The state book keeps one number per open position, persisted with live state (0012). One action, one `pos` field and one optional action input, with Spec text (0082), and focused runtime tests.

## Decision

1. **A Risk action `mark` with `sessions`.** It marks the position for that many sessions, counting this decision, as `cooldown` counts (`state.py`). A fraction is cut to a whole number; a result below 1 marks nothing.
   - **One mark per position, with no name.** A mark already in force is not extended or shortened, as `pause_entries` isn't (0033). To restart it, a rule waits for it to end.
   - The action isn't terminal, and it changes no target or order. Nothing reads the mark unless a rule does.
   - The mark becomes readable at the next decision, as a `cooldown` does: Portfolio has already run, and the Risk rules of this decision read the values they started with.
2. **`pos.mark_sessions_left`:** the sessions left in the mark, counting the current decision. It is 0 when no mark is in force, and it is read wherever `pos` is read. A full close clears it (0012 resets). Splits don't change it. An adopted or legacy position reads 0.
3. **`pause_entries` takes `days` or `sessions`, exactly one.** `days` is unchanged (0033 rule 3). With `sessions`, the pause lasts that many decisions, counting this one, as `cooldown` and `mark` count. Everything else in 0033 rule 3 applies to both forms: entries dropped, exits still run, no extension while paused, and the peak restarting when the pause ends. A document with both or neither is invalid (`pause_units`). Existing documents keep their meaning and hash.
4. **"Sessions" means decided data dates,** the runtime's session counter (`StateBook.session`), the same unit as `cooldown`, `pos.sessions_since_entry` and an insight's life (#749). The field and action text say so.
5. **Live** (0012). The mark's end and the pause's end are persisted and restored on restart.

## Why

The 8-week rule is the clearest case of a decision that depends on what happened earlier in the trade, not on today's facts. "Up 20% within 15 sessions" stops being true after session 15, but the hold it triggers lasts 40. With the mark it is two rules:
- `pos.sessions_since_entry <= 15 and pos.return >= 0.20` → `mark` with `sessions: 40 − pos.sessions_since_entry`, `once: position`.
- The profit-taking rule adds `pos.mark_sessions_left = 0` to its condition. The stop rules don't, so the stop still applies.

Rejected alternatives:
- **A fact such as "the highest return within the first 15 sessions":** the Risk reviewer found that it needs a parameterised operator or a method-specific field (#761 step 3). The mark is general: "remember that X happened, for N sessions".
- **Named marks:** no decision on #761 or #773 needs two at once. One unnamed mark keeps the state to one number. Names can be added later without changing this one.
- **Overloading `cooldown`:** it belongs to the symbol, and Portfolio reads it to block re-entry. A held position's mark would then also block a later re-entry.
- **Reading `once` marks:** `once` records that a rule fired, with no end. Exposing it would make rule ids part of the data contract.
- **Changing `pause_entries` to sessions:** that redefines 0033 and the four legacy ports that depend on 20 calendar days. A second unit beside it is an addition.

## Consequences

- **Spec:** the `mark` action (Risk only), the `pos.mark_sessions_left` field (unit `sessions`), and `pause_entries.sessions` with the `pause_units` check. Each has text (0082). Generated schemas and the LEAN subset are regenerated.
- **Runtime:** the state book stores the mark's end session per position, and the pause's end as a session when the sessions form is used. Focused tests:
  - a mark set and read at the next decision;
  - a mark not extended while in force;
  - a mark cleared on close;
  - a pause in sessions ending after n decisions, with the peak restarting.
- **Teaching:** the Risk profile (0090) adds the mark as a capability, with the 8-week rule as its example. Limit #760 closes when this is built: both timers can count sessions.
- **Unchanged:** `cooldown`, the days form of `pause_entries`, and `once`.
