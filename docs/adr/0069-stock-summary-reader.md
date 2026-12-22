# 0069. One reader returns a stock's summary, filed periods and price bars for one session

- **Status:** Proposed
- **Date:** 2026-12-07, amended 2026-12-22 for [#1344](https://github.com/SigmaRail/sigmarail/issues/1344)
- **Context doc:** [system-architecture.md](../architecture/system-architecture.md), sections 2 and 4; [0003](0003-three-valued-logic.md), [0021](0021-source-field-names.md), [0029](0029-application-boundaries.md), [0105](0105-fundamentals-on-their-filing-date.md), [0135](0135-warrants-and-rights-held-out.md)
- **Need:** product-spec answer 9 (#33 M3): the MVP strategy is "monitored in Studio", which means reading each holding's facts. The owner asked on 2026-12-22 for the stock page and the fields it needs (#1344, Need). [#507](https://github.com/SigmaRail/sigmarail/issues/507)
- **Cost:** no table, schema change or populate. One query module, one GraphQL field with its types, one Apollo operation; about eight indexed reads per page

## Decision

1. **One operation, one ticker.** `sigmarailStockSummary(tenantId, ticker, asOfDate)`: SQL in `src/sigmarail`, one function in `apps/sigmarail_bridge`, one Apollo operation, `GetSigmaRailStockSummary` (principle 8). Each part in the table below, `quarters`, `years` and `bars` is its own nullable field. A part whose query fails is a GraphQL error on that part, never NULLs that read as unknown.
2. **One session.** It is the ticker's latest `screener_price_tech_daily` row on or before `asOfDate` (default: the newest loaded). Every daily part reads that exact `date`; a table with no row for it gives NULLs, never an earlier row. The answer returns `asOfDate` (the session), `requestedAsOfDate`, `latestAvailableDate` (the ticker's), `latestLoadedDate` (any ticker's) and `availabilityStatus` with `sigmarailStockSnapshot`'s values. With no such row, every part, series and bars included, is NULL and the status says why. If the session is over 31 days before the earlier of the requested and newest loaded dates, the status is the new value `no_recent_prices`, ahead of any other, and only the dates and the `names` part are returned.
3. **Stored values, by source name and in the stored unit** (0021). The page converts units; the reader never guesses one. A value is NULL when stored NULL, or when the last column proves the stored value isn't that fact. **Any other stored value is returned, zero included.** "Sessions" counts the ticker's `screener_price_tech_daily` rows up to the session.

| Part | Table | Fields (unit) | Also NULL when |
|---|---|---|---|
| `names` | `screener_price_tech_daily` | `company_name`, `exchange`, `sector`, `industry` | empty text |
| `price` | same | `close`, `sma50d`, `sma200d`, `high_52w`, `low_52w` (USD); `avg_vol_50d` (shares); `atr_14_pct` (percent); `price_vs_52w_high` (percent of the high) | fewer sessions than the window: 50, 200, 252; 15 for `atr_14_pct`, whose first true range has no previous close |
| `strength` | same | `perf_5d`, `perf_1m`, `perf_3m`, `perf_6m`, `perf_1y` (fraction, no dividends); `rs_rating`, `industry_group_rank` (0–100) | — |
| `ratings` | `screener_ratings_daily` | `technical_rating`, `setup_quality_rating`, `growth_rating`, `overall_score` (0–100) | — |
| `valuation` | `daily_valuation` | `marketcap` (USD millions), `pe`, `ps` (ratio) | `marketcap`, `pe`: itself 0. `ps`: 0, and either `marketcap` is 0 or `mrt_revenue` is 0 or NULL (checked on every session, though `mrt_revenue` is not returned) |
| `growth` | `screener_fundamentals_daily` | `arq_revenue_growth_yoy`, `arq_eps_growth_yoy`, `ary_revenue_yoy_growth`, `ary_eps_growth_yoy` (fraction) | — |
| `restated` | same | `mrt_grossmargin`, `mrt_netmargin`, `mrt_roe`, `mrt_roic` (fraction); `mrq_de` (ratio) | the session isn't `latestLoadedDate`. For `mrt_`: `mrt_revenue` is 0 while `arq_revenue` is above 0 (no trailing year); the ratio's own denominator (`mrt_revenue`, `mrt_equityavg`, `mrt_invcapavg`) is 0 |
| `ownership` | `screener_ownership_daily` | `inst_shrholders` (count), `inst_shrholders_qoq_pct` (percent), `inst_calendardate` | no holdings row (`inst_calendardate` 1970-01-01) or 0 holders; the change also when `inst_shrholders_qoq_delta` equals `inst_shrholders` (no earlier quarter) |

4. **Filed periods.** `quarters` and `years` are the 12 and 10 latest `reportperiod`s in `arq` and `ary` (`FINAL`), oldest first, by 0105 rule 2: only filings dated before the session, and each period's latest such filing. So the ticker gate (0135) applies. Each has `reportperiod`, `datekey` (the filing date, `arq.date`), `revenueusd`, `epsdil_usd`, `grossmargin` and `netmargin`. The dollar figures come from the same filing's `sf1` row (also `FINAL`; same ticker, dimension, `date` and `reportperiod`). `epsdil_usd` is new: `epsdil / fxusd`. It is the one EPS basis: diluted, as filed, in dollars, on today's split basis like the prices. NULL: `revenueusd` when stored NULL; `epsdil_usd` when `fxusd` is 0, or `epsdil` and `shareswadil` are both 0; the margins when `revenue` is 0. No filing yet is an empty list.
5. **Price bars.** `bars(sessions)`, required, 1 to 1,500, reads that many price rows ending at the session: `date`, `open`, `high`, `low`, `close`, `volume`, `sma50d`, `sma200d`, `ema21d`, `avg_vol_50d`, `rs_rating` from `screener_price_tech_daily`, and `spy_close` (SPY's `close` that session). A row with a NULL or 0 open, high, low or close gives no bar. Each bar's averages follow rule 3, counting sessions up to that bar; a NULL `ema21d` stays NULL. No forecast bars.
6. **Not in this schema yet.** Not stored: industry figures (#1342, #1345), five-year growth (#1339), interest cover, cash and debt (#1338). Stored, but their use is not settled: `pb`, `evebit`, `evebitda`, `ev` (#1341). Stored and not drawn in the first build: `art_roic`, `art_fcf_margin`, `arq_currentratio` and the three-year growth fields. The page shows "not available" because the field doesn't exist, never because a value is NULL. Each is added later by its own issue; the last group stays with #507. **Dropped from this record:** the ticker list for watchlists, `perf_ytd`, and fields the page doesn't draw; a watchlist reader is its own record.

## Why

Today's readers take the latest row however old, fill gaps with other figures and guess units (#1347). The earlier rule, never turn a stored value into NULL, would serve known falsehoods: on 2026-12-18, `mrt_roe` was 0 on all 137 stocks whose trailing sales were 0 beside a quarter with sales. Turning every 0 into unknown would hide facts: 153 stocks had `ps` 0 with real sales, because the source rounds to one decimal. So the reader drops only what a second stored fact disproves. A rounded `pe` of 0 has lost its sign, so it can't say profit or loss. The `sf1` join is needed because `arq` and `ary` hold revenue and EPS in the reporting currency with no rate (TSM's are in Taiwan dollars).

## Consequences

- Stored data still needs its fixes, because screens read it: partial windows (#725) and trailing zeros (#1346). Each removes its condition here. Zeros no second fact disproves are returned until then.
- Each condition in rule 3 has a test on synthetic rows, with a genuine zero beside it that is returned.
- `sigmarailStockSnapshot` is unchanged; retiring it is a removal for the owner (0066). Nothing new goes in `studio/`.
