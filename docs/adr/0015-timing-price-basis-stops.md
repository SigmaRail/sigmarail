# 0015. Decision timing, price basis and stops

- **Status:** Accepted
- **Date:** 2026-11-28
- **Refined by:** [0096](0096-decide-and-trade-at-the-close.md) (2026-12-09, #816): a document's `schedule.decide` says when it decides. This record's timing is `before_open` ("Trade at the open"). Under `at_close` ("Trade at the close") the decision is at D's close on data through D, so the data date is D; `market` at `close` fills at D's close and `market` at `open` at D+1's open (0096 rules 1–2). A resting stop is judged on D's bar before that decision (rule 5). Live at the close is #819.
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), sections 4.3 and 4.6

## Decision

**Timing.** Decisions for session D run before D's open using data through D−1's completed session. Orders execute at D's open (`moo`) or D's close (`moc`). In live, if D−1 data is not loaded by decision time, the session's decisions are skipped and an alert is raised; stale data is never used.

**Price basis.** Every metric and field declares a basis: `raw` (as traded), `split_adjusted` or `total_return`. Comparisons across bases are rejected at validation.

- Price levels, dollar volume and all `pos`, `order` and `acct` values use `raw`. The warehouse exposes the existing `closeunadj` and related raw fields through the screener for this.
- Indicators and ratios where scale cancels (`close / sma50d`, RS) may use `split_adjusted`. Return metrics use `total_return`.
- On a split, the state service rescales the position's derived prices and stops along with LEAN's quantity adjustment.

**Stops.** Risk sets stop levels with `set_stop` (raw basis). Execution enforces them by an explicit rule, chosen per strategy:

- `decision_time`: exit at the next session when the last close is below the stop;
- `resting`: keep a broker stop order at the level, which protects intraday in live and fills on daily bars in backtests.

## Why

Warehouse prices are split-adjusted backwards from today while LEAN trades raw prices, so a  stock that later splits 10-for-1 appears as  in history. Price-level and liquidity filters screen the past incorrectly, and raw fills cannot be compared with adjusted fields.

## Consequences

Screener datasets gain raw price fields. Existing price-level filters must be rewritten on `raw` fields. Reference strategies use `decision_time` stops.
