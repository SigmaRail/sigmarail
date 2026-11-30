# 0029. Store each session's five-minute highs, lows, closes and volume as vectors on the daily bar

- **Status:** Proposed (draft for discussion; not scheduled)
- **Date:** 2026-11-30
- **Context doc:** [data-sources.md](../architecture/data-sources.md); [ALPACA_INTRADAY.md](../ALPACA_INTRADAY.md). Keeps 0011's daily decisions.

## Decision

1. **One row per ticker and session,** next to the Sharadar daily bar, holds four vectors of decimals. Names are provisional (0021, 0022).

   | Field | Type | Sample *i* |
   |---|---|---|
   | `high_shape_5m` | `Array(Decimal32(6))` | (high of interval *i* − session low) ÷ (session high − session low) |
   | `low_shape_5m` | `Array(Decimal32(6))` | the same for the interval's low |
   | `close_shape_5m` | `Array(Decimal32(6))` | the same for the interval's close |
   | `volume_shape_5m` | `Array(Decimal32(6))` | volume of interval *i* ÷ session volume |
   | `intervals_5m` | `UInt8` | number of samples: 78 for a regular session, 42 for a 13:00 close |
   | `feed`, `shape_version` | | source feed, and the version of these definitions |

   Price samples run from 0.000000 (the session low) to 1.000000 (the session high). Volume samples sum to 1.
2. **No open vector.** An interval opens where the previous one closed, and the first interval's open is the session open in the daily bar. A jump after a halt shows as an interval's low above the previous close.
3. **Sampling.** Intervals are five minutes, counted from the regular-session open in the exchange calendar. Sample *i* is the same clock time on every day. Extended hours are excluded. The session high, low and volume used for scaling come from the same intraday bars, so samples always lie in range.
4. **Half days** store their real 42 samples; nothing is stretched or padded. Comparisons of whole-session shape leave them out by default, or rescale by fraction of the session when read.
5. **Gaps.** An interval with no trades carries the last close forward as its high, low and close, with zero volume. A session with zero range, or with too few intervals received, has no row, and so does every date before the feed's history. All of these are missing data (0003), never zero.
6. **The daily bar stays Sharadar's.** Open, high, low, close and volume are not copied into this row. A price is rebuilt as low + sample × (high − low). The load reports sessions where the intraday bars and Sharadar's bar disagree beyond a tolerance.
7. **Intraday bars are staging, not history.** The loader reads five-minute bars from the consolidated (SIP) feed, reduces them to the vectors, and drops them after a short retention. A change of definition means fetching again and raising `shape_version`.
8. **Measures are computed from the vectors when read** (0002), with ClickHouse array functions: time of the high and low, whether and when a price level was touched, VWAP, volume by price band, volume on rising against falling intervals, trend and curvature, distance between two sessions, a ticker's average session. None is stored until a use shows it must be.

## Why

A daily bar loses the order of events. Two opposite sessions can share one bar, as in this example at half-hour samples with open 144.06, high 150.37, low 141.17 and close 149.30 (closes only, values illustrative):

```
washed out early, rallied all day   [0.37, 0.48, 0.56, 0.53, 0.62, 0.68, 0.66, 0.73, 0.75, 0.81, 0.79, 0.96, 0.88]
spiked, slid until 13:30, rebounded [0.85, 0.97, 0.80, 0.62, 0.45, 0.30, 0.12, 0.03, 0.20, 0.45, 0.66, 0.80, 0.88]
```

Storing named indicators instead (time of high, last-hour volume share, close against VWAP) fixes the questions when the data is stored. Fixed-length vectors keep the path, and every such indicator is arithmetic over them. The vectors are scale-free, so sessions compare across tickers and price levels, and splits never require rewriting them.

Closes alone miss extremes inside an interval. The high and low vectors hold the session's true extremes (exactly 0 and 1), and say whether and when a level was touched, which the stop and target orders of 0028 need and a daily bar cannot give. Decimals read directly as fractions with no scaling step. Six places resolve one millionth of the range, well under a cent. One-byte and two-byte integer encodings were rejected: they are smaller, but one byte is too coarse for touch tests on wide-range days and both need a conversion on every read. Half-hour samples were rejected because they hide too much between samples. The IEX feed was rejected because it sees an uneven slice of volume through the day.

Storage is 1,248 bytes per ticker and session: about 16 GB before compression for 5,000 tickers over ten years, in 13 million rows, against roughly 900 million five-minute bar rows. This is every five-minute bar in compact form, not a summary of them.

## Consequences

- Nothing is built until this record is accepted and the open questions below are answered. No implementation issue is open.
- The existing `ext_alpaca_price` table would become the staging table with a retention period. `ext_alpaca_price_65m` would no longer be needed: a 65-minute block is 13 consecutive samples.
- Strategies cannot use the vectors directly. The expression grammar (0004) has no array type, so each measure a rule needs must first be defined as a named scalar metric in its own record.

## Open questions

- **Feed:** which vendor and plan provides historical SIP five-minute bars, at what cost, and from what date (Alpaca's history starts around 2016).
- **Universe:** the M2 liquid universe first, or every listed stock; and how delisted symbols the vendor doesn't serve are counted (survivorship).
- **Decimal arrays in ClickHouse:** confirm the array functions these measures need accept `Decimal32`, and how well the columns compress. If not, `Float32` is the same size.
- **Resolution:** five minutes, against one or fifteen.
- **Auctions:** are the opening and closing auction prints in the first and last intervals, and should they be?
- **Price basis (0015):** the vectors are ratios with no basis. How do they declare one?
- **Run capture (0014):** how a run records the vectors it read.
