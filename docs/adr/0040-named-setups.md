# 0040. Alpha insights name their setup; Portfolio and Risk act on it

- **Status:** Accepted (2026-12-01, #144)
- **Date:** 2026-12-01
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), sections 4.5 and 4.6. Refines 0005 (the insight effect) and 0012 (`pos` fields). Audit #142, row 2.

## Decision

1. **An insight names its setup.** The `insight` action gains `setup`, a name matching the rule ID pattern. When it is left out, the setup is the Alpha rule's `id`. Several rules may share one setup name, for example two variants of a breakout.
2. **One insight per symbol per decision.** In Alpha, `insight` becomes terminal: the first matching rule in priority order (then document order) sets the symbol's insight, and later rules don't run for that symbol. The trace records which rule won. Authors order setups by preference. A new insight still replaces a live one from an earlier decision.
3. **Portfolio reads `cand.setup`.** Rules can size or skip by setup, for example `target_weight` from `param.risk_pct ÷ param.stop_pct_pullback` when `cand.setup = "pullback"` (0034).
4. **Positions remember their setup.** `pos.entry_setup` is the setup of the candidate whose entry opened the position. Adds don't change it, and a full close clears it (0012 resets). Risk and Portfolio rules read it, for example for a wider stop on a breakout than on a pullback. Live deployments persist it with the other derived state (0012).
5. **Names are checked.** Comparing `cand.setup` or `pos.entry_setup` with a name that no `insight` action in the document produces is a diagnostic (0027).
6. **Results are broken down by setup.** The trace and the backtest report group trades by `pos.entry_setup`.

## Why

The owner asked how different conditions in different rules can lead to different handling. Alpha rules can already encode several setups, but nothing downstream knows which one fired. When two match the same symbol, the runtime keeps whichever insight came last (`runtime.py`), so the order effect is accidental. Legacy strategies listed several entry triggers (`pivot_breakout`, `vcp_complete`, `pullback_to_sma`, `ema_cross`) and treated them differently. Rejected alternatives:
- one Alpha slot per setup, which breaks the five fixed slots;
- encoding the setup in `confidence`, which hides it;
- the highest confidence wins, which makes the choice depend on numbers instead of an order the author can see.

## Consequences

- Spec: `InsightAction.setup`, the new state fields and terminal `insight` in Alpha. Runtime: insight storage and `pos` state. Generated schemas and Studio rule cards show the setup.
- Existing documents keep working: their setup is the rule ID. Two matching Alpha rules now keep the higher-priority insight instead of the last one, so a re-run can differ. The trace says when this happens.
- Telling a pyramid add from a new entry (audit row 9) uses `cand.setup`.
