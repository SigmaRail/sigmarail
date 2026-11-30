# 0029. Store each session's price and volume shape as two vectors on the daily bar

- **Status:** Proposed (draft for discussion; not scheduled)
- **Date:** 2026-11-30
- **Context doc:** [data-sources.md](../architecture/data-sources.md); [ALPACA_INTRADAY.md](../ALPACA_INTRADAY.md). Keeps 0011's daily decisions.

## Decision

1. **One row per ticker and session,** next to the Sharadar daily bar, holds two vectors. Names are provisional (0021, 0022).

   | Field | Type | Definition |
   |---|---|---|
   | `price_shape_5m` | `Array(UInt8)` | Sample *i* = round(255 × (close of interval *i* − session low) ÷ (session high − session low)) |
   | `volume_shape_5m` | `Array(UInt16)` | Sample *i* = round(65,535 × volume of interval *i* ÷ session volume) |
   | `intervals_5m` | `UInt8` | Number of samples: 78 for a regular session, 42 for a 13:00 close |
   | `feed`, `shape_version` | | Source feed, and the version of these definitions |

2. **Sampling.** Intervals are five minutes, counted from the regular-session open in the exchange calendar. Sample *i* is the same clock time on every day. Extended hours are excluded. The session high, low and volume used for scaling come from the same intraday bars, so samples always lie in range.
3. **Half days** store their real 42 samples; nothing is stretched or padded. Comparisons of whole-session shape leave them out by default, or rescale by fraction of the session when read.
4. **Gaps.** An interval with no trades carries the last price forward with zero volume. A session with zero range, or with too few intervals received, has no row, and so does every date before the feed's history. All of these are missing data (0003), never zero.
5. **The daily bar stays Sharadar's.** Open, high, low, close and volume are not copied into this row. A price is rebuilt as low + sample × (high − low). The load reports sessions where the intraday bars and Sharadar's bar disagree beyond a tolerance.
6. **Intraday bars are staging, not history.** The loader reads five-minute bars from the consolidated (SIP) feed, reduces them to the vectors, and drops them after a short retention. A change of definition means fetching again and raising `shape_version`.
7. **Measures are computed from the vectors when read** (0002), with ClickHouse array functions: time of the high and low, VWAP, volume by price band, volume on rising against falling intervals, trend and curvature, distance between two sessions, a ticker's average session. None is stored until a use shows it must be.

## Why

A daily bar loses the order of events. Two opposite sessions can share one bar, as in this example at half-hour samples with open 144.06, high 150.37, low 141.17 and close 149.30 (values illustrative, in % of range):

```
washed out early, rallied all day   [37, 48, 56, 53, 62, 68, 66, 73, 75, 81, 79, 96, 88]
spiked, slid until 13:30, rebounded [85, 97, 80, 62, 45, 30, 12,  3, 20, 45, 66, 80, 88]
```

Storing named indicators instead (time of high, last-hour volume share, close against VWAP) fixes the questions when the data is stored. A fixed-length vector keeps the path, and every such indicator is arithmetic over it. The vectors are scale-free, so sessions compare across tickers and price levels, and splits never require rewriting them. Storage is 234 bytes per ticker and session: about 3 GB before compression for 5,000 tickers over ten years, against roughly 900 million five-minute bars. Half-hour samples were rejected because they miss extremes between samples. The IEX feed was rejected because it sees an uneven slice of volume through the day.

## Consequences

- Nothing is built until this record is accepted and the open questions below are answered. No implementation issue is open.
- The existing `ext_alpaca_price` table would become the staging table with a retention period. `ext_alpaca_price_65m` would no longer be needed: a 65-minute block is 13 consecutive samples.
- Strategies cannot use the vectors directly. The expression grammar (0004) has no array type, so each measure a rule needs must first be defined as a named scalar metric in its own record.

## Open questions

- **Feed:** which vendor and plan provides historical SIP five-minute bars, at what cost, and from what date (Alpaca's history starts around 2016).
- **Universe:** the M2 liquid universe first, or every listed stock; and how delisted symbols the vendor doesn't serve are counted (survivorship).
- **Extremes:** samples are interval closes, so the true high and low fall between them. Should the row also store the intervals that contain them?
- **Resolution and precision:** five minutes and 1/255 of the range, against one or fifteen minutes and wider types.
- **Auctions:** are the opening and closing auction prints in the first and last intervals, and should they be?
- **Price basis (0015):** the vectors are ratios with no basis. How do they declare one?
- **Run capture (0014):** how a run records the vectors it read.
