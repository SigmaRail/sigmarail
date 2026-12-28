# 0152. One five-minute dataset, split-adjusted from the daily row, joins the two vendors at 2016-01-04

- **Status:** Proposed
- **Date:** 2026-12-27
- **Context doc:** [data-sources.md, Five-minute bars](../architecture/data-sources.md#five-minute-bars). Replaces the unmerged drafts 0116 ([#1189](https://github.com/SigmaRail/sigmarail/pull/1189)) and 0117 ([#1194](https://github.com/SigmaRail/sigmarail/pull/1194)). 0116 was parked on 2026-12-21, not rejected: it waited for a size measurement and was not on the path of the database work then under way.
- **Need:** owner, 2026-12-27: "One joined, correctly adjusted 5-minute dataset." The owner's requirements of 2026-12-13 are on [#1188](https://github.com/SigmaRail/sigmarail/issues/1188). [product-spec.md](../architecture/product-spec.md) row 2 times entries and exits on five-minute bars.
- **Cost:** two tables, `price_5m` and `price_65m`. **Not measured:** size, build time and rebuild time. For scale, `ext_price_5m` holds 3.66 billion rows in 51 GiB, and `price_5m` keeps one vendor per session, so it has fewer rows.

## Decision

1. **Landing table unchanged.** `ext_price_5m` keeps each vendor's bars as delivered. `price_5m` is built from it: one row per security and bar start, 04:00 to 20:00 New York time. The build reads the landing table deduplicated: on 2026-12-27 some sessions still held unmerged repeats (2026-11-30 had each bar twice).
2. **One vendor per session** (owner, 2026-12-13). MarketParquet before 2016-01-04; Alpaca's consolidated feed (`sip`, `raw`) from that date. One vendor never fills the other's gap. A missing session stays missing and is listed. `source` stays on each row.
3. **Matched to a company, never to a ticker** (owner, 2026-12-28). The key is `permaticker` and `timestamp_utc`, read by current ticker through a view, as in [0142](0142-vendor-tables-keyed-by-permaticker.md). Only securities in `admitted_tickers` are built ([0135](0135-warrants-and-rights-held-out.md)).
   - For both vendors, every name `ticker_identity` lists for the security is tried on each session, and rule 6 decides. No vendor's change date is preferred.
   - If no name passes, or two pass with different bars, the session is left out and listed.
   - The Alpaca loader asks for every name in `ticker_identity`, not only those in Alpaca's own rename list, from a margin before `held_from` to a margin after `held_to`. The build sets the margin from the measured date differences.
4. **Prices** (owner, 2026-12-13: write the split adjustment in, as the daily tables do).
   - MarketParquet's prices and volume are first returned to as-traded, using the ACTIONS splits after the session and up to its `adjusted_as_of`.
   - Every bar is then multiplied by its session's `close ÷ closeunadj` from `daily_prices`, stored as `split_ratio`. Volume is divided by it. `closeunadj` keeps the bar's as-traded close ([0021](0021-source-field-names.md)).
   - `closeadj` is computed on read, as `close` × the daily `closeadj ÷ close`. Storing it would rewrite history at every dividend.
5. **Volume** (owner, 2026-12-21: the estimate stays in `volume`, the vendor's figure goes in its own field). MarketParquet's volume is incomplete, so `volume` scales the session's bars evenly to Sharadar's daily volume. `volume_uncorrected` holds the vendor's volume on the same split basis. `volume_basis` says `vendor` or `estimated`. Even scaling is the owner's choice (2026-12-28). Alpaca's needs no scaling.
6. **Check before serving** (owner, 2026-12-28). In this order: return the bars to as-traded (rule 4), correct a gap a recorded event explains, compare, then apply `split_ratio`. A session passes when its open, last regular close and range match the daily row. The close is compared with `closeunadj`; the daily open, high and low are split-adjusted, so they are first divided by `split_ratio`.
   - **A gap a recorded event explains is corrected.** When ACTIONS has a later spin-off, or a split the vendor applied differently, and its recorded value accounts for the gap, the whole session's prices are scaled to `closeunadj`. A split also corrects the volume; a spin-off never does, because the share count is unchanged. Alpaca's bars are raw, so this is expected only for MarketParquet.
   - **Any other gap is left out and listed**, never guessed and never swapped for the other vendor's bars.
   - A daily row with no volume repeats an earlier close, so it can't confirm a session. That session is left out and listed too.
   - The tolerance is a percentage with a floor in cents, because one cent is 5% of a $0.20 stock.
7. **65-minute bars.** The owner asked for them on 2026-12-28 as the base for the day-shape facts in [0153](0153-reading-five-minute-bars.md), and asked whether to store them. This record proposes storing them. `price_65m` is a table built from `price_5m` in the same step: six bars a regular session from 09:30, each with open, high, low, close, `volume`, `volume_uncorrected`, `minutes` and `bars`, plus the session's `source`, `volume_basis`, `split_ratio`, `closeunadj` and `provisional`. An early close has three full bars and one of 15 minutes.
   - Stored, not a view, because each fact added or changed is recomputed over the whole market and history, and charts and MCP read the same bars. Scaled up from one sample (1.36 million 5-minute bars in 0.31 s), a view would take roughly 10 minutes each time, against about a minute from stored bars. The table is at most 327 million rows (54.5 million daily rows × 6), roughly 5 GB. These are estimates. The build measures the view first, and keeps it if it is fast enough.
   - `bars` counts the 5-minute bars inside, so a thin or broken bar can be told from a full one.
   - No smaller bars are built. `price_5m` stays the source if more detail is needed later.
8. **Newest session.** Until its bars are logged complete and its daily row has arrived, a session has `split_ratio` 1 and `provisional` true. It is neither matched nor checked yet: the name held that day is used. A session stays provisional while the daily load for its date is late. Once that load has finished, a security that still has no daily row for it isn't built, and is listed.
9. **Rebuild** only the securities whose inputs changed, through the populate's lineage ([0068](0068-lineage-fingerprints.md), [0141](0141-input-fingerprints-by-running-sums.md)). A dividend rebuilds nothing. The load log's record that a session is complete is a declared input too, so a session built while provisional is built again when it completes, even if no bar changed.

## Why

The two vendors' prices are on different bases, so a chart or average across 2016 is wrong today. Taking the ratio from the daily row means five-minute and daily prices can't disagree about a split. Adjusting on read rewrites nothing, but every metric would repeat the join; the owner chose stored adjustment.

## Consequences

- **Order of work:** (1) measure on one early and one recent month: bytes, build time and memory, one split's rebuild for a heavily traded and a median stock, and the share of sessions failing rules 3 and 6, from which the tolerances are set; (2) go on to the build, which the owner approved on 2026-12-28, in the same pull request as this record; (3) build, after 0142's `ticker_identity`; (4) full fill, after [#413](https://github.com/SigmaRail/sigmarail/issues/413); (5) before any strategy reads the bars, both vendors are compared for every stock from 2016 to 2026: price, 65-minute moves, and share of volume by time of day (owner, 2026-12-28).
- **Volume before 2016 is scaled evenly** (owner, 2026-12-28). That fixes the day's total, not how volume was spread within the day. 0117's shape by time of day would need two more tables and can only be fitted for 2014 and 2015, so it isn't built.
- **Spin-offs.** MarketParquet also adjusts for spin-offs (BAX, GE, DD, IBM, MMM, T, XPO); Sharadar's `close` doesn't. ACTIONS records them, but a few with a value of 0 (GE in 2014 and 2017), which can't explain a gap, so those sessions are listed.
- The measurements behind rules 3 and 6 are on [#1616](https://github.com/SigmaRail/sigmarail/issues/1616).
- The first and last regular bars are trades. The official open and close stay Sharadar's.
- Metrics on these bars are computed in queries first. A stored metrics table needs its own record.
