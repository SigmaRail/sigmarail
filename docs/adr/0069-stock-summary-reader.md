# 0069. One reader returns a stock's stored summary as of a date, for one ticker or a list

- **Status:** Proposed
- **Date:** 2026-12-07
- **Context doc:** [system-architecture.md](../architecture/system-architecture.md), sections 2 and 4; [0029](0029-application-boundaries.md), [0003](0003-three-valued-logic.md), [0021](0021-source-field-names.md)
- **Need:** product-spec answer 9 (#33 M3): the MVP strategy is "monitored in Studio", which means reading each holding's and candidate's current facts. Today that read is `/api/screens/stock-overview` in retiring `studio/` code: about 14 queries and 1000 days of history per symbol, which shows 0 for unloaded values and holds the backend's workers (#457, #420). [#507](https://github.com/SigmaRail/sigmarail/issues/507)
- **Cost:** no tables or populate time. One service function, one GraphQL field, one Apollo operation; one indexed read per source table per request

## Decision

1. **One operation.** `sigmarailStockSummaries(tenantId, tickers: [String!]!, asOfDate)` returns one entry per requested ticker, in request order, for 1 to 100 tickers. A single ticker is a list of one. It is one function in `apps/sigmarail_bridge` calling a query in `src/sigmarail`, exposed as the Apollo operation `GetSigmaRailStockSummaries`. Studio's summary panel and Watchlists call it; nothing new goes in `studio/`.
2. **Stored facts only, by source name** (0021; GraphQL camel-cases them, as `sigmarailStockSnapshot` does). Each group reads its table's latest row with `date <= asOfDate` and no older than 31 days, and returns that row's `date`:

| Group | Table | Fields (unit) |
|---|---|---|
| Identity, price | `screener_price_tech_daily` | `company_name`, `sector`, `industry`; `close` (price) |
| Relative strength | same | `rs_rating`, `rs_rating_1m/3m/6m/12m` (percentile 0–100) |
| Returns | same | `perf_5d/1m/3m/6m/1y` (fraction, split-adjusted `close`); `perf_ytd` (fraction, below) |
| Technicals | same | `sma50d`, `sma200d` (price); `atr_14_pct` (percent, 1.5 = 1.5%); `price_vs_52w_high` (percent of the high); `volume`, `avg_vol_50d` (shares); `minervini_tt_score_full` (count of criteria); `stage_code` (token) |
| Ratings | `screener_ratings_daily` | `technical_rating`, `setup_quality_rating`, `growth_rating`, `overall_score` (score 0–100) |
| Fundamentals | `screener_fundamentals_daily`, `daily_valuation` | `mrt_epsdil` (USD per share); `arq_eps_growth_yoy`, `arq_revenue_growth_yoy`, `mrt_grossmargin`, `mrt_netmargin`, `mrt_roe` (fraction); `marketcap` (USD millions); `pe`, `ps` (ratio) |
| Last earnings | `ext_analyst_estimates_screener_estimates_daily` | `eps_last_surprise_pct` (fraction of the estimate) |

3. **One new computation.** `perf_ytd = close / close at the last session before 1 January of the as-of year − 1`, on the same split-adjusted `close` as the other `perf_` fields so the row compares; computed in the reader's SQL, not stored.
4. **No data is NULL** (0003). A group with no row in its window is NULL with its `date` NULL; a NULL column stays NULL. The reader never turns a stored value into NULL or a NULL into 0. Each entry carries `availabilityStatus` with `sigmarailStockSnapshot`'s values for the price group, and an unknown or malformed ticker is an entry with status `no_data`, not an error for the whole list.
5. **Left out:** next earnings date (not stored), price history and sparklines (the chart readers serve them), the volume-to-average ratio (both facts are returned; the panel divides), and any rating or field not listed above.

## Why

The data exists with good coverage, but `sigmarailStockSnapshot` returns 11 fields and scans the ticker's whole history (320 ms, 2.7M rows), and stock-overview reads years of history to fill one row. Every table above is ordered by `(ticker, date)`, so a bounded as-of read is one indexed lookup per table (72 ms for one ticker in the #507 consult). One list operation serves the panel's one ticker and a watchlist's many without a request per symbol. Per-group dates show a lagging source: on 2026-12-07 the estimates table ended 2026-11-30 while the others ended 2026-12-04.

## Consequences

- Target on production: one ticker well under 300 ms, 100 tickers under a second, with no read before `asOfDate − 31 days` except `perf_ytd`'s one prior-year close.
- `sigmarailStockSnapshot` stays as it is; retiring it is a removal for the owner (0066).
- Ratings, fundamentals, `minervini_tt_score_full` and `eps_last_surprise_pct` still store 0 where data is missing (#508). The reader returns them as stored; #508 fixes the source, and until it lands a 0 in those fields can mean missing.
- Units follow the table above until the field catalog records them (#393); the build checks each against its transform's SQL.
