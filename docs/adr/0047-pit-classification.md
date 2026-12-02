# 0047. Classification fields are read as of the data date, and say when they can't be

- **Status:** Proposed
- **Date:** 2026-12-01
- **Context doc:** [data-sources.md](../architecture/data-sources.md). Builds on 0003, 0014, 0016 (security types), 0021 (source names) and 0031/0032 (refresh). Issue #153.

## Decision

1. **Point-in-time fields:** `sector`, `industry`, `exchange` and `category` keep their Sharadar `tickers` names (0021). So does `security_type`, mapped from `category` by 0016's versioned table. A screener row for date D carries each value as Sharadar listed it on D, not today.
2. **Source:** `ticker_classification_daily`, read as of D, the latest snapshot on or before D. The table gains `exchange` and `category` beside `sector`, `industry`, `famaindustry`, `sicsector` and `sicindustry`.
3. **Snapshots are history and are never rewritten.** The transform writes only the newest data date, from that day's `tickers`. A refresh of older dates (0031/0032) reads the stored snapshots, so it can't stamp today's labels on the past.
4. **Before snapshots began, the platform says so.** Sharadar `tickers` keeps no history, and daily snapshots start on 2024-10-21. Earlier dates read the seed row, which holds the label current when the seed was taken. A new field, `classification_pit`, is true when the value comes from a snapshot dated on or before D, and false for the seed. Authors decide what to do with it, for example `where classification_pit` or nothing at all. The run report states the share of decisions that read seed labels.
5. **The capture stores the values the run read** (0014). Re-runs don't change when labels change later.

## Why

The Validator found on #114 that backtests screen on today's `tickers` row: a company reclassified in 2025 is screened in 2023 by its 2025 class. Production holds 529 snapshot dates since 2024-10-21, with 939 tickers whose sector or industry changed. `industry_group_strength` already reads the snapshots, but the screener doesn't. True labels before 2024-10-21 aren't available from Sharadar. Hiding that, or guessing, would be a platform choice. Flagging it lets the author choose.

## Consequences

- The screener transform (`176-schema-screener_price_tech_daily.sql`) reads the snapshots instead of `tickers`. The snapshot table and its transform change. Spec catalog: `classification_pit` and the basis-free classification fields. A full refresh rebuilds history after the change.
- **`high_90d` and its siblings:** the values are right. They are the highest split-adjusted `high` over the N sessions ending on, and including, the data date (`daily_metrics`). The screener's column comments saying "closeadj" are wrong and get corrected. A breakout above the prior N-session high is `high > lag(high_90d, 1)` (0039). This also settles the note in 0043.
