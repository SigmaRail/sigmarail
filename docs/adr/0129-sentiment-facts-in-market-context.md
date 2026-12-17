# 0129. Sentiment facts in market_context_daily: forward-filled by release, full-history percentile and z-score stored

- **Status:** Proposed
- **Date:** 2026-12-17
- **Context doc:** [technical-facts.md](../architecture/technical-facts.md), [contracts.md](../architecture/contracts.md) (FieldSpec, `mkt` fields); `docs/QUERY_API.md`. Reads the datasets of [0128](0128-sentiment-module-datasets.md). Applies 0059 rule 2 (a value over more than 504 sessions is stored), 0110 (a market series' rank is stored, since `mkt` has no history nodes), 0098 (`live_source`) and 0082 (field text). Depends on 0118 (draft PR #1200), which moves `mkt` onto `market_context_daily`.
- **Need:** the owner's request of 2026-12-17 to use sentiment as indicators in the screener and strategy builders and on the Market page, not only as a chart.
- **Cost:** one fact table, `sentiment_daily` (one row per session, about 7,000 rows from 1998), about 30 columns projected into `market_context_daily`, and one populate step after the 0128 loads. No core price table touched.

## Decision

1. **A `sentiment_daily` fact table, one row per session D.** For each series in 0128 it stores the latest report available on D under 0128 rule 4, carried forward until the next one:

   | Column | Meaning |
   |---|---|
   | `<series>` | the value |
   | `<series>_report_date` | which report it is |
   | `<series>_age_sessions` | sessions since its `available_date` |
   | `<series>_chg_1r`, `<series>_chg_4r` | change over 1 and 4 reports (daily series: sessions) |
   | `<series>_pct_all` | percentile of the value among all reports available on D (expanding window; null before 156 reports) |
   | `<series>_pct_260r` | percentile among the last 260 reports |
   | `<series>_z_all` | z-score against all reports available on D (same 156-report minimum) |

   Plus `aaii_spread` (bullish − bearish), `aaii_spread_ma8` (8-report average), `pc_equity_ma10` and `pc_total_ma10` (10-session averages), each with the same `_pct_all` and `_z_all`.
2. **Percentiles count ties as at or below**, the rule of 0022 and 0109, so a value equal to its history's maximum ranks 100.
3. **Computed from available reports only.** The percentile and z-score for D use reports whose `available_date` is before D (on or before D for Cboe at the close). Deleting every report available after D changes no column on D; a test enforces it.
4. **Projected into `market_context_daily`** and served as `mkt.*` fields. Each field gets a FieldSpec with text under 0082, `live_source` under 0098, and a one-session lag. A session with no report yet, or a series not loaded, is unknown (null), never zero or 0.5 (#720).
5. **Ranks only per release.** Percentiles rank reports, not forward-filled sessions, so a weekly series isn't weighted by how long a value stood.

## Why

`mkt` has no history nodes (0110), and `window(pct_rank)` ranks per ticker and stops at 504 sessions (0109), so a rule like "NAAIM in its bottom decile since 2006" can't be written today. Storing the expanding percentile is the only way a screener or strategy condition can read it, and storing it once keeps the screener, the builders, the Market page and the backtest on the same number. Forward-filling by `available_date` rather than `report_date` is what makes a backtest on these fields honest: a chart that plots AAII on its Wednesday shows a value nobody could act on until Thursday.

## Consequences

- New `mkt` fields appear in the Spec's field list and in the screener's market-context join with no query change.
- The Market page's Sentiment panel and the forward-return study read these columns, not the raw 0128 tables.
- A new series in 0128 adds its columns here by the same recipe; no new record unless the recipe changes.
- Forbidden: a sentiment percentile computed in the client; ranking forward-filled sessions; a missing value served as a neutral number.
