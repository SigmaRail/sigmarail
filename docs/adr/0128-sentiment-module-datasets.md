# 0128. Sentiment surveys and option ratios are module datasets keyed by the day they were published

- **Status:** Proposed
- **Date:** 2026-12-17
- **Context doc:** [contracts.md](../architecture/contracts.md), ClickHouse tables and transforms; [data-sources.md](../architecture/data-sources.md); `docs/OPTIONAL_DATA_MODULES.md`; `docs/QUERY_API.md`. Extends [0120](0120-module-datasets-and-fred-daily-rates.md) (module datasets, `available_date`) and applies 0021 (source field names). Amends the scope of issue #27.
- **Need:** the owner's request of 2026-12-17 to expose sentiment data (NAAIM exposure, AAII survey) better than a charting vendor's panel, in the Market section and as indicators for the screener and strategy builders, with a proper backtest. Not a #33 milestone gap.
- **Cost:** two tables. `ext_sentiment_weekly`: about 2,050 AAII reports × 3 series and about 1,070 NAAIM reports × 6 series (about 12,600 rows). `ext_sentiment_daily`: about 5,000 Cboe sessions × 3 series (about 15,000 rows). Three loaders in the nightly update, each a few rows a night after the first load. The `aaii` module, `ext_aaii_sentiment_survey` and the legacy `aaii_sentiment_survey` table are removed.

- **Owner actions before a build:** one loader (the active-manager exposure index) needs a paid subscription, and one (the put/call ratios) needs the publisher's site terms checked. Neither is done.

## Review, 2026-12-20

The review recommends combining this record with [0129](0129-sentiment-facts-in-market-context.md) into one, then parking it until a strategy or screen names a sentiment field it needs. Open owner question: combine 0128 and 0129 and park them? The review's corrections to rules 2 to 5 are applied below. Rule 1 removes the `aaii` module and two tables, which is the owner's to approve (0066).

## Decision

1. **One `sentiment` module replaces `aaii`.** It declares two datasets under 0120 rule 1. The `aaii` module, its schema file and the legacy `aaii_sentiment_survey` table are dropped, with no alias; nothing reads them (checked before the drop, see Consequences).
2. **Long tables, one per release frequency.**

   | Table | Rows | Columns |
   |---|---|---|
   | `ext_sentiment_weekly` | one per `series_id` and `report_date` | `series_id`, `report_date`, `value` (as published), `available_date`, `source_url`, `loaded_at` |
   | `ext_sentiment_daily` | one per `series_id` and trade date | the same columns, with `report_date` the trade date |

   Weekly series: the AAII survey's bullish, neutral and bearish percentages, and the NAAIM exposure index's mean, median, first and third quartile and standard deviation. Daily series: the total, equity and index put/call ratios. `series_id` is the source's own name for the series, as 0021 requires and as 0120 does with `DGS2`. The ids in the first draft (`aaii_bullish`, `naaim_mean`, `pc_total` and the rest) were coined and are withdrawn. These sources publish column headings, not series ids, so the exact ids are an open question (see Open questions). A series of another frequency gets its own table and its own record (0120's rule). Derived values (the AAII bull-bear spread, averages, ranks) are not stored here; [0129](0129-sentiment-facts-in-market-context.md) decides those.
3. **`available_date` is the first session the value was public.**
   - AAII: the poll closes Wednesday 23:59 ET and results are posted Thursday morning, so `available_date` is the Thursday after the Wednesday `report_date`, or the actual release day when a holiday moves it.
   - NAAIM: members report through Wednesday and the number is posted Thursday; the same rule.
   - Put/call ratios: the trade date's statistics are posted after its close. A live `at_close` decision reads data cut at 15:45 ET (0098 rule 2), so it cannot read them. `available_date` stays the trade date, the day the value was posted, and rule 4 makes it usable from the next session.
   - The nightly loader records the day it first saw a report. The backfill uses the weekday rule and the exchange calendar, and the record says which rule set each row.
