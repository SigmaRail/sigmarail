# 0023. Market breadth components by point-in-time universe

- **Status:** Accepted; rule 2's McClellan components amended by [0130](0130-mcclellan-series-by-universe.md) (Proposed): their table, warm-ups and added series
- **Date:** 2026-11-29
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), sections 4.3 and 4.8

## Decision

1. `broad_market_breadth` gains a `universe` key. A universe is admitted only with point-in-time membership: `broad_market` (`broad_market_constituents`) and `sp500` (`sp500_membership_periods`). Nasdaq-100 and other index universes wait for a membership history source. Current constituents are never back-filled into the past.
2. Each universe × trading day stores these components:

| Component | Definition |
|---|---|
| `advancers`, `decliners`, `unchanged` | members whose total-return close is above, below or equal to the prior session's |
| `up_volume`, `down_volume` | summed share volume of advancers and of decliners |
| `new_highs_52w`, `new_lows_52w` | members at a 252-session high or low |
| `pct_above_ema10d`, `pct_above_ema21d`, `pct_above_sma50d`, `pct_above_sma200d` | share of members above each average (the existing `sma20d` column stays) |
| `up4`, `down4` | members with a daily total return ≥ +4% or ≤ −4% |
| `mco` | EMA19 − EMA39 of (advancers − decliners) ÷ (advancers + decliners) |
| `mcsi` | running sum of `mco` from the universe's first date |
| `mco_z` | z-score of `mco` over the trailing 2,520 sessions, per [0022](0022-structure-bands-and-extension.md) |

3. Trend states, breadth hooks, composite scores and exposure ladders are **recipes** over these components (§4.8), not stored metrics. Examples are PrimeTrading's uptrend/pullback/correction/rally states, a ">25% and up more than 1 point" hook, a daily breadth composite and a moving-average exposure ladder.

## Why

Regime work in the PrimeTrading Market Model (PTMM) and similar systems reads advance/decline, volume, new highs and lows, % above averages, the 4% ratio and McClellan breadth, all per universe. We already store a single-universe subset. A universe with survivorship bias would make every regime backtest optimistic.

The McClellan inputs are ratio-adjusted because universe size changes over time; raw net advances are not comparable across decades. `mcsi` level depends on its start date, so rules use its direction and its relation to its own average, not its level.

The source's state definitions and composite weights are partly unpublished. Storing our guesses under those names would misstate them; a recipe declares its thresholds and weights in the document, where they can be optimized and reviewed.

## Consequences

- Existing `pct_*` columns keep their meaning for `broad_market`; regime signals read `universe = 'broad_market'` until a strategy chooses otherwise.
- Expressions that compare a breadth value with the prior session need `offset`, which the LEAN row evaluators ignore today (EXPRESSIONS.md). Regime recipes run on the SQL path, or that gap is fixed first.
- Weekly breadth (`56-schema-broad-market-breadth-weekly.sql`) follows the same universe key.
