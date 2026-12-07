# 0032. Date-scoped transforms refresh from a restated ticker's action date

- **Status:** Accepted (2026-12-01, #109); rules 1, 2, 3 and 5 superseded by [0068](0068-lineage-fingerprints.md) (Proposed)
- **Date:** 2026-12-01
- **Context doc:** [data-sources.md, Prices](../architecture/data-sources.md#prices-sep-stocks-and-sfp-funds)
- **Refines:** [0031](0031-ticker-scoped-refresh.md), its "Cross-sectional transforms" bullet and how restated tickers are detected

## Decision

1. **Detection by value.** A ticker is restated when its SEP/SFP prices (open, high, low, close, volume, closeadj) differ from `daily_metrics` on any date, or a date exists on one side only. A newer `lastupdated` with the same values refreshes nothing.
2. **Action date.** A split or dividend rescales every row before the ex-date by one factor, so a restated ticker's action date is its last differing row. When an earlier restatement was never applied, the source-to-stored `closeadj` ratio also shifts on an older date; the action date is then the month before that shift. Shifts are measured on monthly medians of rows stored at $1 or more, because Sharadar rounds `closeadj`.
3. **Date-scoped transforms** (ranks, breadth, group strength, regime and factor tables) refresh every ticker from the earliest action date to today, not over full history. A restatement that rescales a ticker's whole history uniformly has no action date and leaves them unchanged.
4. **Per-ticker transforms** keep 0031's rule: restated tickers over their full history. A transform is per-ticker if it stores adjusted price levels or reads forward-looking windows. One that also computes a cross-sectional column (a sector percentile, a universe average) reads that column back from its stored rows in a scoped run. A transform that reads a benchmark's split-adjusted prices (SPY's `close`) refreshes every date when the benchmark's split-adjusted prices are restated; a dividend does not change them.
5. **Every transform also refreshes all tickers from the earliest action date**, because date-scoped outputs such as `rs_rating` feed per-ticker transforms.

## Why

Sharadar rewrites a ticker's whole `closeadj` history after each cash dividend, and some ticker pays one every night. Read literally, 0031 would rebuild every date-scoped table over 28 years each night. Ratios, returns, ranks and moving-average comparisons are unchanged when a ticker's earlier history is multiplied by one factor. Only windows that contain the action date change, and they all end on or after it.

This holds only when a date-scoped transform reads scale-invariant, backward-looking inputs:

- Price floors compare `closeunadj`, as [0020](0020-membership-floors.md) requires. `broad_market_constituents` and `group_strength_daily` still filter on split-adjusted `close >= 10`, so they move to `closeunadj`.
- Share-volume floors compare shares as traded (`volume × close / closeunadj`), since Sharadar's `volume` is split-adjusted.
- Dollar-volume floors (`close × volume`) are unchanged by splits.
- Forward-looking outputs (`screener_forward_returns_daily`) are per-ticker.

## Consequences

- Each transform's view `COMMENT` declares `"grain": "ticker"` or `"grain": "date"`, and benchmark readers declare `"benchmarks"`. A test fails when a price-derived transform declares neither grain.
- The two `close >= 10` floors move to `closeunadj` and the share floor to traded shares, which changes `broad_market_constituents`, breadth and group strength history. Their history is rebuilt once.
- A new date-scoped transform that compares an adjusted price level with a constant must be declared per-ticker, or use `closeunadj`.