4. **One read rule.** A decision on session D reads rows whose `available_date` is before D. That is the same for every series, under `at_close` and `before_open`, as in 0120 rule 4. The first draft let a close decision on D read D's own put/call ratio; that read is withdrawn, because the ratio is posted after the close. The query API refuses `as_of_date` on these datasets (0120's `available_key` rule).
5. **Revisions are versions, not overwrites.** Each night the loader refetches the last eight weeks (weekly) or ten sessions (daily). A changed value writes a new version with its own `loaded_at` and logs a warning naming the series and date. The current value is the latest version.
   - **What history can claim.** Every backfilled row carries the backfill's load date, so history has one version: the value as the source showed it on the backfill day. A backtest over history reads that value from the session after its `available_date`. It cannot say what was first published, and a revision made before the backfill is unknown, not absent.
   - **From the first nightly load on,** a point-in-time read takes the version loaded before D. A row says which of the two it is (rule 3).
6. **A load that parses to nothing fails.** A report whose values are all zero, blank or out of range (AAII percentages that don't sum to 100 ± 0.5; NAAIM outside −200..+200; a ratio ≤ 0) stops the load and writes nothing.

## Why

The production table `aaii_sentiment_survey` holds 2,053 reports (1987-06-26 to 2026-11-19) whose bullish, neutral and bearish values are all 0.0 and whose spread is NaN: two legacy loads on 2026-11-26 wrote a failed parse as data. Nothing caught it because nothing checks a parse, and it has no publication date, so it could not be read without lookahead even if it were right. NAAIM and put/call data don't exist anywhere in SigmaRail.

One module with long tables keyed by release date gives every sentiment source the same point-in-time read and the same tests, and a new survey is a new `series_id`, not a new table. A wide table per source would repeat the availability logic three times. Keeping the published value only, with derivations in 0129, means a revision never leaves a stale derived column behind.

## Open questions

- **Series ids.** Is `series_id` the source's column heading verbatim (for example the survey file's heading for the bullish percentage)? The headings are read from the files at build; none is confirmed here.
- **Revisions before the backfill.** Whether the surveys' history files were revised is unknown. The build compares five published weeks (see Consequences), which shows agreement now, not first publication.

## Example queries (not yet run)

Sketches against tables that do not exist yet. `:D` is the decision session and `:series` a source series id.

```sql
-- Latest value of one weekly series readable on session D
SELECT report_date, value, available_date
FROM ext_sentiment_weekly FINAL
WHERE series_id = :series AND available_date < :D
ORDER BY available_date DESC LIMIT 1;

-- Put/call ratios a decision on D may read: the prior session's, never D's own
SELECT series_id, report_date, value
FROM ext_sentiment_daily FINAL
WHERE available_date < :D
ORDER BY report_date DESC, series_id LIMIT 3;

-- Rows whose value was revised after the first nightly load
SELECT series_id, report_date, count() AS versions, min(loaded_at), max(loaded_at)
FROM ext_sentiment_weekly
GROUP BY series_id, report_date HAVING versions > 1;
```

## Consequences

- Issue #27 builds under this record: AAII loads into `ext_sentiment_weekly` with `available_date`, from AAII's history file, reconciled against five published weeks.
- New loaders, each waiting on an owner action: NAAIM (needs a paid subscription, the owner's choice; the public page shows data three months late) and Cboe put/call (free daily statistics pages from 2019-10-07 and archived CSVs before that; the owner checks Cboe's site terms before the loader runs).
- `aaii_sentiment_survey` and `ext_aaii_sentiment_survey` are dropped once `system.query_log` shows no reader and this record's AAII load passes; `tests/test_populate_schedule.py` and `docs/OPTIONAL_DATA_MODULES.md` change with them.
- Forbidden: storing a sentiment value without `available_date`; reading one by `report_date` in a backtest; a derived column in these tables.
