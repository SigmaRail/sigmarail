# 0047. Classification fields are read as of the data date, and say when they can't be

- **Status:** Accepted (2026-12-01, #173), by the Lead under the owner's standing rule
- **Date:** 2026-12-01
- **Context doc:** [data-sources.md](../architecture/data-sources.md). The point-in-time record that 0016 calls for. Builds on 0003, 0014, 0021 (source names) and 0031/0032 (refresh). Issue #153.

## Decision

1. **Point-in-time fields:** `sector`, `industry`, `exchange`, `category`, `famaindustry`, `sicsector` and `sicindustry` keep their Sharadar `tickers` names (0021). `security_type` is mapped from the point-in-time `category` by 0016's current mapping version. A screener row for date D carries each value as Sharadar listed it on D. That includes `sicindustry`, the key that joins `industry_group_strength`.
2. **Source:** `ticker_classification_daily`, read as of D, the latest snapshot on or before D. The table gains `exchange`, `category` and `observed_on`, the date the `tickers` row was read. A ticker with no snapshot on or before D has unknown classification fields (0003).
3. **Snapshots are written once.** The nightly transform inserts the snapshot for the newest data date, from that night's `tickers`. It skips any date that already has a row. Restatements, ticker-scoped refreshes and full refreshes (0031/0032) never rewrite it.
4. **A fact says whether the label is genuine.** `classification_pit`, a bool that is never unknown, is true when the row's `observed_on` is within one session of its date. Otherwise it is false: a seed, a backfill, a rewritten row, or no row. Authors choose what to do, for example `where classification_pit`, or nothing at all. The run report states the share of Universe rows the run read with it false.
5. **The capture stores the values the run read** (0014). Re-runs don't change when labels change later.

## Why

The Validator found on #114 that backtests screen on today's `tickers` row. Production (read-only, 2026-12-01) is worse than it looks:
- `ticker_classification_daily` has rows from 2024-10-21, but every 2024 and 2025 row was written in October or November 2026. 5.77M of them were rewritten on 2026-11-30, because the transform joins today's `tickers` to whatever dates a `daily_metrics` refresh touches.
- Only about 62,000 rows, all in late 2026, were written within a week of their date.
So genuine history starts when rule 3 is deployed. Sharadar `tickers` keeps none. Pretending otherwise would be a hidden platform choice. The flag lets authors and the Validator see it.

## Consequences

- The screener transform (`176-schema-screener_price_tech_daily.sql`) reads the snapshots. The snapshot table, its seed and its transform change (`205-…`). Spec catalog adds `classification_pit`. A full refresh rebuilds the screener after the change.
- Backtests before the deployment date read `classification_pit` false on every row. Rebuilding SIC history from SEC EDGAR filing headers is an option for the Data engineer, not decided here.
- **`high_90d` and its siblings:** the values are right, the highest split-adjusted `high` over the N sessions ending on and including the data date (`daily_metrics`). The screener's "closeadj" comments are wrong and get corrected. A breakout above the prior N-session high is `high > lag(high_90d, 1)` (0039). This settles the note in 0043.
