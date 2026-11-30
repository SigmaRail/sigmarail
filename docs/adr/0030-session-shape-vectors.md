# 0030. Store each session's five-minute highs, lows, closes and volume as vectors on the daily bar

- **Status:** Proposed (draft for discussion; not scheduled)
- **Date:** 2026-11-30
- **Context doc:** [data-sources.md](../architecture/data-sources.md); [ALPACA_INTRADAY.md](../ALPACA_INTRADAY.md). Keeps 0011's daily decisions.

## Decision

1. **One row per ticker and session,** next to the Sharadar daily bar, holds four vectors of the values as traded. The names are the source's field names with the interval (0021).

   | Field | Type | Sample *i* |
   |---|---|---|
   | `high_5m` | `Array(Decimal64(4))` | highest trade price in interval *i* |
   | `low_5m` | `Array(Decimal64(4))` | lowest trade price in interval *i* |
   | `close_5m` | `Array(Decimal64(4))` | last trade price in interval *i* |
   | `volume_5m` | `Array(UInt32)` | shares traded in interval *i* |
   | `intervals_5m` | `UInt8` | number of samples: 78 for a regular session, 42 for a 13:00 close |
   | `feed`, `shape_version` | | source feed, and the version of these definitions |

2. **Basis is `raw` (0015).** Prices and volumes are as traded and are never adjusted, so a stored row never changes after a split. A reader that needs another basis multiplies by Sharadar's `close` ÷ `closeunadj` for that date.
3. **No open vector.** An interval opens where the previous one closed, and the first interval's open is the session open in the daily bar. A jump after a halt shows as an interval's low above the previous close.
4. **Sampling.** Intervals are five minutes, counted from the regular-session open in the exchange calendar. Sample *i* is the same clock time on every day. Extended hours are excluded.
5. **Half days** store their real 42 samples; nothing is stretched or padded. Comparisons of whole-session shape leave them out by default, or rescale by fraction of the session when read.
6. **Gaps.** An interval with no trades carries the last close forward as its high, low and close, with zero volume. A session with too few intervals received has no row, and so does every date before the feed's history. These are missing data (0003), never zero.
7. **The daily bar stays Sharadar's.** The session's open, high, low, close and volume are not copied into this row. The load reports sessions where the vectors' own high, low, last close or total volume disagree with Sharadar's bar beyond a tolerance.
8. **The vectors are built from `ext_price_5m`,** the table that retains each vendor's five-minute bars as delivered (pull request #97). The vectors are a derived mart, so a change of definition is a rebuild from that table and raises `shape_version`.
9. **Measures are computed from the vectors when read** (0002), with ClickHouse array functions: position in the session's range, share of the session's volume, time of the high and low, whether and when a price level was touched, VWAP, volume by price band, volume on rising against falling intervals, trend and curvature, distance between two sessions, a ticker's average session. None is stored until a use shows it must be.

## Why

A daily bar loses the order of events. Two opposite sessions can share one bar, as in this example at half-hour samples with open 144.06, high 150.37, low 141.17 and close 149.30 (closes only, values illustrative):

```
washed out early, rallied all day   [144.57, 145.59, 146.32, 146.05, 146.87, 147.43, 147.24, 147.89, 148.07, 148.62, 148.44, 150.00, 149.30]
spiked, slid until 13:30, rebounded [148.99, 150.09, 148.53, 146.87, 145.31, 143.93, 142.27, 141.45, 143.01, 145.31, 147.24, 148.53, 149.30]
```

Storing named indicators instead (time of high, last-hour volume share, close against VWAP) fixes the questions when the data is stored. Fixed-length vectors keep the path, and every such indicator is arithmetic over them. Closes alone miss extremes inside an interval. The high and low vectors hold them, and say whether and when a level was touched, which the stop and target orders of 0028 need and a daily bar cannot give.

Actual prices were chosen over positions in the session's range. A traded price is a fact that never changes, it reads without conversion, and it compares directly with stops, fills and `closeunadj`, which are all `raw`. The scale-free form used to compare sessions across tickers is one array expression away: (sample − session low) ÷ (session high − session low). Storing only that form would make every price question depend on a second source for the scale. `Decimal64(4)` holds sub-penny prices and the highest-priced shares exactly; `Decimal32(4)` stops near 214,748. Half-hour samples were rejected because they hide too much between samples. The IEX feed was rejected because it sees an uneven slice of volume through the day.

This is every five-minute bar in another layout, not a summary of them, and it saves little disk. A test on synthetic bars (300 tickers, 252 sessions, ClickHouse local, 2026-11-30) gave these sizes per ticker and session:

| Layout | Default codec | Delta and ZSTD codecs |
|---|---|---|
| Vectors, one row per session | 1,122 bytes | 606 bytes |
| One row per bar, same four columns and types | 1,449 bytes | 625 bytes |
| One row per bar, the existing `ext_alpaca_price` columns | 2,303 bytes | not tested |

For 5,000 tickers over ten years that is about 8 GB as vectors or as lean bar rows with tuned codecs, against about 29 GB in the existing table layout. A sorted column store compresses the repeated ticker and timestamp of bar rows to almost nothing, so the columns kept and their types decide the size, not the layout. What the vector layout changes is the row count, 13 million against 983 million, and the access pattern: a session is one row, read whole, with no grouping, no deduplication across bar rows, and a far smaller index. Its costs are that a session can't be filtered by time of day in storage, and that a live session would rewrite its row as intervals arrive.

## Consequences

- Nothing is built until this record is accepted and the open questions below are answered. No implementation issue is open.
- The vector table is a second copy of the bars in another layout. Whether both are kept, or the vectors replace the bar rows for completed sessions, depends on disk space and is decided when this record is accepted.
- Strategies cannot use the vectors directly. The expression grammar (0004) has no array type, so each measure a rule needs must first be defined as a named scalar metric in its own record.

## Open questions

- **Source per period.** Measured on 2026-11-30 (see `data-sources.md` after #97): Alpaca's consolidated feed starts in 2016, is as traded, and its volume equals Sharadar's daily volume. The MarketParquet archive starts in 2000 but is split-adjusted, and its volume is incomplete in recent years (78% of the daily total in 2026). Which source feeds the vectors for which years, and how as-traded prices are recovered from the archive before 2016, is undecided.
- **Symbols:** the vendors' symbols must be mapped to Sharadar tickers by same-day close and volume before a vector can sit next to a Sharadar daily bar. Delisted and renamed companies are named differently by each vendor.
- **Decimal arrays in ClickHouse:** confirm the array functions these measures need accept decimals, and which column codecs compress the vectors best.
- **Resolution:** five minutes, against one or fifteen.
- **Auctions:** are the opening and closing auction prints in the first and last intervals, and should they be?
- **Run capture (0014):** how a run records the vectors it read.
