# Example strategies

**Status:** Accepted (2026-11-30, #86). These are working examples of what a version 3 strategy can express. They are not claims that a strategy is profitable; that is judged by backtests. They are also the shared test fixtures for the editor, edit operations, the runtime and end-to-end tests ([strategy-editing.md](../strategy-editing.md), section 7).

SPY buy-and-hold proves the plumbing, but it uses one rule per slot, no params, no risk management and no state beyond "not held". The four examples below use the capabilities a real strategy needs. Each one is written only with nodes, fields and actions that exist today. Section 6 lists what still can't be expressed.

Files: `packages/sigmarail-spec/examples/v3/<id>.json`. Each file validates with zero diagnostics.

## 1. `liquid-rs-leaders`: relative-strength leaders, rebalanced daily

Holds up to N liquid common stocks with the highest relative strength. It exits a name when it falls out of leadership.

| Part | Content |
|---|---|
| Params | `max_names` integer 10 (5–20); `min_rs` number 80 (70–95); `exit_rs` number 70 (50–85); `min_dollar_volume` number 20,000,000 |
| Defs | `liquid`: `security_type == "common_stock"` and `closeunadj >= 10` and `adv20_dollar >= param.min_dollar_volume` |
| Universe | query: `def.liquid` and `rs_rating >= param.min_rs`, order `rs_rating` desc, limit 100; rule `u1`: true → include |
| Alpha | `a1`: `price_above_sma200d` → insight up, 1 day |
| Portfolio | `p1` (priority 10): `pos.is_open` and (not `row.in_universe` or `row.rs_rating < param.exit_rs`) → exit. `p2`: not `pos.is_open` and not `order.is_pending` → target_weight `0.95 ÷ param.max_names` |
| Allocation | order `rs_rating` desc, then `ticker` asc; `max_positions` `param.max_names`; `max_weight` 0.1; `max_exposure` 0.95; `cash_buffer` 0.02; `overflow` skip |
| Risk | none |
| Execution | `e1`: true → market on open |

**Exercises:** params in rules and allocation; a def; an allocation ranking; exits for names that left the universe (`row.in_universe`); rule priority.

## 2. `trend-template-breakout`: trend template with a risk ladder

Buys stage 2 leaders near their highs. Size comes from a fixed account risk per trade. The stop moves to breakeven at 2R, a third of the position is sold at 3R, and a cooldown follows a stop-out.

| Part | Content |
|---|---|
| Params | `risk_pct` 0.01 (0.0025–0.02); `stop_atr` 2.0 (1–4); `max_names` 6 |
| Defs | `stop_distance`: `pos.entry_price × row.atr_14_pct ÷ 100 × param.stop_atr`. The ATR is used as a percentage, so the stop is on the raw price basis (ADR 0015); `atr_14` itself is split-adjusted and must not be mixed with raw prices. |
| Universe | query: `minervini_tt_all_conditions_full` and `rs_rating >= 80` and `price_within_25pct_52w_high` and `closeunadj >= 10` and `adv20_dollar >= 10,000,000`; order `rs_rating` desc; limit 50. `u1`: `sym.cooldown_active` → exclude. `u2`: true → include |
| Alpha | `a1`: `breakout_signal` → insight up, 5 days, confidence `rs_rating ÷ 100` |
| Portfolio | `p1`: not `pos.is_open` and not `order.is_pending` → target_quantity `acct.equity × param.risk_pct ÷ (closeunadj × atr_14_pct ÷ 100 × param.stop_atr)` |
| Allocation | order `cand.confidence` desc; `max_positions` `param.max_names`; `max_weight` 0.25; `max_exposure` 1.0; `cash_buffer` 0; `overflow` scale |
| Risk | `r1` (priority 30): `not is_known(pos.stop)` → set_stop `pos.entry_price − def.stop_distance`. `r2` (priority 20, once per position): `pos.r >= 2` → set_stop `pos.entry_price`. `r3` (priority 10, once per position): `pos.r >= 3` → exit_fraction 0.33. `r4`: `not row.price_above_sma50d` → exit_fraction 1, then cooldown 10. `r4` uses the precomputed flag because `closeunadj` (raw) can't be compared with `sma50d` (split-adjusted). |
| Execution | `e1`: true → market on open |

**Exercises:** share-count sizing from account state; `is_known`; stops; `once`; priority ordering; partial exits; cooldown read back in the Universe; insight confidence used for allocation; `overflow: scale`; mixed price bases checked by the validator.

## 3. `pullback-in-uptrend`: short-term mean reversion

Buys a liquid stock in a long-term uptrend after a sharp short pullback. It exits on recovery or after a fixed number of sessions.

| Part | Content |
|---|---|
| Params | `pullback` number −0.05; `hold_days` integer 5 (2–10); `max_names` 8 |
| Universe | query: `security_type == "common_stock"` and `adv20_dollar >= 20,000,000` and `price_above_sma200d` and `coalesce(perf_5d, 0) <= param.pullback`; order `perf_5d` asc; limit 40. `u1`: true → include |
| Alpha | `a1`: true → insight up, `param.hold_days` days |
| Portfolio | `p1` (priority 10): `pos.is_open` and (`pos.days_held >= param.hold_days` or `row.price_vs_sma20 > 0`) → exit. `p2`: not `pos.is_open` and not `order.is_pending` → target_weight `if(row.atr_14_pct > 4, 0.06, 0.12)` |
| Allocation | order `perf_5d` asc; `max_positions` `param.max_names`; `max_weight` 0.12; `max_exposure` 0.9; `cash_buffer` 0.05; `overflow` skip |
| Risk | `r1`: `pos.return <= −0.08` → exit_fraction 1 |
| Execution | `e1`: true → market on open |

**Exercises:** `coalesce` for missing data (ADR 0003); time-based exits from `pos.days_held`; `if` in sizing; volatility-scaled weights; a percentage stop without `set_stop`.

**Before writing the file:** confirm the units of `perf_5d` and `price_vs_sma20` (fraction or percent). Their catalog descriptions only say "From daily_metrics_derived".

## 4. `etf-momentum-rotation`: ETF rotation

Holds the 3 ETFs with the best three-month performance, and goes to cash when none is above its 200-day average.

| Part | Content |
|---|---|
| Params | `top_n` integer 3 |
| Universe | query: `security_type == "etf"` and `adv20_dollar >= 50,000,000`; order `perf_3m` desc; limit 20. `u1`: `price_above_sma200d` → include |
| Alpha | `a1`: true → insight up, 21 days, weight `perf_3m` |
| Portfolio | `p1` (priority 10): `pos.is_open` and not `row.in_universe` → exit. `p2`: not `pos.is_open` and not `order.is_pending` → target_weight `0.95 ÷ param.top_n` |
| Allocation | order `cand.weight` desc; `max_positions` `param.top_n`; `max_weight` 0.34; `max_exposure` 0.95; `cash_buffer` 0; `overflow` skip |
| Risk | none |
| Execution | `e1`: true → market on open |

**Exercises:** an ETF universe (ADR 0016); a Universe rule that excludes some query rows; insight weight carried into allocation; going to cash when no names qualify.

**Before writing the file:** confirm `security_type` uses the value `etf` and that ETFs have `perf_3m` and `price_above_sma200d`.

## 5. Capability coverage

| Capability | SPY | 1 | 2 | 3 | 4 |
|---|---|---|---|---|---|
| params, defs | | ✓ | ✓ | ✓ | ✓ |
| allocation ranking, caps | | ✓ | ✓ | ✓ | ✓ |
| exits for names that left the universe | | ✓ | | | ✓ |
| `target_quantity` from account state | | | ✓ | | |
| stops, `once`, priority | | | ✓ | | |
| partial exits, cooldown | | | ✓ | | |
| missing data (`coalesce`, `is_known`) | | | ✓ | ✓ | |
| time-based exits | | | | ✓ | |
| `if` | | | | ✓ | |
| Universe rules that exclude | | | ✓ | | ✓ |

## 6. Not expressible yet

These are gaps for M2 and later, not things the examples work around:

- **Market regime gates:** a rule can't read another symbol, such as "SPY above its 200-day average" (#47).
- **Cross-sectional ranks of arbitrary expressions:** no `rank` node. The examples use `rs_rating`, which is already a percentile.
- **History functions:** no `lag`, rolling windows or crossovers inside expressions. Only precomputed screener fields are available.
- **Limit and close orders:** the runtime accepts only market-on-open orders (`runtime.py`).
- **Short positions:** version 1 is long only (ADR 0011).
