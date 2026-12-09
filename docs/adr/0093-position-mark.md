# 0093. Risk can mark a position for a number of sessions

- **Status:** Accepted (2026-12-09), by the Lead (ADR 0065 rule 8): additions only, scope-critic and spec-checker clean once the `pause_entries` sessions form was split out, reviewed by the Risk reviewer on #761.
- **Date:** 2026-12-09
- **Refined by:** [0096](0096-decide-and-trade-at-the-close.md) (2026-12-09, #816): sessions count the same under `at_close`, one per decision (`set_mark`, `cooldown`, `days_held`, `sessions_since_entry`); an entry filled at D's close has its entry session at D (0096 rule 3).
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), sections 4.2 (namespaces) and 4.6 (slots). Adds a state field, as [0012](0012-strategy-state.md) requires, and one Risk action. Follows `cooldown`'s session count (`state.py`) and [0033](0033-market-regime-and-drawdown-pause.md)'s no-extension rule for `pause_entries`.
- **Need:** #33 M3, through the Risk rule design pass the Lead queued for the all-slots MVP (#761, step 2 gap rank 5). The 8-week hold (Risk C4) can't be written today: a stock up 20% within 15 sessions of its breakout is held for 8 weeks, and the profit-taking rule (C3) is suppressed meanwhile. That needs memory of a condition met once, with a deadline. The 8-week hold isn't one of #267's MVP rules (R1–R7), so this makes a method decision expressible rather than unblocking the MVP itself.
- **Cost:** none stored in the warehouse. The state book keeps one number per open position, persisted with live state (0012). One action and one `pos` field, with Spec text (0082), and focused runtime tests.

## Decision

1. **A Risk action `set_mark` with `sessions`.** It marks the position for that many sessions, counting this decision, as `cooldown` counts (`state.py`). A fraction is cut to a whole number; a result below 1 marks nothing.
   - **One mark per position, with no name.** A mark already in force is not extended or shortened, as `pause_entries` isn't (0033). To restart it, a rule waits for it to end.
   - The action isn't terminal, and it changes no target or order. Nothing reads the mark unless a rule does.
   - **When it is readable:** like `cooldown` and `pause_entries`, the mark is applied after the Risk pass that set it (`runtime.py`, `_run_risk`). Rules in that pass don't see it, since a pass evaluates every rule on the same values. A later pass, which runs only when a `set_stop` changed the stop, re-runs the rules not yet matched, and they do see it. Portfolio sees it from the next decision.
2. **`pos.mark_sessions_left`:** the sessions left in the mark, counting the current decision. It is 0 when no mark is in force, and it is read wherever `pos` is read. A full close clears it (0012 resets). Splits don't change it. An adopted or legacy position reads 0.
3. **"Sessions" means the runtime's session counter** (`StateBook.session`), which advances once per new data date: the same unit as `cooldown`, `pos.days_held`, `pos.sessions_since_entry` and an insight's life (#749). The field and action text say so.
4. **Live** (0012). The mark's end session per position is a new stored state field beside `paused_until` (`state_store.py`), persisted and restored on restart.

## Why

The 8-week rule is the clearest case of a decision that depends on what happened earlier in the trade, not on today's facts. "Up 20% within 15 sessions" stops being true after session 15, but the hold it triggers lasts 40. With the mark it is two rules:
- `pos.days_held <= 15 and pos.return >= 0.20` → `set_mark` with `sessions: 40 − pos.days_held`, `once: position`. `pos.days_held` counts sessions from the first entry, so an add doesn't restart it, as it would `pos.sessions_since_entry`.
- The profit-taking rule adds `pos.mark_sessions_left = 0 and not (pos.days_held <= 15 and pos.return >= 0.20)` to its condition, repeating the mark's trigger. The second term covers the decision the mark is set on, when the mark isn't yet readable to rules in the same pass. It is exact at any profit level, so an earlier profit-take (+15%, or 2R) still runs within the first 15 sessions. When profit-taking starts at +20% or more, it reduces to `pos.days_held > 15`. The stop and protective-exit rules don't read the mark, so they still apply.

Rejected alternatives:
- **A fact such as "the highest return within the first 15 sessions":** the Risk reviewer found that it needs a parameterised operator or a method-specific field (#761 step 3). The mark is general: "remember that X happened, for N sessions".
- **Named marks:** no decision on #761 or #773 needs two at once. One unnamed mark keeps the state to one number. Names can be added later without changing this one.
- **Overloading `cooldown`:** it belongs to the symbol, and Portfolio reads it to block re-entry. A held position's mark would then also block a later re-entry.
- **Reading `once` marks:** `once` records that a rule fired, with no end. Exposing it would make rule ids part of the data contract.
- **A sessions form for `pause_entries` (#760), in the same record:** no decision on #761 needs it, since E2 and E4 are writable with calendar days. #760 is closed by teaching both units plainly, and reopens if a decision needs sessions.

## Consequences

- **Spec:** the `set_mark` action (Risk only), the `pos.mark_sessions_left` field (unit `sessions`). Each has text (0082). Generated schemas and the LEAN subset are regenerated.
- **Runtime:** the state book stores the mark's end session per position. Focused tests:
  - a mark set in one pass, unseen by that pass, seen by a later pass and by the next decision;
  - a mark not extended while in force;
  - a mark cleared on close.
- **Teaching:** the Risk profile (0090) adds the mark as a capability, with the 8-week rule as its example, including the profit-taking rule's guard that repeats the mark's trigger. The mark gates only the rules that read it; stops and protective exits still run.
- **Unchanged:** `cooldown`, `pause_entries`, and `once`.
