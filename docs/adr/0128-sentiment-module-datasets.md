# 0128. Sentiment surveys and option ratios are module datasets keyed by the day they were published

- **Status:** Proposed
- **Date:** 2026-12-17
- **Context doc:** [contracts.md](../architecture/contracts.md), ClickHouse tables and transforms; [data-sources.md](../architecture/data-sources.md); `docs/OPTIONAL_DATA_MODULES.md`; `docs/QUERY_API.md`. Extends [0120](0120-module-datasets-and-fred-daily-rates.md) (module datasets, `available_date`) and applies 0021 (source field names). Amends the scope of issue #27.
- **Need:** the owner's request of 2026-12-17 to expose sentiment data (NAAIM exposure, AAII survey) better than a charting vendor's panel, in the Market section and as indicators for the screener and strategy builders, with a proper backtest. Not a #33 milestone gap.
- **Cost:** two tables. `ext_sentiment_weekly`: about 2,050 AAII reports × 3 series and about 1,070 NAAIM reports × 6 series (about 12,600 rows). `ext_sentiment_daily`: about 5,000 Cboe sessions × 3 series (about 15,000 rows). Three loaders in the nightly update, each a few rows a night after the first load. The `aaii` module, `ext_aaii_sentiment_survey` and the legacy `aaii_sentiment_survey` table are removed.

## Decision

1. **One `sentiment` module replaces `aaii`.** It declares two datasets under 0120 rule 1. The `aaii` module, its schema file and the legacy `aaii_sentiment_survey` table are dropped, with no alias; nothing reads them (checked before the drop, see Consequences).
2. **Long tables, one per release frequency.**

   | Table | Rows | Columns |
   |---|---|---|
   | `ext_sentiment_weekly` | one per `series_id` and `report_date` | `series_id`, `report_date`, `value` (as published), `available_date`, `source_url`, `loaded_at` |
   | `ext_sentiment_daily` | one per `series_id` and trade date | the same columns, with `report_date` the trade date |

   Weekly `series_id`s: `aaii_bullish`, `aaii_neutral`, `aaii_bearish` (percent), `naaim_mean`, `naaim_median`, `naaim_q1`, `naaim_q3`, `naaim_stdev`. Daily: `pc_total`, `pc_equity`, `pc_index` (Cboe put/call ratios). A series of another frequency gets its own table and its own record (0120's rule). Derived values (the AAII bull-bear spread, averages, ranks) are not stored here; [0129](0129-sentiment-facts-in-market-context.md) decides those.
3. **`available_date` is the first session the value was public.**
   - AAII: the poll closes Wednesday 23:59 ET and results are posted Thursday morning, so `available_date` is the Thursday after the Wednesday `report_date`, or the actual release day when a holiday moves it.
   - NAAIM: members report through Wednesday and the number is posted Thursday; the same rule.
   - Cboe: the trade date's statistics are posted after its close, so `available_date` is that trade date (an `at_close` value under 0096 rule 1).
   - The nightly loader records the day it first saw a report. The backfill uses the weekday rule and the exchange calendar, and the record says which rule set each row.
4. **One read rule.** A decision on session D reads rows whose `available_date` is before D for the weekly surveys, and on or before D for Cboe ratios read at the close. The query API refuses `as_of_date` on these datasets (0120's `available_key` rule).
5. **Revisions are versions, not overwrites.** Each night the loader refetches the last eight weeks (weekly) or ten sessions (daily). A changed value writes a new version with its own `loaded_at` and logs a warning naming the series and date. The current value is the latest version; a point-in-time read takes the version loaded before D.
6. **A load that parses to nothing fails.** A report whose values are all zero, blank or out of range (AAII percentages that don't sum to 100 ± 0.5; NAAIM outside −200..+200; a ratio ≤ 0) stops the load and writes nothing.

## Why

The production table `aaii_sentiment_survey` holds 2,053 reports (1987-06-26 to 2026-11-19) whose bullish, neutral and bearish values are all 0.0 and whose spread is NaN: two legacy loads on 2026-11-26 wrote a failed parse as data. Nothing caught it because nothing checks a parse, and it has no publication date, so it could not be read without lookahead even if it were right. NAAIM and put/call data don't exist anywhere in SigmaRail.

One module with long tables keyed by release date gives every sentiment source the same point-in-time read and the same tests, and a new survey is a new `series_id`, not a new table. A wide table per source would repeat the availability logic three times. Keeping the published value only, with derivations in 0129, means a revision never leaves a stale derived column behind.

## Consequences

- Issue #27 builds under this record: AAII loads into `ext_sentiment_weekly` with `available_date`, from AAII's history file, reconciled against five published weeks.
- New loaders: NAAIM (needs a paid subscription, the owner's choice; the public page shows data three months late) and Cboe put/call (free daily statistics pages from 2019-10-07 and archived CSVs before that; Cboe's site terms checked before the loader runs).
- `aaii_sentiment_survey` and `ext_aaii_sentiment_survey` are dropped once `system.query_log` shows no reader and this record's AAII load passes; `tests/test_populate_schedule.py` and `docs/OPTIONAL_DATA_MODULES.md` change with them.
- Forbidden: storing a sentiment value without `available_date`; reading one by `report_date` in a backtest; a derived column in these tables.
