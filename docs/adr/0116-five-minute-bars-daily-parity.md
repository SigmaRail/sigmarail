# 0116. Five-minute bars are stored once as traded, adjusted on read from the daily row, and rolled up to 65-minute bars

- **Status:** Proposed
- **Date:** 2026-12-13
- **Context doc:** [data-sources.md, Five-minute bars](../architecture/data-sources.md#five-minute-bars) and [INTRADAY_BARS.md](../INTRADAY_BARS.md)
- **Need:** owner request, 2026-12-13, recorded in #1188: intraday bars should carry the same price fields as the daily bars (close, adjusted close, unadjusted close), support the same metrics as daily, roll up to 65-minute bars (six per session) with the same fields and metrics, and be readable through SigmaRail MCP. The owner also asked that the two vendors' bars stop sharing one table's fields with different adjustments, that the existing Sharadar split logic be reused, and that the memory and CPU cost of adjustment be measured before choosing how much to materialize.
- **Cost:** one new raw table of five-minute bars (about the size of the MarketParquet archive, 2.37 billion bars, plus Alpaca's bars after the cutover), one 65-minute table (about one thirteenth of the regular-session five-minute rows), a reconciliation report table, two catalog datasets. No adjusted copy is stored. Populate time is measured in step 1 of the build (rule 9) before the tables are filled.

## Decision

1. **Two layers.** `ext_price_5m` stays the vendor landing table, as delivered ([INTRADAY_BARS.md](../INTRADAY_BARS.md)): both vendors, their own symbols, their own price basis. A new table, `price_5m`, holds one bar per Sharadar ticker and bar start, in the traded (`raw`) basis. Every reader, metric and the 65-minute rollup reads `price_5m`, never the landing table.

2. **One set of bars, split at a recorded cutover.** `price_5m` takes MarketParquet's bars for every session on or before the cutover session and Alpaca's consolidated-feed bars (`feed = 'sip'`, `adjustment = 'raw'`) only for sessions after it:

   | Source | Sessions |
   |---|---|
   | MarketParquet, un-adjusted by rule 3 | on or before the cutover |
   | Alpaca, consolidated feed | after the cutover |

   - **The cutover** is MarketParquet's last loaded session (2026-11-27 for the current download), taken from `ext_price_5m_load_log` when the archive load completes and recorded with the date it was set. Promotion reads the recorded value; nothing computes it on the fly. It changes only when another archive download is loaded and the record is updated.
   - **Overlap is ignored by policy.** Alpaca bars for sessions on or before the cutover stay in `ext_price_5m` but are never promoted, read or used to fill anything. A session the archive lacks before the cutover stays a gap, listed in the report. Deleting those Alpaca rows from `ext_price_5m` is a possible later step for the owner to decide, not part of this record.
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

MarketParquet wins where both vendors have a session (owner, 2026-12-13): it is the purchased history, Alpaca supplies updates after it, and one set of data, split at one recorded date, keeps a ticker's history on one vendor's data from 2000 to the cutover, with no rule that picks between vendors session by session. Prices from the two vendors agree within a cent on 99.99% of regular-session bars (data-sources.md, measured 2026-11-30), so the choice mainly decides volume.

Adjusting on read reuses the split logic Sharadar has already applied. `daily_prices` carries `close`, `closeadj` and `closeunadj` for every ticker and date, kept current by the nightly populate and, for rows older than the subscription's five-year window, by `splice_price_history.py`. Their ratios are the adjustment factors, so intraday prices can't drift from the daily ones. The alternatives cost more:

- **A stored adjusted copy, rewritten after each split**, the way `splice_price_history.py` rescales old `sep`/`sfp` rows. Every split would rewrite a ticker's whole five-minute history, and fully adjusted prices change after every cash dividend, which some ticker pays every night ([ADR 0032](0032-refresh-from-action-date.md)). The daily splice already had to write in windows to stay under ClickHouse's partitions-per-insert limit (#394) on tables far smaller than 2.37 billion rows.
- **Factors built by walking ACTIONS**, as the customized LEAN runtime builds its factor files (#67; per `trading_lab/scripts/lean_backtest_composite.py`, the files come from its ClickHouse data provider, whose code is outside this repository). That would re-derive what Sharadar already publishes in `closeadj`, and could disagree with it. LEAN keeps its own factor files; this record doesn't change them. ACTIONS splits are used only to undo MarketParquet's download-time adjustment (rule 3), where no daily ratio applies.
- **Alpaca wherever both vendors have a session.** Its volume matches Sharadar's daily volume (median ratio 1.00), while MarketParquet's covers 95% in 2016 and 78% in 2026. Not chosen: it would switch a ticker's history from one vendor to the other around 2016, and the owner wants one set of data, consistent with the rest of the MarketParquet history.
- **Choosing the source per session by the reconciliation checks**, or falling back to Alpaca when a MarketParquet session fails them. Not chosen for the same reason: a ticker's history would alternate between vendors from session to session.
- **Filling gaps in the archive from Alpaca.** Not chosen: it is the same mixing, inside the MarketParquet years.
- **Choosing the source on every read** from `ext_price_5m`. Each query would scan both vendors and resolve precedence and symbols, and the result could change as rows merge, since the table is a `ReplacingMergeTree` read with `FINAL` for exact counts.

The open, close and range checks are cheap, use only the daily row already joined for the factor, and catch the failures that matter: a corporate action in one source but not the other shows at the open, missing bars at the close, and a wrong security in the range.

Metrics are computed at query time first because storing them means storing adjusted levels, which brings back the rewrite cost above, and nobody yet knows which intraday metrics research will use.

## Consequences

- New schema under `src/sigmarail/sql/extensions/intraday/`: `price_5m`, `price_65m` and the reconciliation table, each with an entities file. A promotion step after the nightly Alpaca load fills the latest sessions; a one-time backfill promotes history after the measurement in rule 9.
- Volume in `price_5m` is incomplete for MarketParquet sessions in recent years: 95% of Sharadar's daily volume in 2016 and 78% in 2026 (data-sources.md, measured 2026-11-30). Volume-based metrics (volume averages, dollar volume, relative volume) on five-minute and 65-minute bars read low by that much for those sessions, and step at the cutover, where the source changes to Alpaca. This is a known cost of rule 2.
- `ext_price_5m` is unchanged and remains the only table the loaders write. Whether its rows can be pruned once promoted is not decided here.
- The 15:45 calibration and comparison work (#1184, #1185, [ADR 0115](https://github.com/SigmaRail/sigmarail/pull/1182), proposed) reads `price_5m`, so it inherits one source per session and the reconciliation.
- Readers never adjust five-minute prices themselves; rule 5 is the only route, as `as_raw` is for daily prices.
- Forbidden: storing a split-adjusted or fully adjusted five-minute price; mixing vendors within a ticker's session; filling an unknown factor with 1.

## What this record rests on

Read on `main` on 2026-12-13: `src/sigmarail/sql/extensions/intraday/schema.sql` (`ext_price_5m`, `ext_price_5m_load_log`, `ext_alpaca_market_calendar`), `src/sigmarail/intraday_bars.py` (loaders, `SymbolHistory`, Alpaca `asof` requests), `src/sigmarail/sql/schema/007-schema-daily_prices.sql`, `src/sigmarail/sql/schema/02-schema-daily_metrics.sql`, `src/sigmarail/splice_price_history.py` and `trading_lab/scripts/lean_backtest_composite.py`. Checked live in SigmaRail MCP on 2026-12-13: no catalog entry for `ext_price_5m` (`unknown_dataset`), and 73 datasets in `sigmarail.core`, none intraday. Coverage, volume and agreement figures come from data-sources.md (measured 2026-11-30), not from a fresh read of the tables.

## Open questions

- **Spin-offs.** MarketParquet's prices differ from Alpaca's by a constant factor for stocks that later spun off a business (GE 0.623, DD 0.418, IBM 0.956 and others, data-sources.md). Rule 3 leaves those sessions out, and rule 2 takes no Alpaca bars on or before the cutover. Either ACTIONS spin-off records can undo the factor, or those sessions stay out.
- **Gaps in the archive.** How many ticker sessions before the cutover MarketParquet lacks; under rule 2 they stay gaps. Not read live for this record.
- **Alpaca loads before the cutover.** The Alpaca loader still fetches sessions the archive covers, which rule 2 never uses. Whether to stop those loads, and whether to delete the rows already loaded, is left to the owner.
- **Fully adjusted rounding.** Sharadar rounds `closeadj` ([ADR 0032](0032-refresh-from-action-date.md) rule 2), so `closeadj ÷ closeunadj` is coarse for low-priced tickers. Whether that matters at five-minute resolution is part of the measurement.
- **The current session.** A provisional session (factor 1) is right until the next action takes effect. Whether live intraday reads need anything more is left to the live-decision work (#819).
