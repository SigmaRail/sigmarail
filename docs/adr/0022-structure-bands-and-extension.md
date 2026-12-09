# 0022. Moving-average structure bands and volatility-scaled extension metrics

- **Status:** Accepted
- **Date:** 2026-11-29
- **Refined by:** [0096](0096-decide-and-trade-at-the-close.md) (2026-12-09, #816): "completed weeks through D−1" means completed through the data date. Under `at_close` the data date is the decision session, so a Friday decision sees its own week as completed (0096 rule 3).
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), section 4.3

## Decision

Add these stored metrics (ticker × trading day, `split_adjusted` basis, except where noted):

| Metric | Definition | Warm-up |
|---|---|---|
| `ema21d`, `ema21d_high`, `ema21d_low` | 21-session EMA of close, high, low; α = 2/22, seeded with the 21-session SMA | 21 sessions |
| `structure21d_trend` | `up` when all three EMAs are above the prior session's values, `down` when all three are below, else `neutral` | 22 sessions |
| `ext21d_atr` | (close − `ema21d`) ÷ `atr_14` | 21 sessions |
| `ext50d_atr` | (close − `sma50d`) ÷ `atr_14` | 50 sessions |
| `ext10w_atr` | (weekly close − `sma10w`) ÷ weekly ATR(14), from the last completed week | 14 weeks |
| `ext21d_z`, `ext21d_pct` | z-score and percentile rank of `ext21d_atr` against the ticker's trailing 2,520 sessions | 504 sessions |
| `ext10w_z`, `ext10w_pct` | the same for `ext10w_atr`, over 520 weeks | 104 weeks |
| `adr_20d_pct` | 100 × (mean of high ÷ low over 20 sessions − 1) | 20 sessions |

The z-score uses the population mean and standard deviation over the window, including the current value. The percentile is the share of window values at or below the current one. `ext21d_z_n` and `ext10w_z_n` store how many values the window held, so rules can require a longer history than the warm-up.

## Why

Pullback-to-structure strategies define entry, stop and trail against a 21-day EMA band of highs, closes and lows. They gate entries by distance from it in ATR, and gauge extremes by how unusual that distance is for the instrument. The PrimeTrading material (Alex's wiki "21dma-structure" and "EXT-Z D/W" tools, and his Prime Reports) is the reference. Its buy area, −0.5 to +1 ATR from the 21 EMA and 0 to +4 ATR above the 10-week SMA, needs exactly these inputs. The names describe the formula, not the source system ([0021](0021-source-field-names.md)), and the source leaves ADR's length unspecified, so 20 sessions is our choice.

`ema21d` already appears in the screener, but `02-schema-daily_metrics.sql` populates it as `NULL`, so no 21-EMA rule evaluates today.

## Consequences

- The EMAs need a computation that is correct under chunked loads: a recursive fold or a seeded state carried across chunks. A fixed-window approximation is not allowed.
- ClickHouse `exponentialMovingAverage(x)` takes a half-life, not α. The weekly EMAs in `04-schema-weekly-metrics.sql` pass 2/(n+1) and are re-checked against a reference EMA under this record.
- A Risk rule that sets a stop from `ema21d_low` converts it to `raw` ([0015](0015-timing-price-basis-stops.md)) by multiplying by that session's `closeunadj` ÷ `close`.
- The weekly metrics use only completed weeks through D−1, so they change once a week.
- Each metric returns `NULL` until its warm-up is met ([0003](0003-three-valued-logic.md)). The z and percentile windows are the heaviest transform; a parity test checks them against a pandas reference on synthetic series.
- The ATR length (14) and z window (10 years) are fixed per version. Changing either is a new metric version.
- `structure21d_trend` compares with one session earlier and can flip near turns. Strategies smooth it in rules (for example, `up` for 3 sessions) rather than in the metric.
