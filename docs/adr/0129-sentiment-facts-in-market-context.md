# 0129. Sentiment facts in market_context_daily: forward-filled by release, full-history percentile and z-score stored

- **Status:** Proposed
- **Date:** 2026-12-17
- **Context doc:** [technical-facts.md](../architecture/technical-facts.md), [contracts.md](../architecture/contracts.md) (FieldSpec, `mkt` fields); `docs/QUERY_API.md`. Reads the datasets of [0128](0128-sentiment-module-datasets.md). Applies 0059 rule 2 (a value over more than 504 sessions is stored), 0098 (`live_source`) and 0082 (field text). Under 0110 rule 3 a stored percentile waits for a named consumer (see Review). Amends 0120 "Left out" (rule 4). Blocked by 0118 (draft PR #1200, not accepted).
- **Need:** the owner's request of 2026-12-17 to use sentiment as indicators in the screener and strategy builders and on the Market page, not only as a chart.
- **Cost:** one fact table, `sentiment_daily` (one row per session, about 7,000 rows from 1998), about 100 columns projected into `market_context_daily` (rule 1: 8 columns for each of 0128's 11 series is 88, plus 4 derived series with 3 columns each is 12; the first draft said about 30), and one populate step after the 0128 loads. No core price table touched. The three-series first cut in the Review section is 24 columns.

## Review, 2026-12-20

The review recommends combining this record with [0128](0128-sentiment-module-datasets.md) into one and parking it; if revived, it starts with three series. Open owner question: combine 0128 and 0129 and park them?

- **Blocker.** This record depends on [0118](https://github.com/SigmaRail/sigmarail/pull/1200), which is Proposed. It cannot be accepted or built before 0118 is.
- **No named consumer.** 0110 rule 3 leaves stored percentiles to a record with a named consumer. No strategy, screen or saved document that reads a sentiment percentile is named here. Until one is, rule 1's `_pct_*` and `_z_all` columns are open, not decided.
- **Three-series first cut, the alternative to rule 1's full table.** One series per source: the survey's bullish-minus-bearish spread, the exposure index's mean, and the equity put/call ratio, each with rule 1's 8 columns. Which three is the owner's choice.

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
3. **Computed from available reports only.** The percentile and z-score for D use reports whose `available_date` is before D, for every series (0128 rule 4). A put/call ratio is posted after the close and a live close decision reads data cut at 15:45 ET (0098 rule 2), so D's row holds the prior session's ratio, never D's own. Deleting every report available after D changes no column on D; a test enforces it.
4. **Projected into `market_context_daily`** and served as `mkt.*` fields. This amends accepted 0120, whose "Left out" says a module dataset has "No join into `market_context_daily` or any strategy `row` or `mkt` field". The amendment is for the sentiment datasets only, and 0120's rule 4 timing is kept. It adds fields and removes none. Whether lifting a "Left out" line is an addition or a redefinition under 0066 is the Lead's to rule before acceptance. Each field gets a FieldSpec with text under 0082, `live_source` under 0098, and a one-session lag. A session with no report yet, or a series not loaded, is unknown (null), never zero or 0.5 (#720).
5. **Ranks only per release.** Percentiles rank reports, not forward-filled sessions, so a weekly series isn't weighted by how long a value stood.

## Why

`mkt` has no history nodes (0110), and `window(pct_rank)` ranks per ticker and stops at 504 sessions (0109), so a rule like "NAAIM in its bottom decile since 2006" can't be written today. Storing the expanding percentile is the only way a screener or strategy condition can read it, and storing it once keeps the screener, the builders, the Market page and the backtest on the same number. Forward-filling by `available_date` rather than `report_date` is what makes a backtest on these fields honest: a chart that plots AAII on its Wednesday shows a value nobody could act on until Thursday.

## Example queries (not yet run)

Sketches against tables and columns that do not exist yet. `<series>` is a 0128 series id, still open there.

```sql
-- Sessions where the exposure index's mean was in its lowest decile of all reports known that day
SELECT date, <series>, <series>_report_date, <series>_pct_all
FROM sentiment_daily
WHERE <series>_pct_all <= 10
ORDER BY date;

-- Rule 3's check: no session reads a report before it was readable
SELECT count()
FROM sentiment_daily AS s
INNER JOIN (SELECT report_date, available_date FROM ext_sentiment_weekly FINAL WHERE series_id = :series) AS w
  ON w.report_date = s.<series>_report_date
WHERE w.available_date >= s.date;   -- expected 0

-- Unknown stays unknown: sessions before the first report
SELECT count() FROM sentiment_daily WHERE <series> IS NULL AND <series>_pct_all IS NOT NULL;   -- expected 0
```

## Consequences

- New `mkt` fields appear in the Spec's field list and in the screener's market-context join with no query change.
- The Market page's Sentiment panel and the forward-return study read these columns, not the raw 0128 tables.
- A new series in 0128 adds its columns here by the same recipe; no new record unless the recipe changes.
- Forbidden: a sentiment percentile computed in the client; ranking forward-filled sessions; a missing value served as a neutral number.
