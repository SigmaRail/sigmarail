# 0155. Studio's shared chart gains 5-minute and 65-minute timeframes

- **Status:** Proposed
- **Date:** 2026-12-28
- **Context doc:** [product-spec.md](../architecture/product-spec.md) row 4: SigmaRail becomes the one place for charts
- **Need:** owner, 2026-12-28: "write an ADR for 5-minute and 65-minute bars in the Studio charts". It depends on [0152](0152-one-joined-five-minute-dataset.md)'s joined table.
- **Cost:** no table. One query of up to 1,000 rows for each page of bars. **Not measured:** how long a page takes.

## Decision

1. **Two more timeframes in the shared chart.** `StockChartEngine` offers `5m` and `65m` beside daily and weekly. The stock page, the candidate chart and the membership chart use it, so all three get them.
   - `TradeCandlestickModal` doesn't move onto the engine now. It draws a whole campaign, often months, on one share basis with the run's own bars, which intraday bars don't help. If it gains them later, it uses the reader and rules below.
2. **Time.** Daily and weekly bars stay keyed by date. Intraday bars are keyed by their UTC start time, and every axis and hover label shows New York time.
   - The inspected date and the screen date stay **sessions**. Their marker sits on that session's last regular bar. Later sessions stay hidden or revealed as they are on the daily chart.
   - Hovering or selecting a bar returns its session date, so callers don't change.
   - An earnings marker sits on its session's first bar and names only the date.
   - Zoom and settings are kept per timeframe. Changing timeframe keeps the inspected session in view instead of carrying the zoom across.
3. **Reading.** Bars come through the backend's core query ([0153](0153-reading-five-minute-bars.md) rule 2), by current ticker and session range, never through the retiring `studio/` candle endpoint ([0029](0029-application-boundaries.md)).
   - The first page ends at the inspected session. Scrolling to the left edge loads the page before it. A page fits the 1,000-row limit: about 12 regular sessions at 5 minutes, or 166 at 65 minutes. The whole history is never requested.
   - Pages join on whole sessions, and the view doesn't jump when one arrives. A page that fails says so and can be retried; it never looks like the start of the history.
4. **Regular session by default,** 09:30 to 16:00, or to the early close. `price_5m` also holds 04:00 to 20:00, so the 5-minute chart can offer extended hours as a setting that starts off. `price_65m` has regular hours only.
5. **Averages count bars of the chart's own timeframe, and say so.** Each is computed from the loaded bars, as weekly averages are today.
   - The label carries both the count and the bar: "50-bar average (65-minute)". "50-day" is used only for the daily average. The build issue agrees the exact words.
   - The daily 50-day and 200-day averages may be added as separate lines, labelled as daily. An intraday chart draws each session's value from the session before, because that day's own average isn't known until its close.
   - Averages use regular-session bars, whether or not extended hours are shown. The bars an average needs before the first visible one are loaded too. Until it has them all, it is not drawn.
6. **Missing and unfinished sessions show as what they are.**
   - A session that has a daily bar but no intraday bars keeps its space on the axis and is labelled as missing. It is never closed up or filled from the daily bar. An average whose bars cross it is not drawn.
   - A 5-minute slot with no bar inside a served session stays empty and unlabelled: there may have been no trade.
   - Rows with `provisional` true are marked, with the time of the latest bar.
7. **A daily backtest's fill is never placed on an intraday bar.** The run records a nominal time, the session's open or close, set by its order rule ([0096](0096-decide-and-trade-at-the-close.md)). A chart marks the session and says "at the open" or "at the close". A stop's time inside the day isn't known, so only its session is given.

## Why

One engine means the three charts can't disagree about sessions, labels or missing data. A separate intraday chart would repeat its indicators, markers and settings. Reading by page follows from size: one stock has about 19,600 regular 5-minute bars a year.

The label rule matters most for the averages. Fifty 65-minute bars are a little over eight sessions, so an unlabelled "50" would be read as a line six times slower than it is.

## Consequences

- **Order:** 0152's tables, then 0153's datasets in the core query, then this. The chart shows only sessions that passed 0152's checks, plus today's provisional bars.
- [#1350](https://github.com/SigmaRail/sigmarail/issues/1350) (dragging a chart may be interrupted) comes first, because loading on scroll depends on dragging.
- `ChartTimeframe`, the indicator labels and every date-keyed marker in the engine need a timeframe-aware form, with tests for a clock change, an early close, a missing session and a page join.
- **Out:** live-updating bars, drawing intraday bars on trade charts, and other bar sizes.
