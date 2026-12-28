# 0152. One five-minute dataset, split-adjusted from the daily row, joins the two vendors at 2016-01-04

- **Status:** Proposed
- **Date:** 2026-12-27
- **Context doc:** [data-sources.md, Five-minute bars](../architecture/data-sources.md#five-minute-bars). Replaces the unmerged drafts 0116 ([#1189](https://github.com/SigmaRail/sigmarail/pull/1189)) and 0117 ([#1194](https://github.com/SigmaRail/sigmarail/pull/1194)). 0116 was parked on 2026-12-21, not rejected: it waited for a size measurement and was not on the path of the database work then under way.
- **Need:** owner, 2026-12-27: "One joined, correctly adjusted 5-minute dataset." The owner's requirements of 2026-12-13 are on [#1188](https://github.com/SigmaRail/sigmarail/issues/1188). [product-spec.md](../architecture/product-spec.md) row 2 times entries and exits on five-minute bars.
- **Cost:** one table, `price_5m`, and one view, `price_65m`. **Not measured:** size, build time and rebuild time. For scale, `ext_price_5m` holds 3.66 billion rows in 51 GiB, and `price_5m` keeps one vendor per session, so it has fewer rows.

## Decision

1. **Landing table unchanged.** `ext_price_5m` keeps each vendor's bars as delivered. `price_5m` is built from it: one row per security and bar start, 04:00 to 20:00 New York time. The build reads the landing table deduplicated: on 2026-12-27 some sessions still held unmerged repeats (2026-11-30 had each bar twice).
2. **One vendor per session** (owner, 2026-12-13). MarketParquet before 2016-01-04; Alpaca's consolidated feed (`sip`, `raw`) from that date. One vendor never fills the other's gap. A missing session stays missing and is listed. `source` stays on each row.
3. **Key.** `permaticker` and `timestamp_utc`, read by current ticker through a view, as in [0142](0142-vendor-tables-keyed-by-permaticker.md). `ticker_identity` gives the security that held the vendor's symbol on that session. MarketParquet files history under later symbols, so its match must also agree with that day's close and volume. An unmatched symbol is listed, never guessed. Only securities in `admitted_tickers` are built ([0135](0135-warrants-and-rights-held-out.md)).
4. **Prices** (owner, 2026-12-13: write the split adjustment in, as the daily tables do).
   - MarketParquet is first returned to as-traded prices, using the ACTIONS splits after the session and up to its `adjusted_as_of`.
   - Every bar is then multiplied by its session's `close ÷ closeunadj` from `daily_prices`, stored as `split_ratio`. Volume is divided by it. `closeunadj` keeps the bar's as-traded close ([0021](0021-source-field-names.md)).
   - `closeadj` is computed on read, as `close` × the daily `closeadj ÷ close`. Storing it would rewrite history at every dividend.
5. **Volume** (owner, 2026-12-21: the estimate stays in `volume`, the vendor's figure goes in its own field). MarketParquet's volume is incomplete, so `volume` scales the session's bars evenly to Sharadar's daily volume. `volume_uncorrected` holds the vendor's volume on the same split basis. `volume_basis` says `vendor` or `estimated`. Even scaling is the starting point; the owner's own idea of 2026-12-13, shaping the estimate by time of day, is the open question below. With no daily volume to scale to, `volume` is unknown. Alpaca's needs no scaling.
6. **Check before serving.** Each session's open, close and range are compared with the daily row. A security's session outside the tolerance is left out and listed, never swapped for the other vendor's.
7. **65-minute bars.** `price_65m` is a view that rolls up `price_5m`, stored only if measured too slow: six bars from 09:30, regular session only. `minutes` marks the short last bar of an early close.
8. **Newest session.** Until its bars are logged complete and its daily row has arrived, a session has `split_ratio` 1 and `provisional` true. An older session with no daily row isn't built, and is listed.
9. **Rebuild** only the securities whose inputs changed, through the populate's lineage ([0068](0068-lineage-fingerprints.md), [0141](0141-input-fingerprints-by-running-sums.md)). A dividend rebuilds nothing.

## Why

The two vendors' prices are on different bases, so a chart or average across 2016 is wrong today. Taking the ratio from the daily row means five-minute and daily prices can't disagree about a split. Adjusting on read rewrites nothing, but every metric would repeat the join; the owner chose stored adjustment.

## Consequences

- **Order of work:** (1) measure on one early and one recent month: bytes, build time and memory, one split's rebuild for a heavily traded and a median stock, and the share of sessions failing rule 6, from which the tolerance is set; (2) the owner decides whether to go on, because the owner asked for records only, with no build yet (2026-12-27); (3) build, after 0142's `ticker_identity`; (4) full fill, after [#413](https://github.com/SigmaRail/sigmarail/issues/413).
- **Open, for the owner: how volume is estimated before 2016.** Even scaling fixes the day's total, not how volume was spread within the day. 0117's shape by time of day would correct the spread, but it can only be fitted for 2014 and 2015 and needs two more tables. Recommended: even scaling now, and the shape only if the measurement shows it matters.
- **Spin-offs.** MarketParquet also adjusted some stocks for spin-offs (GE, DD, IBM, MMM, T, XPO). Rule 6 leaves their affected sessions before 2016 out until a later record corrects them.
- The first and last regular bars are trades. The official open and close stay Sharadar's.
- Metrics on these bars are computed in queries first. A stored metrics table needs its own record.
