# 0155. Studio's shared chart gains 5-minute and 65-minute timeframes

- **Status:** Proposed
- **Date:** 2026-12-28
- **Context doc:** [product-spec.md](../architecture/product-spec.md) row 4: SigmaRail becomes the one place for charts
- **Need:** owner, 2026-12-28: "write an ADR for 5-minute and 65-minute bars in the Studio charts". It depends on [0152](0152-one-joined-five-minute-dataset.md)'s joined table.
- **Cost:** no table. Work in the chart engine, its reader and its tests. One query of up to 1,000 rows for each page of bars. **Not measured:** how long a page takes.

## Decision

1. **Two more timeframes in the shared chart.** `StockChartEngine` offers `5m` and `65m` beside daily and weekly. The stock page, the candidate chart and the membership chart use it, so all three get them.
   - `TradeCandlestickModal` doesn't share it. It draws a whole campaign, often months of daily candles, restated to the campaign's share basis. The engine has no such restatement, and intraday bars wouldn't help that view.
2. **Time.** Daily and weekly bars stay keyed by date. Intraday bars are keyed by their UTC start time, and every axis and hover label shows New York time.
   - The inspected date and the screen date stay **sessions**. Their marker sits on that session's last regular bar. Later sessions stay hidden or revealed as they are on the daily chart.
   - Hovering or selecting a bar returns its session date, so callers don't change.
   - An earnings marker sits on its session's first bar and names only the date.
   - Each timeframe keeps its own saved range setting, as today. Changing timeframe resets the zoom around the inspected session.
3. **Reading.** Bars come through the backend's core query ([0153](0153-reading-five-minute-bars.md) rule 2), by current ticker and session range. The candidate and membership charts still read their daily bars from the retiring `studio/` endpoint; intraday bars don't use it ([0029](0029-application-boundaries.md)).
   - The first page ends at the inspected session. Scrolling to the left edge loads the page before it. A page fits the 1,000-row limit: about 12 regular sessions at 5 minutes, or 166 at 65 minutes. The whole history is never requested.
   - Pages join on whole sessions, and the view doesn't jump when one arrives. A page that fails says so and can be retried; it never looks like the start of the history.
4. **Regular session,** 09:30 to 16:00, or to the early close. `price_5m` also holds 04:00 to 20:00, but this version has no extended-hours setting; adding one later is its own decision.
5. **Averages count bars of the chart's own timeframe, and say so.** Each is computed in the browser from the loaded bars, as weekly averages are today. They are for looking at only: no rule or query reads them, so they are not SigmaRail metrics (principle 7).
   - The label carries both the count and the bar: "50-bar average (65-minute)". "50-day" is used only for the daily average. The build issue agrees the exact words.
   - The bars an average needs before the first visible one are loaded too. Until it has them all, it is not drawn.
6. **Missing and unfinished sessions show as what they are.**
   - A session that has a daily bar but no intraday bars keeps its space on the axis and is labelled as missing. It is never closed up or filled from the daily bar. An average whose bars span the gap is drawn in a marked style, and its label says so.
   - A 5-minute slot with no bar inside a served session stays empty and unlabelled: there may have been no trade.
   - Rows with `provisional` true are marked, with the time of the latest bar.
7. **A daily backtest's fill is never placed on an intraday bar.** These charts draw no fills today. If one does later, it marks the session only. The time a run records is nominal, set by the order's rule ([0096](0096-decide-and-trade-at-the-close.md)), so the label may say "at the open" or "at the close" for orders of those kinds. A stop or limit order can fill at any time in the session, so its label gives the session and the price, and says the time isn't known.

## Why

One engine means the three charts can't disagree about sessions, labels or missing data. A separate intraday chart would repeat its indicators, markers and settings. Reading by page follows from size: one stock has about 19,600 regular 5-minute bars a year.

The label rule matters most for the averages. Fifty 65-minute bars are a little over eight sessions, so an unlabelled "50" would be read as a line six times slower than it is.

## Consequences

- **Order:** 0152's tables, then 0153's datasets in the core query, then this. The chart shows only sessions that passed 0152's checks, plus today's provisional bars.
- [#1350](https://github.com/SigmaRail/sigmarail/issues/1350) (dragging a chart may be interrupted) comes first, because loading on scroll depends on dragging.
- The relative-strength line, the SPY overlay and the valuation and forecast overlays are daily facts. They are not drawn on intraday timeframes.
- `ChartTimeframe`, the indicator labels and every date-keyed marker in the engine need a timeframe-aware form, with tests for a clock change, an early close, a missing session and a page join.
- **Out:** extended hours, the daily averages on an intraday chart, live-updating bars, drawing intraday bars on trade charts, and other bar sizes.
