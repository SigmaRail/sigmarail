# 0116. Five-minute bars are stored once as traded, adjusted on read from the daily row, and rolled up to 65-minute bars

- **Status:** Proposed
- **Date:** 2026-12-13
- **Context doc:** [data-sources.md, Five-minute bars](../architecture/data-sources.md#five-minute-bars) and [INTRADAY_BARS.md](../INTRADAY_BARS.md)
- **Need:** owner request, 2026-12-13, recorded in #1188: intraday bars should carry the same price fields as the daily bars (close, adjusted close, unadjusted close), support the same metrics as daily, roll up to 65-minute bars (six per session) with the same fields and metrics, and be readable through SigmaRail MCP. The owner also asked that the two vendors' bars stop sharing one table's fields with different adjustments, that the existing Sharadar split logic be reused, and that the memory and CPU cost of adjustment be measured before choosing how much to materialize. Owner decision, 2026-12-13: one set of data, split at a cutover on 2016-01-04, with Alpaca's consolidated feed from then on (rule 2); recorded with the backfill it needs in #1192.
- **Cost:** one new raw table of five-minute bars (about the size of the MarketParquet archive, 2.37 billion bars, less MarketParquet's sessions from the cutover on, plus Alpaca's bars from 2016), one 65-minute table (about one thirteenth of the regular-session five-minute rows), a reconciliation report table, two catalog datasets. No adjusted copy is stored. Populate time is measured in step 1 of the build (rule 9) before the tables are filled.

## Decision

1. **Two layers.** `ext_price_5m` stays the vendor landing table, as delivered ([INTRADAY_BARS.md](../INTRADAY_BARS.md)): both vendors, their own symbols, their own price basis. A new table, `price_5m`, holds one bar per Sharadar ticker and bar start, in the traded (`raw`) basis. Every reader, metric and the 65-minute rollup reads `price_5m`, never the landing table.

2. **One set of bars, split at a recorded cutover.** `price_5m` takes MarketParquet's bars for every session before the cutover session and Alpaca's consolidated-feed bars (`feed = 'sip'`, `adjustment = 'raw'`) for the cutover session and every session after it:

   | Source | Sessions |
   |---|---|
   | MarketParquet, un-adjusted by rule 3 | before the cutover |
   | Alpaca, consolidated feed | from the cutover on |

   - **The cutover** is 2016-01-04, the first session of 2016, where Alpaca's consolidated-feed history starts. It is recorded with the date it was set, and promotion reads the recorded value; nothing computes it on the fly. Before it is recorded, the Alpaca backfill (#1192) must have loaded the sessions from 2016-01-04 on, and the load log must show 2016-01-04 complete. If Alpaca lacks that session, the cutover is the first complete Alpaca session after it, and the record says so.
   - **Overlap is ignored by policy.** MarketParquet bars for sessions from the cutover on stay in `ext_price_5m` but are never promoted, read or used to fill anything. A session Alpaca lacks after the cutover, or the archive lacks before it, stays a gap, listed in the report. Deleting the overlapping MarketParquet rows from `ext_price_5m` is a possible later step for the owner to decide, not part of this record.
   - The source is a column (`source`), so every bar keeps its provenance.

3. **MarketParquet is un-adjusted on promotion.** Its prices are split-adjusted as of the download (`adjusted_as_of`). Let F be the product of the Sharadar ACTIONS `split` factors (shares after ÷ shares before) effective after the bar's session and on or before `adjusted_as_of`. The promotion multiplies the bar's prices by F and divides its volume by F, then checks the result against the daily row (rule 6). A session whose un-adjusted prices miss the daily row by a constant factor (the spin-off case in data-sources.md) fails rule 6 and is left out until the open question on spin-offs is settled.

4. **Ticker mapping.** `price_5m` is keyed by Sharadar ticker, the key of `daily_prices`, so the factor in rule 5 is a plain join. Alpaca bars are requested with `asof` set to the session (already done by `load_alpaca_session`), so their symbol is the symbol traded that day. MarketParquet symbols are walked back to the session's symbol by `SymbolHistory.symbol_on` in `intraday_bars.py`. The session symbol maps to the Sharadar ticker that `daily_prices` carries for that date, following ACTIONS `tickerchangefrom`/`tickerchangeto` and Sharadar's numeric suffix for reused tickers ([ADR 0024](0024-price-history-renames.md)). A bar whose symbol maps to no ticker, or to more than one, is not guessed: the session is left out and listed in the report.

5. **Adjustment happens on read, from the daily row.** Splits and dividends take effect at the ex-date's open and never change within a session, so one factor per ticker and session adjusts every bar of that session:

   - split-adjusted price = raw × `close ÷ closeunadj`
   - fully adjusted price = raw × `closeadj ÷ closeunadj`
   - split-adjusted volume = raw volume × `closeunadj ÷ close`

   All three ratios come from that ticker's `daily_prices` row for the session. This is the same rule `daily_metrics` already uses to derive `openadj`, `highadj` and `lowadj` from `closeadj ÷ close`, and the same per-row ratio [ADR 0043](0043-as-raw-conversion.md) uses for `as_raw`. When Sharadar restates a ticker, the daily row changes and every intraday read follows it, with nothing to rewrite. A session newer than the latest daily row has factor 1 and its rows are marked `provisional`, since no action can yet apply after it. A session with no daily row has an unknown factor, so its adjusted fields are NULL ([ADR 0003](0003-three-valued-logic.md)), never the raw price.

6. **Reconciliation is a quality report; it never switches source.** For each ticker and session, the bars from its source under rule 2, regular session only (from `ext_alpaca_market_calendar`'s open to its close), are compared with the unadjusted daily row:

   | Check | Bars | Daily row (unadjusted) | Catches |
   |---|---|---|---|
   | Open | first bar's `open` | `open × closeunadj ÷ close` | a split or dividend that one source applied and the other didn't, since the ex-date gap appears at the open |
   | Close | last bar's `close` | `closeunadj` | missing late bars, wrong security |
   | Range | max `high`, min `low` | `high`, `low`, each × `closeunadj ÷ close` | bars outside the day's range: a wrong symbol, a bad bar, a wrong factor |

   Volume is not a check for MarketParquet sessions. Its intraday bars count fewer trade types than the consolidated tape, by a rule its source does not publish (see Why), so their sum is expected to fall short of the daily volume by a varying amount. For Alpaca sessions the report records the session's bar volume ÷ the daily row's unadjusted volume as information, not as a pass or fail.

   The open and close compare a trade with the official auction price, so they pass within a tolerance, not exactly. Bars' high and low must lie on or inside the daily high and low, within the same tolerance. The tolerances are measured, not assumed: the first reconciliation run over 2024 sessions sets them at the 99th percentile of the gaps it finds, and they are stored, versioned, with every report. Every session's result (source, each gap, pass or fail, reason) goes to a reconciliation table, which is also the coverage report in rule 10. A session that fails is left out of `price_5m` and listed; the other vendor's bars never replace it.

7. **The 65-minute rollup.** `price_65m` aggregates `price_5m`'s regular-session bars into six bars anchored at the session open: 09:30, 10:35, 11:40, 12:45, 13:50 and 14:55 New York time, each 65 minutes. On an early close (`session_close_utc` in `ext_alpaca_market_calendar`), the last bar ends at the close and is shorter; a `minutes` column states each bar's length, and bars that would start after the close don't exist. Pre-market and after-hours bars stay in `price_5m` and enter no 65-minute bar. Like `price_5m`, the rollup is stored raw and adjusted on read by rule 5, so a split rewrites nothing.

8. **Metrics, first at query time.** The metrics computed on daily bars (`daily_metrics`, `daily_metrics_derived` and the tables built on them) are made available on `price_5m` and `price_65m` by evaluating them in queries over the adjusted bars, with windows counted in bars instead of sessions, the way [ADR 0039](0039-history-functions.md)'s history nodes count sessions. Nothing is stored in this step. A stored 65-minute metrics table is built only if the measurement in rule 9 shows query-time metrics are too slow for the research that needs them. If built, it stores adjusted levels, so it refreshes a restated ticker by the populate's lineage rules ([ADR 0068](0068-lineage-fingerprints.md)).

9. **Measure before filling.** The build starts with a measurement, on a sample of tickers, and reports it before `price_5m` and `price_65m` are filled for all history:
   - how many ACTIONS splits and dividends a year touch tickers with five-minute bars, which is how many ticker histories a stored adjusted copy would rewrite;
   - query time and memory of reading adjusted bars by rule 5 (join to `daily_prices` on ticker and session) against reading a stored adjusted copy, for 1, 20 and 100 tickers over 60 sessions;
   - the time to promote one month of sessions through rules 2 to 6.
   If the read-time join is too slow at that scale, a later record decides what to store. This record does not.

10. **Read access in SigmaRail MCP, read-only.** `price_5m`, `price_65m` and the reconciliation table are registered in the catalog module that SigmaRail MCP reads today (`sigmarail.core`, the only module `GetSigmaRailCoreDatasets` returns), with entity files like `007-schema-daily_prices.entities.yaml`. Each states its grain (ticker, bar start), time semantics (bar start in UTC, `session_date` in New York), lineage (`ext_price_5m`, `daily_prices`, `actions`) and the adjusted fields of rule 5 as derived columns. `GetSigmaRailReadiness` adds, for each, the first and last session, bars per year and the count of sessions left out by rule 6. A query must name its tickers and a session range, within these caps, and gets an error past them, never a truncated result:

    | Dataset | Tickers | Sessions | Rows returned |
    |---|---|---|---|
    | `price_5m` | 20 | 60 | 100,000 |
    | `price_65m` | 100 | 504 | 100,000 |
    | reconciliation | 500 | 504 | 100,000 |

    The caps are starting values, changed by a later record with measurements. Nothing in SigmaRail MCP writes, loads or optimizes these tables.

## Why

`ext_price_5m` was built to keep each vendor's bars as delivered, and it does: from about 2016 the same symbol and time can have a split-adjusted MarketParquet bar and a raw Alpaca bar in the same columns. Every reader would have to pick a source, map symbols and adjust prices itself, and two readers could pick differently. A second table with one bar per ticker, in one basis, makes that choice once.

Prices from the two vendors agree within a cent on 99.99% of regular-session bars (data-sources.md, measured 2026-11-30), so the choice of vendor mainly decides volume, and there Alpaca is right and MarketParquet is short:

| Years | MarketParquet, all hours, % of Sharadar daily volume | Alpaca consolidated feed |
|---|---|---|
| 2008–2013 | 96–99% | not loaded |
| 2014 on | steps down each year | not loaded before 2024-10-31 |
| 2021–2026 | about 87–89% (74–79% in the regular session) | about 99% |

(Read with `docs/research/intraday-volume-by-year.sql` on 2026-12-13, sampled tickers matched to their Sharadar daily rows; data-sources.md measured the same trend on 2026-11-30: 100% in 2008, 95% in 2016, 78% in 2026, against Alpaca's median ratio of 1.00.) MarketParquet documents the cause on its [OHLCV data page](https://marketparquet.com/ohlcv-data) (read 2026-12-13): "The intraday bars count fewer trade types than the consolidated tape", and "Which conditions are left out is the source's bar-building rule, and it is not published." Its daily volume is the consolidated total, and it is not built from the minute bars: over 2,108 US stocks (measured 2026-10-28), daily volume is 1.07 to 1.53 times the sum of the same session's one-minute volume (10th to 90th percentile), median 1.30. For AAPL on 2024-01-03 the regular-session minutes sum to 37,331,553 shares, all minutes to 46,105,155, and the daily bar to 58,414,500. The closing auction prints in the 16:00 bar, outside the regular session. So MarketParquet's intraday volume is consistent with itself but is a different measure from consolidated volume, and the gap cannot be corrected, since the excluded conditions are unknown.

Alpaca's free plan serves consolidated-feed history from 2016 for requests that end at least 15 minutes in the past ([About Market Data API](https://docs.alpaca.markets/us/docs/about-market-data-api), [Market Data FAQ](https://docs.alpaca.markets/us/docs/market-data-faq)), so Alpaca can cover every session from 2016 at no cost. The owner chose (2026-12-13) one set of data split at one recorded date, with Alpaca from 2016: a ticker's history is on one vendor before the cutover and the other after it, with no rule that picks between vendors session by session, and volume from 2016 on agrees with Sharadar's.

Adjusting on read reuses the split logic Sharadar has already applied. `daily_prices` carries `close`, `closeadj` and `closeunadj` for every ticker and date, kept current by the nightly populate and, for rows older than the subscription's five-year window, by `splice_price_history.py`. Their ratios are the adjustment factors, so intraday prices can't drift from the daily ones. The alternatives cost more:

- **A stored adjusted copy, rewritten after each split**, the way `splice_price_history.py` rescales old `sep`/`sfp` rows. Every split would rewrite a ticker's whole five-minute history, and fully adjusted prices change after every cash dividend, which some ticker pays every night ([ADR 0032](0032-refresh-from-action-date.md)). The daily splice already had to write in windows to stay under ClickHouse's partitions-per-insert limit (#394) on tables far smaller than 2.37 billion rows.
- **Factors built by walking ACTIONS**, as the customized LEAN runtime builds its factor files (#67; per `trading_lab/scripts/lean_backtest_composite.py`, the files come from its ClickHouse data provider, whose code is outside this repository). That would re-derive what Sharadar already publishes in `closeadj`, and could disagree with it. LEAN keeps its own factor files; this record doesn't change them. ACTIONS splits are used only to undo MarketParquet's download-time adjustment (rule 3), where no daily ratio applies.
- **The cutover at MarketParquet's last session** (2026-11-27), as an earlier draft of this record had it. It keeps the most history on one vendor, but every volume figure from 2016 to 2026 would read 11–22% low, and more in the regular session. Not chosen (owner, 2026-12-13).
- **The cutover at 2014**, where MarketParquet's volume starts to fall. Not possible: Alpaca's history starts in 2016.
- **Choosing the source per session by the reconciliation checks**, or falling back to Alpaca when a MarketParquet session fails them. Not chosen for the same reason: a ticker's history would alternate between vendors from session to session.
- **Filling one vendor's gaps from the other.** Not chosen: it is the same mixing, inside one vendor's years.
- **Choosing the source on every read** from `ext_price_5m`. Each query would scan both vendors and resolve precedence and symbols, and the result could change as rows merge, since the table is a `ReplacingMergeTree` read with `FINAL` for exact counts.

The open, close and range checks are cheap, use only the daily row already joined for the factor, and catch the failures that matter: a corporate action in one source but not the other shows at the open, missing bars at the close, and a wrong security in the range.

Metrics are computed at query time first because storing them means storing adjusted levels, which brings back the rewrite cost above, and nobody yet knows which intraday metrics research will use.

## Consequences

- New schema under `src/sigmarail/sql/extensions/intraday/`: `price_5m`, `price_65m` and the reconciliation table, each with an entities file. A promotion step after the nightly Alpaca load fills the latest sessions; a one-time backfill promotes history after the measurement in rule 9.
- Volume in `price_5m` is consolidated volume from the cutover on, matching Sharadar's daily volume. Before it, MarketParquet's volume counts fewer trade types (96–99% of Sharadar's through 2013, falling from 2014), which is a known cost of rule 2. It is consistent within MarketParquet's years, so relative measures (relative volume against a window inside those years, volume profiles, VWAP) can be used there. Absolute volume thresholds (shares or dollar volume per bar or per session) calibrated on one side of the cutover must not be applied to the other, and a volume window that spans 2016-01-04 compares the two measures, so it reads high for up to its length after the cutover. Each bar's `source` column lets a reader tell which measure it holds.
- Promotion reverses MarketParquet's split adjustment for volume as well as prices (rule 3): before a split, MarketParquet divides prices by the split factor and multiplies volume by it. Its OHLCV page gives NVDA on 2024-06-07, before the 10-for-1 split: 412,386,000 shares against about 41.2 million on the tape. The promotion tests assert both directions with such a fixture: prices × F and volume ÷ F.
- The cutover needs Alpaca's consolidated-feed bars from 2016-01-04 to 2024-10-30, which are not yet loaded, and `ext_alpaca_market_calendar` before 2019, which rules 6 and 7 read for session closes and early closes. Both loads, and the calendar-only command they need, are tracked in #1192.
- `ext_price_5m` is unchanged and remains the only table the loaders write. Whether its rows can be pruned once promoted is not decided here.
- The 15:45 calibration and comparison work (#1184, #1185, [ADR 0115](https://github.com/SigmaRail/sigmarail/pull/1182), proposed) reads `price_5m`, so it inherits one source per session and the reconciliation.
- Readers never adjust five-minute prices themselves; rule 5 is the only route, as `as_raw` is for daily prices.
- Forbidden: storing a split-adjusted or fully adjusted five-minute price; mixing vendors within a ticker's session; filling an unknown factor with 1.

## What this record rests on

Read on `main` on 2026-12-13: `src/sigmarail/sql/extensions/intraday/schema.sql` (`ext_price_5m`, `ext_price_5m_load_log`, `ext_alpaca_market_calendar`), `src/sigmarail/intraday_bars.py` (loaders, `SymbolHistory`, Alpaca `asof` requests), `src/sigmarail/sql/schema/007-schema-daily_prices.sql`, `src/sigmarail/sql/schema/02-schema-daily_metrics.sql`, `src/sigmarail/splice_price_history.py` and `trading_lab/scripts/lean_backtest_composite.py`. Checked live in SigmaRail MCP on 2026-12-13: no catalog entry for `ext_price_5m` (`unknown_dataset`), and 73 datasets in `sigmarail.core`, none intraday. Coverage and agreement figures come from data-sources.md (measured 2026-11-30). The year-by-year volume figures come from `docs/research/intraday-volume-by-year.sql`, run on 2026-12-13. Alpaca's plan terms come from its documentation, read on 2026-12-13.

## Open questions

- **Spin-offs.** MarketParquet's prices differ from Alpaca's by a constant factor for stocks that later spun off a business (GE 0.623, DD 0.418, IBM 0.956 and others, data-sources.md). Rule 3 leaves those sessions out, and rule 2 takes no Alpaca bars before the cutover. Either ACTIONS spin-off records can undo the factor, or those sessions stay out.
- **Gaps.** How many ticker sessions MarketParquet lacks before the cutover, and Alpaca lacks after it; under rule 2 they stay gaps. Not read live for this record. Alpaca keys each request to the session's symbol, so securities that are neither in the archive nor listed today are not requested ([INTRADAY_BARS.md](../INTRADAY_BARS.md)); how many of those Alpaca sessions that misses is part of the backfill's check in #1192.
- **MarketParquet rows from the cutover on.** They stay in `ext_price_5m` and rule 2 never uses them. Whether to delete them is left to the owner.
- **Fully adjusted rounding.** Sharadar rounds `closeadj` ([ADR 0032](0032-refresh-from-action-date.md) rule 2), so `closeadj ÷ closeunadj` is coarse for low-priced tickers. Whether that matters at five-minute resolution is part of the measurement.
- **The current session.** A provisional session (factor 1) is right until the next action takes effect. Whether live intraday reads need anything more is left to the live-decision work (#819).
