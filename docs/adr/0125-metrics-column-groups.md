# 0125. Metrics intermediates are split into column groups, each with its own fingerprint and lookback

- **Status:** Proposed
- **Date:** 2026-12-16
- **Context doc:** [populate-lineage.md](../architecture/populate-lineage.md) sections 3–4; the column audit in [#1259](https://github.com/SigmaRail/sigmarail/issues/1259). Applies [0059](0059-technical-fact-tables.md) rule 3 (one grain and one refresh class per stored table) to the four intermediates; uses [0068](0068-lineage-fingerprints.md) unchanged (code fingerprint per view, early cutoff) and [0124](0124-ema-state-tables.md) for the EMA group. Issues #1259, #1265.
- **Need:** owner plan of 2026-12-15 in [#1265](https://github.com/SigmaRail/sigmarail/issues/1265): "split the intermediates by column group", with separate tables and transforms for the complex pieces, tested on staging data first. #1259 finding 2: adding one 50-session column to `daily_metrics_derived` stales all 26.9 GB of it, then 36.2 GB of `screener_price_tech_daily`.
- **Cost:** about 15 group tables and transforms replacing four; one reassembly join per `screener_*` build chunk; four plain views keeping the old names. Disk: columns move rather than copy, plus each group's key columns (measured in #1265). Maintenance: more, smaller views.

## Decision

1. **Groups.** Each of `daily_metrics`, `daily_metrics_derived`, `weekly_metrics` and `weekly_metrics_derived` becomes the groups of #1259's table, each its own table, transform, code fingerprint, `lookback` and `lookahead_sessions` (the weekly groups keep today's 5 where they read the partial week):

   | Intermediate | Groups (`lookback`) |
   |---|---|
   | `daily_metrics` | per-day prices (0); rolling windows (252 sessions); EMAs → `metrics_ema_daily` (0124) |
   | `daily_metrics_derived` | per-day ratios and flags (0); returns (253); short lags (their longest lag); risk set (its window); stage state (`all`) |
   | `weekly_metrics` | weekly bars (0); rolling windows (53 weeks); EMAs → `metrics_ema_weekly` (0124) |
   | `weekly_metrics_derived` | lags and oscillators (27 weeks); MACD line and histogram (0, reading `metrics_ema_weekly`, where `macd_signal` moves); stage state (`all`) |

   Each `lookback` is the longest window its own columns read, stated in its COMMENT and checked by a test. Only the stage-state groups keep `all`, until a record after #1265's E2/E3 moves them to 0124's `self_reach`.
2. **Served tables stay wide.** Each `screener_*` transform joins the groups it reads once per build chunk, on (ticker, date), and stores the result; no reader joins at read time. `screener_price_tech_daily` declares the lookback its three computed columns need, not `all`.
3. **Old names stay readable.** Each intermediate's name becomes a plain view over its groups, so the Spec's core datasets and field paths (for example `daily_metrics.ema21d`) keep their meaning. No build reads these views.
4. **Removals wait for the owner.** `ema30d` and `ema130d` (always NULL) and `perf_q4`, `total_return_q4` (equal to `perf_3m`, `total_return_3m`) are Spec fields. They are removed only when the owner's yes is quoted here (ADR 0066 rule 5); until then they sit in a constant group that never rebuilds. The 61 columns with no reader (#1259 finding 3) stay in their groups; removing any is the same owner question.
5. **Build order.** 0124's EMA tables first; then the `daily_metrics` groups, `daily_metrics_derived`, the weekly pair; then each `screener_*` switches to the groups. Each step is one build issue with a parity test: every served column equal to today's before the old table is dropped.

## Why

The code fingerprint is per view, so a wide table makes every column pay for every change. Groups put that cost on the columns that changed. Joining at read time was rejected: every screen and backtest would pay it. 0124 alone, plus the served table's true lookback (about 20 sessions), ends the `all` cascade but still rebuilds a whole 26.9 GB intermediate for one new column. A new rule for per-column fingerprints inside one view was rejected: one view still reads every input, so its memory and its `lookback` stay the widest column's.

## Consequences

- Accepted only after #1265's E5 (one group restales alone) and E6 (reassembly) report. Left for #1265 to measure before step 5's `screener_*` switch: the reassembly cost per chunk, and `FINAL` over unmerged group parts. Splitting build and serving databases is not decided here.
- A new column goes into the group whose inputs and window it shares, or a new group; it never widens another group's `lookback`.
- The stage-state groups still rebuild in full on a code change until their own record.
