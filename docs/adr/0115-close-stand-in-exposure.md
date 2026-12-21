# 0115. A close-timed backtest reports which decisions the 15:45 stand-in could change, and how likely

- **Status:** Proposed
- **Date:** 2026-12-13
- **Context doc:** [contracts.md](../architecture/contracts.md), "Timing, price basis, stops and order types"; [data-sources.md](../architecture/data-sources.md), "Five-minute bars". Builds on [0096](0096-decide-and-trade-at-the-close.md), [0098](0098-live-decisions-at-the-close.md) rules 2, 3 and 7, [0101](0101-decision-timeline.md) rule 4, [0061](0061-run-facts-and-tab-readers.md) and [0043](0043-as-raw-conversion.md). Measurement: #816.
- **Need:** the owner, 2026-12-13, on the 15:45 stand-in: "I'd like to actually have it be the case that we could build some of this into our execution at close ... build it out ... an ADR ... and open up a set of issues to explore it." The owner's goal is the execution; the decision time is nominal.
- **Cost:** for the part proposed now (rule 5): research runs over the stored five-minute bars, no table, no code. For the deferred part: no new table; per decision, a few trace fields for conditions near a threshold (rule 4), and one calibration record per estimator version (rule 3). No backtest result changes.

## Review, 2026-12-20

