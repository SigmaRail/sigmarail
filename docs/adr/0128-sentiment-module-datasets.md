# 0128. Sentiment data: surveys and option ratios loaded as module datasets keyed by the day they were published, and served as session facts in market_context_daily

- **Status:** Proposed (parked by the owner, 2026-12-21: see Review)
- **Date:** 2026-12-17
- **Context doc:** [contracts.md](../architecture/contracts.md), ClickHouse tables and transforms, FieldSpec and `mkt` fields; [data-sources.md](../architecture/data-sources.md); [technical-facts.md](../architecture/technical-facts.md); `docs/OPTIONAL_DATA_MODULES.md`; `docs/QUERY_API.md`. Extends [0120](0120-module-datasets-and-fred-daily-rates.md) (module datasets, `available_date`) and amends its "Left out" (rule 9). Applies 0021 (source field names), 0059 rule 2, 0082 (field text) and 0098 (`live_source`). Blocked by 0118 ([#1200](https://github.com/SigmaRail/sigmarail/pull/1200), not accepted). Amends the scope of issue #27. Combines the former 0129 ([#1280](https://github.com/SigmaRail/sigmarail/pull/1280)).
- **Need:** the owner's request of 2026-12-17 to expose sentiment data (NAAIM exposure, AAII survey) better than a charting vendor's panel, in the Market section and as indicators for the screener and strategy builders, with a proper backtest. Not a #33 milestone gap.
- **Cost:** three tables. `ext_sentiment_weekly`: about 2,050 AAII reports × 3 series and about 1,070 NAAIM reports × 6 series (about 12,600 rows). `ext_sentiment_daily`: about 5,000 Cboe sessions × 3 series (about 15,000 rows). `sentiment_daily`: one row per session (about 7,000 from 1998) with about 100 columns projected into `market_context_daily` (8 columns for each of the 11 series is 88, plus 4 derived series × 3 columns is 12; the first draft said about 30). The three-series first cut (Review) is 24 columns. Three loaders in the nightly update and one populate step after them. The `aaii` module, `ext_aaii_sentiment_survey` and the legacy `aaii_sentiment_survey` table are removed.
- **Owner actions before a build:** one loader (the active-manager exposure index) needs a paid subscription, and one (the put/call ratios) needs the publisher's site terms checked. Neither is done.

## Review

- **2026-12-20.** The review recommended combining 0128 and 0129 into one record and parking it until a strategy or screen names a sentiment field it needs. Its corrections are applied below.
- **2026-12-21, owner:** combine and park. Done: this record holds both decisions, and #1280 closes. The records have no Parked status, so it stays Proposed; under 0063 a parked record stays open and is not briefed. It is revived when a strategy, screen or saved document names a sentiment field (0110 rule 3), and then starts from the three-series first cut: the survey's bullish-minus-bearish spread, the exposure index's mean and the equity put/call ratio, each with rule 7's 8 columns. Which three is the owner's choice.
- **Still open at revival:** 0118 must be accepted first; rule 1 removes the `aaii` module and two tables, which is the owner's to approve (0066); whether lifting 0120's "Left out" line (rule 9) is an addition or a redefinition under 0066 is the Lead's to rule.

## Decision

**Datasets**

1. **One `sentiment` module replaces `aaii`.** It declares two datasets under 0120 rule 1. The `aaii` module, its schema file and the legacy `aaii_sentiment_survey` table are dropped, with no alias, once `system.query_log` shows no reader.
2. **Long tables, one per release frequency.** `ext_sentiment_weekly` (one row per `series_id` and `report_date`) and `ext_sentiment_daily` (one per `series_id` and trade date), each with `series_id`, `report_date`, `value` (as published), `available_date`, `source_url`, `loaded_at`. Weekly: the AAII survey's bullish, neutral and bearish percentages, and the NAAIM index's mean, median, first and third quartile and standard deviation. Daily: the total, equity and index put/call ratios. `series_id` is the source's own name for the series (0021); the coined ids of the first draft are withdrawn, and the exact ids are open. No derived value is stored here.
3. **`available_date` is the first session the value was public.** AAII and NAAIM: the Thursday after the Wednesday `report_date`, or the actual release day when a holiday moves it. Put/call ratios: the trade date, the day the value was posted after the close. The nightly loader records the day it first saw a report; the backfill uses the weekday rule and the exchange calendar, and each row says which rule set it.
4. **One read rule, so the put/call ratio is read the next session.** A decision on session D reads rows whose `available_date` is before D, for every series, under `at_close` and `before_open` (0120 rule 4). A live `at_close` decision reads data cut at 15:45 ET (0098 rule 2), and the ratio is posted after the close, so D's own ratio is never read on D. The query API refuses `as_of_date` on these datasets.
5. **Revisions are versions, not overwrites.** Each night the loader refetches the last eight weeks or ten sessions; a changed value writes a new version and logs a warning. Backfilled history has one version, the value on the backfill day: it cannot say what was first published, and a revision before the backfill is unknown, not absent.
6. **A load that parses to nothing fails.** All zero, blank or out of range (AAII not summing to 100 ± 0.5; NAAIM outside −200..+200; a ratio ≤ 0) stops the load and writes nothing.

**Session facts**

7. **`sentiment_daily`, one row per session D,** holding for each series the latest report readable on D under rule 4, carried forward: `<series>`, `_report_date`, `_age_sessions`, `_chg_1r`, `_chg_4r`, `_pct_all` (expanding, null before 156 reports), `_pct_260r` and `_z_all`. Plus `aaii_spread`, `aaii_spread_ma8`, `pc_equity_ma10` and `pc_total_ma10`, each with `_pct_all` and `_z_all`. The percentile and z-score columns wait for a named consumer (0110 rule 3).
8. **Percentiles rank reports, not forward-filled sessions,** count ties as at or below (0022, 0109), and use only reports readable on D. Deleting every report available after D changes no column on D; a test enforces it.
9. **Projected into `market_context_daily`** as `mkt.*` fields, each with a FieldSpec (0082), `live_source` (0098) and a one-session lag. This amends 0120's "Left out" for the sentiment datasets only. A session with no report is unknown (null), never zero or 0.5 (#720).

## Why

The production table `aaii_sentiment_survey` holds 2,053 reports whose values are all 0.0: two legacy loads on 2026-11-26 wrote a failed parse as data, and it has no publication date, so it could not be read without lookahead even if right. NAAIM and put/call data don't exist in SigmaRail. Long tables keyed by release date give every source the same point-in-time read. `mkt` has no history nodes (0110) and `window(pct_rank)` stops at 504 sessions (0109), so a rule like "NAAIM in its bottom decile since 2006" needs the stored percentile; storing it once keeps the screener, builders, Market page and backtest on one number.

## Consequences

- Issue #27 builds the AAII load under rules 1 to 6 when revived. NAAIM and Cboe loaders wait on the owner actions above.
- `tests/test_populate_schedule.py` and `docs/OPTIONAL_DATA_MODULES.md` change with the drop of rule 1.
- Forbidden: a sentiment value without `available_date`; reading one by `report_date` in a backtest; a derived column in the `ext_` tables; a percentile computed in the client; ranking forward-filled sessions; a missing value served as a neutral number.
