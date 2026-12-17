# 0060. Stored technical folds share one seeding rule, and facts are dated when they are known

- **Status:** Accepted (2026-12-04, #294); partly deferred by 0064; rule 1 amended for EMAs by [0124](0124-ema-state-tables.md) (Proposed)
- **Date:** 2026-12-04
- **Refined by:** [0096](0096-decide-and-trade-at-the-close.md) (2026-12-09, #816): "periods completed through D−1" means completed through the data date. Under `at_close` the data date is the decision session, so a Friday decision sees its own week as completed (0096 rule 3).
- **Context doc:** [technical-facts.md](../architecture/technical-facts.md) sections 2–3. Extends [0057](0057-stored-ema50d.md) (one recursive transform, seeded refresh) to the `fold` class of [0059](0059-technical-fact-tables.md); keeps [0022](0022-structure-bands-and-extension.md)'s completed-week rule and [0047](0047-pit-classification.md)'s point-in-time rule. Issue #285.

## Context

About half the stored facts in 0059 are folds: values that depend on every earlier session (seeded averages, on/off states, open level lists, the base machine). Folds go wrong in three ways that tests don't easily catch:
- **Silent disagreement:** two folds seeded differently give different values for their first few hundred sessions, and nothing errors.
- **Memory:** recomputing every ticker's whole history on each refresh is what put `screener_vcp_pivot_daily` on hold.
- **Look-ahead:** detectors that need later bars (swings, monthly lines, flags) can leak the future into a backtest if they are dated at the event rather than when it was known.

0057 settled seeding for one EMA. This record extends one rule to every fold, so each fold issue doesn't have to settle these questions itself.

## Decision

1. **Every fold uses 0057 rule 3.** That covers seeded averages, state machines, running extremes and lists of open levels.
   - A new session seeds each ticker from its stored row on the previous session.
   - A missing seed row, or a restated ticker, recomputes the ticker's whole series from the full-history start (`FULL_HISTORY_START` in `populate.py`).
   - A test checks that a seeded run equals a full recompute.
2. **Fold state is stored.** Whatever a fold needs to resume, it stores in its own table as columns: counters, the open base's left high, the open gap zones as arrays. These columns are tagged `internal` and aren't author fields. A detector's level lists (0059 rule 6) are both its state and its output, so they are not internal. `FieldSpec` gains this tag (a Spec change, like 0054's `group`).
3. **Seeded averages extend 0057's EMA transform.** It computes true range itself (the first session's TR = H − L) rather than reading `daily_metrics.true_range`, and gains Wilder averages (RMA: seeded with the n-session mean, then `(prev·(n−1) + x)/n`). This record accepts these stored lengths, all on `split_adjusted` inputs:

   | Kind | Input | Lengths | Names |
   |---|---|---|---|
   | EMA | close | 3, 5, 8, 13, 20, 34, 55, 65, 89, 144, 233 | `ema<n>d` |
   | EMA | high | 4 | `ema4d_high` |
   | Wilder ATR | true range | 3, 5, 8, 14, 20, 50, 55, 89, 144 | `atr<n>_wilder` |

   The stored `atr_14` is a simple mean of true range. It keeps its meaning (0021), and `atr14_wilder` is a separate column. Any other length still needs a record (0057 rule 2).
4. **Memory and chunks.** A fold recomputes per ticker batch, not per date range. Populate gains a ticker-batch chunk mode (today only restated-ticker scopes batch tickers, and still slice dates) and a full-history run from the floor date. Each fold declares its batch size in its transform `COMMENT`, with the existing `max_memory_usage` keys as its budget. Its full-history populate runs under those settings on synthetic data before it merges.
5. **Facts are dated when they are known.**
   - A fact that needs later sessions is stored from its confirmation date, with the event's date and price as columns. A swing high needs 9 later sessions. A monthly high needs 3 later months. It is never written back to the event's date.
   - Forming patterns use only sessions up to the data date.
   - Weekly and monthly facts read only periods completed through D−1 (0022). A fact confirmed by a period's end appears from the first session after that period. `monthly_metrics` labels a month by its first day and keeps the partial current month, as `weekly_metrics` does.
6. **Reference and parity.** Each fold ships with a plain Python reference in its tests. Parity runs on synthetic series that include a chunk boundary, a split restatement and a seeded resume.

## Why

0057 settled seeding and refresh for one EMA. The facts in [technical-facts.md](../architecture/technical-facts.md) need eleven more EMAs, nine Wilder ATRs and six state machines. Without one rule, each fold would pick its own seed and warm-up, and the values would disagree in their first few hundred sessions. Storing state is what makes a seeded resume possible. Without it, every refresh recomputes all of history, which is the memory problem that keeps `screener_vcp_pivot_daily` on hold. Look-ahead detectors are only honest in a backtest if they are dated at confirmation.

Rejected:
- **ClickHouse `exponentialMovingAverage`:** it decays by half-life and has no SMA seed (0057).
- **Recomputing folds from the floor date on every refresh:** too costly. It is still the fallback when a seed is missing.
- **Storing only the derived scores and not the averages:** the averages are the seed for the next session.

## Consequences

- #77's EMA transform (0022, 0057) is generalised to a length and kind table before any `tech_*` fold that reads these averages. `ema21d` is still NULL until it lands.
- Spec: the `internal` field tag, generated documents and a lock refresh.
- Populate: the ticker-batch chunk mode and the floor-date full-history run, built with the first fold.
- Every `fold`-class issue states its state columns, batch size, memory budget, reference and parity cases.
- Backtests read confirmed facts as of their confirmation date. A screen never sees a swing or a monthly high before then.
