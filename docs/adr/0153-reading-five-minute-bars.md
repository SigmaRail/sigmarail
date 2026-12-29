# 0153. SigmaRail MCP reads five-minute bars as datasets; strategies read them as daily facts

- **Status:** Proposed
- **Date:** 2026-12-27
- **Context doc:** [contracts.md](../architecture/contracts.md), "Screener and catalog fields" and "GraphQL operations and SigmaRail MCP tools". Needs [0152](0152-one-joined-five-minute-dataset.md).
- **Need:** owner, 2026-12-27: "Strategies and SigmaRail MCP being able to read it." Also [#1188](https://github.com/SigmaRail/sigmarail/issues/1188), requirements 4 to 6.
- **Cost:** no table for MCP. Each strategy field adds one stored daily column. Query time is not measured.

## Decision

**Nothing reads the bars today.** A strategy query may name only `screener` (`QUERY_SOURCES`, `packages/sigmarail-spec/src/sigmarail_spec/lang/query.py`). SigmaRail MCP answers `unknown_dataset`, because the bars are in no manifest.

1. **SigmaRail MCP.** `price_5m` and `price_65m` join the core query's datasets through the generated manifests, read-only. No new tool. `ext_price_5m` stays unlisted: its two vendors' prices are on different bases.
2. **Limits.** A query names its tickers and a date range, and is refused past these caps, with a message giving the cap and what was asked. The caps are starting values, to be confirmed by 0152's measurement.

   | Dataset | Tickers | Sessions |
   |---|---|---|
   | `price_5m` | 20 | 60 |
   | `price_65m` | 100 | 504 |

   The existing limit of 1,000 rows a query stays, so a long range is read as totals and averages, or in parts. A result that reaches the limit says so. Bulk copies belong to [0143](0143-bulk-downloads-by-signed-link.md).
3. **Coverage.** Readiness reports, for each dataset, the first and last session, bars per year, sessions missing, and the latest bar's time. `provisional` is returned with every row that has it set, so an unfinished session can't pass for a finished one.
4. **Strategies stay daily** ([0011](0011-version-1-scope.md)). A rule doesn't read bars. It reads a **daily fact** computed from them, such as the first 65-minute bar's share of the session's volume: one value per security and session, defined once in SQL and read through `screener` like any other field. Each fact is added to the Spec first, by a record giving its definition, price basis and meaning.
5. **Day-shape facts come first**, all computed from the six bars of `price_65m`. The owner asked for the facts, for `mixed`, and for no 30-minute facts or smaller bars (2026-12-28). The thresholds and the rules for unknown values are this record's proposals.
   - **Each bar:** its body, upper wick and lower wick, each as a share of the bar's range; its share of the session's 65-minute bars' total volume; and `mixed`.
   - **`mixed`** is true when a bar closes near its open with a wick on both sides, because the order of its high and low can't be known. Starting values: body under a quarter of the range, each wick at least a quarter. That is 14% of the bars measured.
   - **The day:** the morning's move (bars 1–3) and the afternoon's (bars 4–6), as shares of the day's range, and which bars hold the day's high and low. When one bar holds both, their order is unknown.
   - **The open and the close** are read from bars 1 and 6. There are no separate 30-minute facts.
   - The facts state what happened. "Weak morning, afternoon recovery" or "strong early, sold later" is a rule the author writes from them, never a label SigmaRail assigns.
   - A share of a range is unknown when that range is zero. A fact is unknown when a bar it needs is missing. An early close has three full bars and a 15-minute one. Each bar keeps its own facts, but the morning, afternoon and last-bar facts are unknown.
6. **What a decision may see: bars finished before it.**
   - `before_open` on D reads facts through D−1, as [0015](0015-timing-price-basis-stops.md) already requires.
   - `at_close` on D also reads them only through D−1. The fact must sit inside a `lag`, in a backtest and live alike, and validation refuses it otherwise. A whole-session fact for D includes bars after the 15:45 data cut ([0098](0098-live-decisions-at-the-close.md)), so its `live_source` is `none`.
   - A fact is unknown for a provisional or missing session. It is never filled from an earlier one.

## Why

Daily facts give a strategy the information without a second clock: LEAN has no five-minute resolution, and SigmaRail's provider serves daily bars. They use the validation, capture and explanations that fields already have. Raw bars in rules would need a new query source and an intraday decision time, which 0011 defers. Rule 6 limits these new facts only. Existing fields keep [0096](0096-decide-and-trade-at-the-close.md)'s reading of D's close, and [0150](0150-always-on-paper-container.md) rule 5's recompute at 15:45. It is stricter than 0098, which checks `none` fields only for live, because a backtest that read D's whole session would know the last 15 minutes before deciding.

**Why 65-minute bars are enough for shape.** Measured on 26 liquid names, 2023 to 2026-12-24, 25,784 full sessions:

- The day's high and low fall in the same bar on 14% of days (11–19% by name), against 5% at 30 minutes and 2% at 15.
- In bars 1 and 6, 97–98% of clear reversals leave a wick of at least a quarter of the range. A clear reversal means the bar's two halves moved in opposite directions, each by at least a quarter of that stock's median range for that bar. How often such a wick means a reversal was not measured.
- Reading the order from the body (an up bar made its low first) is right 88% of the time: 98% when the body is at least half the range, 69% when it is under a quarter (26% of bars), and 65% for `mixed` bars. So no order should be inferred for a `mixed` bar.

These are liquid names; thin stocks were not measured. The full figures are in [#1616](https://github.com/SigmaRail/sigmarail/issues/1616).

## Consequences

- **Order:** Spec (a field attribute for facts built from bars, the `lag` check, examples, tests), then manifests, backend, MCP, and Studio's catalog.
- No strategy reads a fact until 0152's comparison of the two vendors is done.
- The day-shape facts' names, exact formulas and thresholds go in their own Spec record before any build (rule 4). Rule 5 fixes only what they are computed from.
- **Out:** intraday decisions, timing an entry inside the day ([0056](0056-v1-scope-intraday-timing-and-snaptrade.md), proposed), a five-minute feed into LEAN, and facts for D itself, such as D's opening range. Each needs its own record.
