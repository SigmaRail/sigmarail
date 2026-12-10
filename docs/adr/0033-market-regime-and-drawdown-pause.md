# 0033. Strategies read the market regime and pause after an account drawdown

- **Status:** Accepted (2026-12-01, #112)
- **Date:** 2026-12-01
- **Refined by:** [0096](0096-decide-and-trade-at-the-close.md) (2026-12-09, #816): rule 1's `mkt` and the regime are read as of the data date. Under `at_close` that is the decision session D itself (0096 rule 3).
- **Refined by:** [0098](0098-live-decisions-at-the-close.md) (proposed, 2026-12-09, #819): live `at_close` reads a stand-in market row built at 15:45; fields with no live source (`s_vix`, `s_risk_off` and their raw values) are refused at deploy, not filled in.
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), sections 4.2 (namespaces) and 4.6 (slots); [example-strategies.md](../architecture/reference/example-strategies.md) section 6

## Decision

1. **`mkt` namespace.** Every slot's rules can read one market row per decision from `regime_signals_canonical`, the regime table SigmaRail builds. It is read as of the same data date as the screener (ADR 0015). Fields keep their source names (ADR 0021), for example `s_ma200_macro`, `s_breadth200` and `s_breadth50`. A missing row makes every `mkt` field unknown (ADR 0003).
2. **Optional `regime` block** in the strategy document declares a confirmed regime state:

   | Field | Meaning |
   |---|---|
   | `weights` | `mkt` field → weight; the score is the weighted mean |
   | `threshold` | the score at or above which a day counts as on |
   | `confirm_on`, `confirm_off` | consecutive on or off days needed to switch the state |
   | `missing` | `block` (a missing row counts as an off day) or `allow` |

   Rules read it as namespace `regime`: `score` and `on`. The block only computes the state. What it does is written as ordinary rules: for example, a Portfolio rule that opens nothing unless `regime.on`, or sizes by `regime.score`.
3. **Account drawdown and pause.** `acct` gains `peak_equity` and `drawdown` = (peak − equity) ÷ peak, both measured on settled equity at each decision, and `paused`. A new Risk effect, `pause_entries` with `days` (calendar days), sets `paused`. While paused, entry effects are ignored; exits still run. When the pause ends, `peak_equity` resets to current equity. Flattening is a separate effect in the same rule, for example `exit_fraction 1` on every open position.
4. **Acceptance test.** The four legacy strategies that use these rules (Baseline Momentum, Kullamägi breakout, Minervini simple, Minervini composite) are ported as exact copies. Each port must reproduce the legacy run's entries, exits and regime days on the same data, and every difference must be explained.

## Why

The owner chose on 2026-12-01 to port these strategies as exact copies first. All four flatten and pause for 20 days after a 10% drawdown. The three swing strategies (`swing-minervini-simple-`, `swing-minervini-composite-` and `swing-kullamaggie-breakout-proxy-exp-20261123`) also have an identical gate on `regime_signals_canonical`:
- weights 0.40/0.35/0.25, threshold 0.5;
- 3 days to turn on, 1 day to turn off, and missing data blocks;
- new entries blocked, and exposure scaled with a floor of 0.15.

Baseline Momentum declares no regime source, or `screener`; its port settles which regime, if any, it really used. Version 3 has no way to read the market or account history (example-strategies.md §6). A declared block reproduces `RegimeGateEvaluator` exactly, because its confirmation counts need history that expressions don't have. Keeping the actions as rules leaves one place where behaviour is written (ADR 0005).

## Consequences

- The Spec gains the `mkt` and `regime` namespaces, the `regime` block, the three `acct` fields, the `pause_entries` effect, examples and generated documents. ADR 0012's field table grows by these fields.
- The runtime reads `regime_signals_canonical` once per decision, and run capture records the rows read (ADR 0014).
- The source is `regime_signals_canonical`, with no fallback. The legacy runtime's implicit `composed` default (#47) does not apply to version 3, and another source needs a new record.
- Other market inputs, such as another symbol's price, are outside this record.