The review recommends revising this record: accept only its research part, and park the runtime rules. Open owner question: accept rule 5 alone ([#1184](https://github.com/SigmaRail/sigmarail/issues/1184), [#1185](https://github.com/SigmaRail/sigmarail/issues/1185)) and park rules 2 to 4?

- **Rule 5 is the decision.** It is research on stored bars and changes no contract.
- **Rules 2 to 4 are deferred** until rule 5's fit and [#819](https://github.com/SigmaRail/sigmarail/issues/819)'s field classification exist. Their Spec issue ([#1183](https://github.com/SigmaRail/sigmarail/issues/1183)) waits with them. They come back as their own record, with the fit's results in it.
- **Rule 3's probability is unproven** until that fit. No run should serve it before then.
- **Rule 5 needs five-minute history,** so it waits on the decision of which intraday source and which symbol key the bars use (0116, proposed, and its review).

Rules keep their numbers so links to them still work.

## Decision

1. **The stand-in stays; this adds facts about it.** An `at_close` backtest still decides on D's stored close as its stand-in for the 15:45 ET price (0098 rule 3). Nothing here changes a decision, an order or a fill. Paper and live are unchanged: they read real 15:45 stand-ins, and 0098 rule 7 measures their drift.
2. **Hard bound from D's bar (deferred).** Any 15:45 trade lies between D's low and D's high. For each condition evaluated at the decision that reads D's bar (a field whose 0098 `live_source` is `recomputed`, on a path not through `lag`, the same walk as 0098's deploy check):
   - **Bounded shape:** a comparison with D's close (any basis, 0043) on one side and nothing from D's bar on the other. Its crossing price is the other side's value. The condition is **at risk** when the crossing lies within D's low to D's high, on the same basis, and **safe** otherwise: no 15:45 price could change it.
   - **Unbounded:** any other condition that reads D's bar, such as a moving average that includes D, D's high or low so far, or D's volume. It is counted separately, never as safe. A new bounded shape is an amendment with its test.
   - A rule with no at-risk and no unbounded condition gives the same answer at any price D traded at.
3. **Chance of a change, for at-risk conditions (deferred; unproven until rule 5's fit).** With `d = |ln(close / crossing)|`:
   - D's volatility from a range-based estimator over D's open, high, low and close: Garman–Klass (`0.5·ln(H/L)² − (2·ln2 − 1)·ln(C/O)²`) or Rogers–Satchell (`ln(H/C)·ln(H/O) + ln(L/C)·ln(L/O)`).
   - The last 15 minutes' move: `σ15 = k · σD · √(15/390)`, where `k` is fitted (rule 5) because the last minutes trade heavier than average. A random walk gives `k = 1`.
   - `p = Φ(−d / σ15)`: the chance that the 15:45 price sat on the other side of the crossing. A rule's estimate is its largest `p` until rule 5 settles how conditions combine.
   - The estimator, `k`, and whether σD reads D's bar alone or a short window are one versioned calibration, chosen by rule 5's results. Each run records the version it used; there is no built-in value.
4. **The run says how exposed it was (deferred).** An `at_close` backtest serves, per slot, through its run facts (0061) to Studio and MCP: decisions with an at-risk rule, decisions with an unbounded rule, the expected number of changed rule answers (the sum of `p`), and how many of those decisions placed an order. The trace keeps each at-risk condition's path, crossing, `d` and `p`. The decision timeline's stand-in step (0101 rule 4) shows the run's numbers beside the #816 measurement, labelled as this run's estimate.
5. **Calibrated against decisions actually made at 15:45 (the decision proposed now).** Research, not a runtime mode. It uses rule 2's bound and rule 3's formula as definitions inside the research only; nothing is served to a run:
   - **Fit:** compare each at-risk condition's `p` with whether it actually changed at the 15:45 price from five-minute bars. Alpaca's consolidated feed covers about 2016 on; the MarketParquet archive covers 2000 on, and its split adjustment cancels within a day, so its 15:45-to-close ratio is usable with its symbol coverage stated (data-sources.md). The fit is not limited to #816's 2024-11 to 2025 window. Which source's bars the fit reads in each year follows the intraday source decision (0116, proposed); until that is settled the fit states the `source` and `feed` of every bar it used.
   - **Comparison:** for a set of strategies, the same run decided on 15:45 prices and on the close over the intraday period: changed decisions, trades and returns. This brings forward 0098's deferred "backtests on a 15:45 stand-in" as a measurement only. A 15:45 backtest mode still needs its own record.
6. **Trade at the open needs no stand-in.** `before_open` decides on data through D−1's close (0015; decision timeline), so no decision reads a price it couldn't know. `market` at `open` fills at D's stored open, which is Sharadar's official opening price (data-sources.md, "Auctions"), the price a market-on-open order gets. The open's modelling gaps are already open: sizing at the last close with the fill at the next open (#777), and stored values dated before they were known (#995). This record adds nothing for the open.

## Why

The owner chose the stand-in for backtests (0098 rule 3), and intraday history doesn't cover every symbol in every year, so it stays. #816 priced it once, for one rule over one window. A strategy's own exposure depends on how often its rules sit near a threshold, so each run should say so. The bound is exact and costs only D's bar. The probability is an estimate, labelled as one, and earns trust only through rule 5's fit. No published flip rate for a given bar shape was found.

Rejected:
- **Dropping or haircutting at-risk decisions in the backtest:** a platform default no document states (principles 3 and 4).
- **A 15:45 backtest mode now:** 0098's reason holds, since intraday coverage thins in early years. Rule 5 measures what it would change first.

## Consequences

- **Depends on** 0098's `live_source` classification (#819, open), which rule 2 reuses, and on rule 5's fit. Rules 2 to 4 and the Spec, Runtime and Backend lines below are deferred with them.
- **Spec:** the bounded-shape classifier and its tests; run-fact and trace field text (0082); the stand-in step's text in `decision_timeline` (0101 rule 2).
- **Runtime:** rule 2's classification and rule 3's estimate at each `at_close` decision; nothing changes what is ordered.
- **Backend, MCP, UI:** rule 4's run facts and their display on the run report.
- **Research:** rule 5's fit and comparison, posted on their issues before this record's runtime part is built.
- **Records:** when the deferred rules are accepted, refined-by lines on 0098 and 0101. An addition only (0066). Rule 5 alone changes no record.

## Example queries (not yet run)

Sketches for rule 5's fit, over `ext_price_5m` as it is stored today. Neither has been run, and neither maps `symbol` to a ticker.

```sql
-- The 15:45 stand-in beside the session's last regular bar, per symbol and session.
SELECT symbol, session_date, source, feed,
       argMaxIf(close, timestamp_utc, toTimeZone(timestamp_utc, 'America/New_York') < toDateTime(concat(toString(session_date), ' 15:45:00'), 'America/New_York')) AS close_1545,
       argMaxIf(close, timestamp_utc, toTimeZone(timestamp_utc, 'America/New_York') < toDateTime(concat(toString(session_date), ' 16:00:00'), 'America/New_York')) AS close_last_regular
FROM ext_price_5m FINAL
WHERE session_date BETWEEN :from AND :to AND adjustment = 'raw'
GROUP BY symbol, session_date, source, feed;
```

```sql
-- Fit check: of at-risk conditions grouped by estimated p, the share that did change at the 15:45 price.
-- at_risk_conditions is the research's own working set (one row per condition: p, changed_at_1545); it is not a stored table.
SELECT floor(p * 10) / 10 AS p_bucket, count() AS conditions, avg(changed_at_1545) AS observed_share
FROM at_risk_conditions
GROUP BY p_bucket ORDER BY p_bucket;
```
