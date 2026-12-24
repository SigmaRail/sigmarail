# 0124. Stored EMAs live in their own tables and extend from each ticker's stored state

- **Status:** Proposed
- **Date:** 2026-12-16
- **Context doc:** [populate-lineage.md](../architecture/populate-lineage.md) sections 3–4. Amends [0057](0057-stored-ema50d.md) rule 3 and [0060](0060-folds-and-confirmed-facts.md) rule 1 for EMAs; adds one lineage declaration to [0068](0068-lineage-fingerprints.md) rule 4; keeps [0022](0022-structure-bands-and-extension.md) (exact recursion, no fixed window) and [0059](0059-technical-fact-tables.md) rule 3 (one grain per table). These are metrics intermediates, not `tech_*` fact tables, so 0059 rules 4–5 don't apply. Issues #1259, #1265, #1266, #1268; pull request #1267.
- **Need:** owner, 2026-12-16, [#1265](https://github.com/SigmaRail/sigmarail/issues/1265#issuecomment-7767664438): stored-state extension is the lead design, and the record that follows E4 adds a lineage declaration for a view's own previous row per ticker (a self-reference with a one-period reach). The EMA fold is what makes `daily_metrics` and `weekly_metrics` declare `lookback: "all"` (#1259 finding 1), so one changed column rebuilds every row.
- **Cost:** two tables (`metrics_ema_daily`, `metrics_ema_weekly`), one transform family, one lineage key in `lineage.py` and the driver, parity tests. Rows: one per ticker and session (daily) or week (weekly), as today. Bytes and run time: see Measured.

## Decision

1. **Own tables.** `metrics_ema_daily` holds `ema21d`, `ema50d` and the 0060 rule 3 lengths when built (#296); `metrics_ema_weekly` holds `ema12w`, `ema20w`, `ema26w` and `macd_signal`, which moves out of `weekly_metrics_derived`. Each is `Nullable(Float64)`, α = 2/(N+1), the N-period SMA on the Nth row, NULL before it (0022, 0057). A length outside 0060 rule 3 (such as #1105's `ema10d`) still needs its own record (0057 rule 2); adding one is a new entry in the length list. `macd_signal` is the 9-week EMA of `ema12w − ema26w`, seeded with the average of its first 9 non-NULL values, placed on the 9th (as #1267 built it).
2. **Extend from stored state.** A run reads each ticker's last stored row before its range and folds only the bars after it, one bar at a time in date order, in SQL (`arrayFold` per ticker). A from-scratch build is the same extension, period by period from the first bar. The closed form the daily and weekly transforms use today is retired. A weekly run extends from the last completed week; the current partial week is recomputed from it each run.
3. **Self-reference in the lineage.** A per-ticker view may declare `"self_reach": 1`: its piece reads its own target's previous row per ticker. Its `lookback` then covers only its sources (0 for these tables). The driver builds a ticker's stale pieces of such a view in date order, each after the one before; a rebuilt piece stales the next only when its output fingerprint changed (0068 rule 6).
4. **Restatements restart at the earliest changed bar.** The table stores the input it folded (`close`, internal). The earliest stale input piece (0068 rule 5) bounds the search; the first row whose stored input differs from the source is the restart bar, folded from the stored state of the row before it. A ticker with no stored row starts at its first bar. When every changed bar differs by one factor (a pure split), stored values are multiplied by it and only bars from the event on are folded, but only if Measured shows it equals a fold.
5. **Equality.** A seeded run equals a from-scratch run bit for bit; a scaled restatement equals a fold at 0068's fingerprint rounding. Memory is bounded by ticker batches (0060 rule 4) and by the read's lower date bound.
6. **Shape.** Wide (one column per length) or long (one row per length) is decided by the build from four measures: bytes on disk, nightly peak memory and wall time, the 0125 reassembly cost, and rows rewritten by adding one length.

## Why

An EMA's last value carries its whole history, so the stored row is exact state and ADR 0022 holds without a warm-up window. Today the daily EMAs seed from the stored row but restart a split ticker from its first bar; the weekly EMAs and the signal read every bar of each ticker with no lower date bound (#1266), the signal inside a date-grain table. The 5×N warm-up was rejected: it is the approximation 0022 forbids. The closed form was rejected: its result depends on where the pass starts, so a seeded run and a full one differ in the last bits.

## Consequences

- `daily_metrics` and `weekly_metrics` lose their EMA columns and `lookback: "all"`. Their readers (`screener_price_tech_daily`, and `ticker_rvab_daily` through it; `weekly_metrics_derived`) read these tables; field names and Spec meanings stay (0125 keeps `daily_metrics.ema21d` resolvable).
- 0057 rule 3's "restated ticker always recomputes the whole series" and 0060 rule 1's restart from `FULL_HISTORY_START` become rule 4 here for EMAs. Wilder ATRs and stage folds may adopt `self_reach` in their own records.
- #1268 items 5 (a chunk ending on a Sunday) and 6 (freshness after a restatement) are covered by rules 2 and 4; their tests move to this build.

## Measured

Placeholders until the data engineer's E4 run in `sigmarail_exp` (branch `feat/ema-state-table`) reports; no number here is an estimate. The record is accepted only once this table is filled: the owner asked for the record that follows E4.

| Measure | Today | This design |
|---|---|---|
| Seeded vs from-scratch, pieces with differing fingerprints | — | TBD (E4) |
| Nightly extend: rows read, peak memory, wall time | TBD (E4) | TBD (E4) |
| From scratch, one 250-ticker batch: peak memory, wall time | TBD (E4) | TBD (E4) |
| Bytes on disk, wide and long | — | TBD (E4) |
| Pure-scale shortcut vs fold, pieces differing; restated tickers per month | — | TBD (E4) |
