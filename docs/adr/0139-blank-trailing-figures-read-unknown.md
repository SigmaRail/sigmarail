# 0139. A trailing-year figure the source left blank reads unknown, never 0, and has no rank

- **Status:** Accepted (owner, 2026-12-22, [#1346](https://github.com/SigmaRail/sigmarail/issues/1346)). Redefines a stored 0 in the `art_*` and `mrt_*` fields below and the ranks in rule 3; the owner's yes for each is quoted under Need ([0066](0066-contract-changes-and-principles.md) rule 5).
- **Date:** 2026-12-22
- **Context doc:** [data-sources.md](../architecture/data-sources.md), SF1: fundamentals. Applies [0003](0003-three-valued-logic.md); refines [0105](0105-fundamentals-on-their-filing-date.md) rule 1.
- **Need:** the owner: "in the existing trailing-year fields, a zero that only means "the source has no figure" reads unknown. This changes the results of some saved screens and some profitability ratings." ([#1346](https://github.com/SigmaRail/sigmarail/issues/1346#issuecomment-7957169277)). For ranks: "where a trailing-year value is unknown instead of a false zero, the stock gets no rank for that measure" ([#1346](https://github.com/SigmaRail/sigmarail/issues/1346#issuecomment-7964645336)).
- **Cost:** no source load and no new column. About 2.6 million stored zeros become NULL in `art` and `mrt`, and the figures computed from them (*measured* on `sf1`, before the ticker gate). One rebuild of eleven tables, in this order: `art`, `mrt`; `art_derived`, `mrt_derived`; `art_derived_restated`; `daily_fundamentals`, `daily_fundamentals_restated`; `screener_fundamentals_daily`; `screener_ratings`; `screener_ratings_daily`, `screener_forecast_models_daily`. About 2 hours (their last rebuilds, 2026-12-21, add up to 120 minutes), peak memory 3.2 GiB, and 10.1 GiB of disk until the previous tables are dropped (*measured*). Recomputing stored screen results comes on top, *not measured*. Upkeep: the tests stay for good in two views, and a trailing-year field added later needs its own row below and a pair of tests.

## Decision

1. **The test.** `sf1` stores most of the source's blanks as 0 and keeps them only in eight Nullable columns (`revenueusd`, `netinccmnusd`, `ebitusd`, `ebitdausd`, `equityusd`, `debtusd`, `ev`, `marketcap`). A stored 0 in an `art_*` or `mrt_*` field reads unknown when its row below holds. Any other 0 is served, and a value other than 0 is never changed.

| Field | A 0 is unknown when |
|---|---|
| `revenue` | `revenueusd` is blank |
| `gp` | `revenueusd` is blank, or `revenue` isn't equal to `cor` (inferred: `gp` is `revenue` less `cor`) |
| `grossmargin` | `revenueusd` is blank, or `revenue` is 0, or `gp` is 0 and `revenue` isn't equal to `cor` |
| `netinccmn`; `ebit`; `ebitda` | `netinccmnusd`; `ebitusd`; `ebitdausd` is blank |
| `netmargin` | `netinccmnusd` or `revenueusd` is blank, or `revenue` is 0 |
| `epsdil` | `netinccmnusd` is blank; or there are no shares (a `sharefactor` of 0 is a blank factor: no shares); or `netinccmn` isn't 0 and, divided by the shares, comes to 0.005 or more either way (inferred). Shares are `shareswadil`, or `shareswa` when that is 0, times `sharefactor` |
| `roe`; `roa`; `roic` | `netinccmnusd` (`roic`: `ebitusd`) is blank, or the average it divides by (`equityavg`; `assetsavg`; `invcapavg`) is 0 |
| `equityavg`, `assetsavg`, `invcapavg` | always |
| `de` | `equityusd` is blank or `equity` is 0 |
| `ncfo` | `ncfo`, `ncfi` and `ncff` are all 0 (inferred: the cash-flow fields have no dollar column) |
| `capex` | those three are all 0, or `fcf` isn't equal to `ncfo` (inferred: the source leaves `fcf` blank whenever `capex` is) |
| `fcf` | those three are all 0, or `ncfo` + `capex` isn't 0 (inferred) |
| `depamor` | `ebitdausd` or `ebitusd` is blank, or `ebitda` and `ebit` differ by more than the largest of 1,000 and one millionth of `assets` and of `revenue` (inferred) |

2. **Where.** The tests run in the `art` and `mrt` views and read the source's columns as `sf1` holds them. Every figure computed from these fields follows: ratios, growth, cash posture and ratings read unknown where their input does. No trailing figure is built from quarters. Every other field of `art` and `mrt`, `currentratio` included, and every quarterly and annual table is unchanged.
3. **Ranks.** The industry and sector ranks of `roa`, `roe`, `roic` and `capex_to_ocf` in `mrt_derived`, and of `capex_to_ocf` in `art_derived_restated`, rank known values only. An unknown value has no rank and isn't counted among its peers. Today it is placed last and so ranks highest. This holds for every unknown in those five ranks, not only the new ones: a `capex_to_ocf` that is unknown today because `ncfo` is 0 loses its rank too (56,552 `mrt_derived` rows), and its peers' ranks move.
4. **Other readers, in the same change.** The stock page keeps hiding the trailing-year ratios it hides today: its check for trailing sales of 0 beside a quarter with sales must also fire when `mrt_revenue` is unknown, or the rows it hides now would show a ratio again. Ratings keep their formulas: an unknown input makes the rating unknown. `profitability_rating` carries that into `fundamental_composite`, `overall_score` and `classification`; `high_growth_momentum_rating`, which reads the two margins, is in none of them. `screener_forecast_models_daily` keeps its values, since it already treats a 0 `mrt_roe` or `mrt_epsdil` as it treats NULL, and is rebuilt because its inputs' fingerprints change ([0068](0068-lineage-fingerprints.md)). Screens and strategies follow 0003 with no change.
5. **Saved work.** Saved screens and strategies keep their definitions. Stored screen results on rewritten dates are recomputed ([0051](0051-stored-screen-membership.md) rule 6), so members can change. Past backtests keep their captured inputs ([0014](0014-run-input-capture.md)) and their evidence status; one that read a changed field isn't cited for a new decision (0105 rule 8). The Lead lists the affected screens, strategies and tickers for the owner before the merge.

## Why

- **The stored rows can be repaired, and a download couldn't do it.** The source serves only the last five years, so 83% of `sf1` can never be loaded again with its blanks. In all 1,462,427 trailing-year rows, no value other than 0 of `revenue`, `gp`, `ebit`, `ebitda`, `roe`, `roa` or `roic` sits beside a blank marker.
- **Each test was checked against the source's own blanks,** in the 2,165 as-reported and 2,330 restated trailing filings kept from the nightly loads since 2026-11-27. No test misses a blank. `capex`: 387 blanks and 342 written zeros as reported, 337 and 348 restated, none missed and none hidden. Older filings can't be checked this way.
- **0 alone is not a blank,** and sales can't be the test for profit: 15,020 `art` rows since 2021-09-30 have sales of 0 that the source wrote, and some companies file sales with blank profit lines.
- **Cash flow at 0 beside a filed profit is still a blank.** A test that also asked for a blank `netinccmnusd` left 11,235 false `capex` zeros in `art` and 10,056 in `mrt`. Of 99,607 stored `capex` zeros in `art`, 65,445 now read unknown and 34,162 are served; in `mrt`, 61,354 of 96,166.
- **A margin on sales of 0 is the source's blank, not a written 0.** In the checked filings every stored `grossmargin` of 0 was blank at the source (469 and 454), 292 and 283 of them beside written sales of 0; `netmargin` the same (465 of 466 and 457 of 460 blank, the written zeros all beside filed sales, and served). Without the `revenue` is 0 clause about 30,000 false zeros per margin and table would stay. A `grossmargin` of 0 beside a `gp` other than 0 is served: it is the margin to the three decimals the source stores (75 `art` and 96 `mrt` rows, `gp` under 0.0005 of `revenue` in each). None of those rows is in the kept filings, but there the source gives the margin, to at most three decimals, in every row with both `gp` and `revenue` filed and not 0 (1,696 as reported and 1,876 restated), and never leaves it blank.
- **Three tests hide a written 0, and say so.** `epsdil` hides 5 of 7 written zeros as reported and 10 of 13 restated: each contradicts its own row, whose profit divided by its shares is 0.009 or more either way. A wider limit would serve false zeros instead (the smallest blank it would miss is at 0.0056). `epsdil` beside a blank `sharefactor` reads unknown whatever the source wrote, since no factor is assumed (21 `art` and 563 `mrt` zeros beside a filed profit). `depamor` hides one, where the source wrote 0 but left `ebit` and `ebitda` blank. The three averages hide any written 0; the checked filings have none.
- **Ratings, 2026-12-18:** 209 of 5,176 companies lose `profitability_rating`, up to 5 lose `high_growth_momentum_rating`, and up to 11 of 1,985 lose the composite, score and classification.

## Consequences

- Tests are synthetic, fail first, and come in pairs: each row of the table has a blank that reads unknown beside a written 0 that stays 0. Also: an unknown value has no rank and isn't counted; each rating with one unknown input; the stock page with `mrt_revenue` unknown and `mrt_roe` known.
- Checked on staging before the merge: every changed value was a 0, a rank, or a figure computed from one; `currentratio` and all quarterly and annual fields are unchanged; every ticker whose rating changed is listed.
- On landing: the views' declared `reads`, field text ([0082](0082-field-and-action-text.md)), data-sources.md (its "a field SF1 leaves empty is NULL" is true only for the fields above, and its "A reported zero stays 0" gains the three exceptions named under Why), contracts.md and the generated files.

## Later

Not decided here; each needs its own yes from the owner. #1346 stays open for them.

- `art_currentratio` and `mrt_currentratio` where the balance sheet isn't split: 856 companies would lose `health_rating`, far more than the owner was told.
- Blanks in quarterly, annual and most-recent-quarter fields, their margins on sales of 0, their ranks (which still place an unknown highest), and any reload of `sf1`: the reload design isn't ready, because it must never replace rows the source no longer serves.
- The two three-year growth fields that are NaN; a P/E or P/S of 0, and the EPS surprise, which don't read `sf1` (#1341).
- The 8% growth `screener_forecast_models_daily` fills in for a missing `mrt_roe`.
- Cash-flow fields all 0 beside a filed `ncfi` or `ncff` (203 `art` and 173 `mrt` rows): 84 and 55 of them don't add up to `ncf` and may be blanks; not tested against the source.
