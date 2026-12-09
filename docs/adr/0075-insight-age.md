# 0075. Rules read how many sessions ago the candidate's insight was set: `cand.sessions_since_insight`

- **Status:** Accepted (2026-12-08, #652), by the Lead (ADR 0065 rule 8)
- **Date:** 2026-12-08
- **Refined by:** [0096](0096-decide-and-trade-at-the-close.md) (2026-12-09, #816): sessions count the same under `at_close`, one per decision, so `cand.sessions_since_insight` and an insight's life are unchanged (0096 rule 3).
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), section 4.2 (the `cand` namespace). Adds a state field, as [0012](0012-strategy-state.md) requires. Builds on [0040](0040-named-setups.md) rule 2 (a new insight replaces a live one) and [0058](0058-entry-values.md) rule 7 (`pos.sessions_since_entry`). Issue #643.
- **Need:** #33 M3, the all-slots MVP (#267): its Portfolio entry gate P4 reads "enter only a fresh breakout". Today that holds only because its Alpha insight period is 1 session (A2). An insight with `period_days` N keeps a name a candidate for N sessions (`src/sigmarail_lab/v3/runtime.py:299-309`), so any longer period, for example one M3's parameter sweep tries, lets a slot freed later buy a breakout well past its pivot, and no rule can say "fresh" because `cand` has no age (quant review of the slots, 2026-12-08). For the MVP as written the field always reads 0.
- **Cost:** none stored; one Spec field, one integer kept with each live insight, one runtime test

## Decision

1. **New field `cand.sessions_since_insight`, a number.** It counts the decisions since the one whose Alpha slot set the candidate's live insight. On that decision it is 0, so a Portfolio rule in the same decision reads 0; it is at most N − 1 while the insight lives. It is unknown when the symbol has no live insight, like the other `cand` fields (0003).
2. **A replaced insight starts again at 0.** Whenever an Alpha rule matches, its insight replaces the live one (0040 rule 2), and so does its age. The runtime doesn't guess which matches are "the same signal". An author who wants the age of the first signal writes the Alpha condition as an event that matches once, for example a crossover with `lag` (0039), so the insight isn't refreshed while the condition stays true.
3. **A fact, not a default.** Nothing reads it unless a rule does. The stale-breakout guard is the author's rule, for example a Portfolio entry condition `cand.sessions_since_insight <= param.max_signal_age`. No document gains a default and no run changes.
4. **Live and traces.** The age is kept with the live insight, which the runtime's state snapshot already persists for live deployments (0012), and appears in the Portfolio trace's values like the other `cand` fields (0014).

## Why

`period_days` says how long a signal stays actionable, but not where in that window a candidate is; a rule can't tell a breakout from today from one four sessions old. A fact lets each strategy choose its own cut-off, as 0045 and 0042 leave choices to rules (principle 3). Rejected alternatives:
- **Shortening `period_days`:** it ends the insight, so a holding's Portfolio rules lose `cand` too (for example a pyramid add that reads `cand.setup`, 0044), and Portfolio can't weigh age against rank or free slots.
- **A runtime cap on insight age:** a default that chooses for the author (principle 4).
- **Counting from the first of a run of matches:** the runtime would need to decide what counts as the same signal; the author already decides that in the Alpha condition.
- **A history node in the Universe query:** the query has no insight state (0058's reason too).

The name follows `pos.sessions_since_entry`, and says what it counts: an insight, not a pattern.

## Consequences

- Spec: one `FieldSpec("cand", "sessions_since_insight", "number")`, generated schemas and the authoring guide; the LEAN subset is regenerated.
- Runtime: `_Insight` records the session it was set, with a default so snapshots saved before this field still restore (`restore` builds `_Insight(**i)`); `_cand_ns` is given the current session and returns the difference. A restored insight with no recorded session has an unknown age.
- Tests: a synthetic run reads 0 on the emitting decision, counts up while the insight lives, resets when Alpha matches again, and is unknown without an insight.
