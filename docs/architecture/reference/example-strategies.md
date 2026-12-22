# Example strategies

**Status:** Accepted (2026-11-30, #86). These are working examples of what a version 3 strategy can express. They are not claims that a strategy is profitable; that is judged by backtests. They are also the shared test fixtures for the editor, edit operations, the runtime and end-to-end tests ([strategy-editing.md](../strategy-editing.md), section 7).

SPY buy-and-hold proves the plumbing, but it uses one rule per slot, no params, no risk management and no state beyond "not held". The four examples below use the capabilities a real strategy needs. Each one is written only with nodes, fields and actions that exist today. Section 8 lists what still can't be expressed.

Files: `packages/sigmarail-spec/examples/v3/<id>.json`. Each file validates with zero diagnostics (`packages/sigmarail-spec/tests/test_examples_v3.py`). Each runs session by session through the runtime against synthetic data (`tests/test_v3_examples_runtime.py`).

`manifest.json`, in the same folder, lists the examples in display order, each with one sentence on what it does ([ADR 0074](../../adr/0074-serve-v3-examples.md)). `tools/build.py` copies the manifest and the files it lists into the package. The backend's `sigmarailStrategyExamples` field and the `GetSigmaRailStrategyExamples` tool serve them through `sigmarail_spec.examples.list_v3_examples()`. To add an example, add its file and its manifest line, then run `build.py`.

**Field units** (checked against production on 2026-11-27): `perf_*` and `total_return_*` are fractions (0.017 = 1.7%). `price_vs_sma*` is the close as a percentage of the average (100 = at the average). `atr_14_pct` is a percentage of the close (2.5 = 2.5%). `security_type` takes the values `common_stock`, `etf`, `adr`, `preferred`, `cef`, `etn`, `unit` and `other`. Params have no integer type; whole numbers are `number` params.

## 1. `liquid-rs-leaders`: relative-strength leaders, rebalanced daily

Holds up to N liquid common stocks, bought above their 200-day average, taking the highest relative strength first. It buys at a rating of `min_rs` or more and sells when the rating falls below `exit_rs` or the stock is no longer in the Universe. Falling below the 200-day average doesn't sell. A rating between the two neither buys nor sells. The ranges of the two params meet at 75, so the sell number can't be above the buy number. The Universe leaves out ratings below 50, the lowest `exit_rs` allows, so that floor never sells a stock the sell number would keep. The floor and the 50,000,000 minimum also keep the run's record small: by estimate, a one-year backtest fits under the size limit and a two-year one may not.

| Part | Content |
|---|---|
| Params | `max_names` 10 (5–20); `min_rs` 80 (75–95); `exit_rs` 70 (50–75); `min_dollar_volume` 50,000,000 |
| Defs | `liquid`: `security_type == "common_stock"` and `closeunadj >= 10` and `adv20_dollar >= param.min_dollar_volume` |
| Universe | query: `def.liquid` and `rs_rating >= 50`, order `rs_rating` desc, then `ticker` asc, no limit; rule `u1`: true → include |
| Alpha | `a1`: `rs_rating >= param.min_rs` and `price_above_sma200d` → insight up, 1 day |
| Portfolio | `p1` (priority 10): `pos.is_open` and `is_known(row.rs_rating)` and (not `row.in_universe` or `row.rs_rating < param.exit_rs`) → exit. `p2`: not `pos.is_open` and not `order.is_pending` → target_weight `0.95 ÷ param.max_names` |
| Allocation | order `rs_rating` desc, then `ticker` asc; `max_positions` `param.max_names`; `max_weight` 0.1; `max_exposure` 0.95; `cash_buffer` 0.02; `overflow` skip |
| Risk | none |
| Execution | `e1`: true → market on close |

**Exercises:** params in rules and allocation; a def; an allocation ranking; separate buy and sell numbers; exits for names that left the universe (`row.in_universe`); keeping a holding whose data is missing (`is_known`); rule priority.

**Runtime scenario:** the 10 highest-rated of 12 names are bought at 9.5% each. When one drops out of the query, it is sold and the 11th takes its slot in the same session. In a second scenario a stock rated 75 is not bought, but a holding rated 75 is kept; one rated 69 is sold, and so is one rated 85 that has left the Universe. A holding with no data row, or no rating, is kept that day.

**Known limit:** a missing rating never sells, so a holding whose data doesn't come back is not sold by these rules. With a known rating, a missing price or dollar volume still sells, because the stock fails the Universe filter.

## 2. `trend-template-breakout`: trend template with a risk ladder

Buys trend-template leaders near their highs. Size comes from a fixed account risk per trade. The stop moves to breakeven at 2R, a third of the position is sold at 3R, and a stop-out or a close below the 50-day average starts a cooldown.

| Part | Content |
|---|---|
| Params | `risk_pct` 0.01 (0.0025–0.02); `stop_atr` 2 (1–4); `max_names` 6 (2–12) |
| Defs | `stop_distance`: `pos.entry_price × row.atr_14_pct × param.stop_atr ÷ 100`. The ATR is used as a percentage, so the stop is on the raw price basis (ADR 0015); `atr_14` itself is split-adjusted and can't be mixed with raw prices. |
| Universe | query: `minervini_tt_all_conditions_full` and `rs_rating >= 80` and `price_within_25pct_52w_high` and `closeunadj >= 10` and `adv20_dollar >= 10,000,000`; order `rs_rating` desc; limit 50. `u1`: true → include |
| Alpha | `a1`: `breakout_signal` → insight up, 5 days, confidence `rs_rating ÷ 100` |
| Portfolio | `p1`: not `pos.is_open` and not `order.is_pending` and not `sym.cooldown_active` → target_quantity `acct.equity × param.risk_pct ÷ (closeunadj × atr_14_pct × param.stop_atr ÷ 100)` |
| Allocation | order `rs_rating` desc, then `ticker` asc; `max_positions` `param.max_names`; `max_weight` 0.25; `max_exposure` 1.0; `cash_buffer` 0; `overflow` scale |
| Risk | `r0` (priority 40): `is_known(pos.stop)` and `pos.last_price < pos.stop` → exit_fraction 1, cooldown 10. This is the decision-time stop of ADR 0015. `r1` (priority 30): not `is_known(pos.stop)` → set_stop `pos.entry_price − def.stop_distance`. `r2` (priority 20, once per position): `pos.r >= 2` → set_stop `pos.entry_price`. `r3` (priority 10, once per position): `pos.r >= 3` → exit_fraction 0.33. `r4`: not `row.price_above_sma50d` → exit_fraction 1, cooldown 10. `r4` uses the precomputed flag because `closeunadj` (raw) can't be compared with `sma50d` (split-adjusted). |
| Execution | `e1`: true → market on open |

**Exercises:** share-count sizing from account state (account money is raw-basis dollars, so equity ÷ raw price is a share count); `is_known`; setting and enforcing stops; `once`; priority ordering; partial exits; a cooldown set by Risk and read by Portfolio (`sym`); `overflow: scale`; mixed price bases rejected by the validator.

**Runtime scenario:**
1. Buy 200 shares ($100,000 × 1% ÷ $5 risk per share).
2. The stop is set at 95, then moved to 100 at 2R.
3. At 3R, sell floor(200 × 0.33) = 66 shares.
4. The close falls below 100: sell the remaining 134 and start the cooldown.
5. No re-entry follows, although the breakout flag stays on.

Allocation can't order by `cand.*` fields: its order keys read only the query's row fields and params, so the example orders by `rs_rating`.

A slot-by-slot walk through this scenario, with every session's decisions and account state, is in [trend-template-breakout.md](trend-template-breakout.md).

## 3. `pullback-in-uptrend`: short-term mean reversion

Buys a liquid stock in a long-term uptrend after a sharp short pullback. It exits on recovery or after a fixed number of sessions, and waits before buying the same name again.

| Part | Content |
|---|---|
| Params | `pullback` −0.05 (−0.15 to −0.02); `hold_days` 5 (2–10); `max_names` 8 (3–15) |
| Universe | query: `security_type == "common_stock"` and `adv20_dollar >= 20,000,000` and `price_above_sma200d` and `coalesce(perf_5d, 0) <= param.pullback`; order `perf_5d` asc; limit 40. `u1`: true → include |
| Alpha | `a1`: true → insight up, `param.hold_days` days |
| Portfolio | `p1` (priority 10): `pos.is_open` and (`pos.days_held >= param.hold_days` or `row.price_vs_sma20 >= 100`) → exit. `p2`: not `pos.is_open` and not `order.is_pending` and `row.price_vs_sma20 < 100` and `coalesce(sym.days_since_exit, 1000) >= param.hold_days` → target_weight `if(row.atr_14_pct > 4, 0.06, 0.12)` |
| Allocation | order `perf_5d` asc, then `ticker` asc; `max_positions` `param.max_names`; `max_weight` 0.12; `max_exposure` 0.9; `cash_buffer` 0.05; `overflow` skip |
| Risk | `r1`: `pos.return <= −0.08` → exit_fraction 1 |
| Execution | `e1`: true → market on close |

**Exercises:** `coalesce` for missing data (ADR 0003); time-based exits from `pos.days_held`; a re-entry wait from `sym.days_since_exit`; `if` in sizing; volatility-scaled weights; a percentage stop without `set_stop`.

**Runtime scenario:** a 3%-ATR name gets 12% and a 5%-ATR name 6%. The second is sold when it recovers above its 20-day average, and the first after 5 sessions. Neither is bought back while the pullback condition still holds.

## 4. `etf-momentum-rotation`: ETF rotation

Holds the 3 ETFs with the best three-month performance, and goes to cash when none is above its 200-day average.

| Part | Content |
|---|---|
| Params | `top_n` 3 (1–6) |
| Universe | query: `security_type == "etf"` and `adv20_dollar >= 50,000,000`; order `perf_3m` desc; limit 20. `u1`: `price_above_sma200d` → include |
| Alpha | `a1`: true → insight up, 21 days, weight `perf_3m` |
| Portfolio | `p1` (priority 10): `pos.is_open` and `is_known(row.perf_3m)` and `is_known(row.price_above_sma200d)` and not `row.in_universe` → exit. `p2`: not `pos.is_open` and not `order.is_pending` and `row.in_universe` → target_weight `0.95 ÷ param.top_n` |
| Allocation | order `perf_3m` desc, then `ticker` asc; `max_positions` `param.top_n`; `max_weight` 0.34; `max_exposure` 0.95; `cash_buffer` 0; `overflow` skip |
| Risk | none |
| Execution | `e1`: true → market on close |

**Exercises:** an ETF universe (ADR 0016); a Universe rule that leaves out some query rows, which then read `row.in_universe` false; insight weight; going to cash when no names qualify; keeping a holding whose data is missing (`is_known`).

**Runtime scenario:** the best-momentum ETF is below its average and left out; the next three are bought. When all fall below their averages, all are sold and nothing is bought. A holding with no data row, no three-month return or no 200-day average flag is kept that day.

**Known limit:** a missing row, three-month return or 200-day average flag never sells, so a holding whose data doesn't come back is not sold by these rules. A missing dollar volume does sell, because the ETF then fails the Universe filter.

**Authoring note:** an insight lives for its whole period, even after the symbol leaves the universe, so Portfolio still sees it as a candidate. An entry rule that should buy only members must test `row.in_universe`.

## 5. Capability coverage

| Capability | SPY | 1 | 2 | 3 | 4 |
|---|---|---|---|---|---|
| params, defs | | ✓ | ✓ | ✓ | ✓ |
| allocation ranking, caps | | ✓ | ✓ | ✓ | ✓ |
| exits for names that left the universe | | ✓ | | | ✓ |
| `target_quantity` from account state | | | ✓ | | |
| stops, `once`, priority | | | ✓ | | |
| partial exits, cooldown (`sym`) | | | ✓ | | |
| missing data (`coalesce`, `is_known`) | | ✓ | ✓ | ✓ | ✓ |
| time-based exits, re-entry wait | | | | ✓ | |
| `if` | | | | ✓ | |
| Universe rules that leave rows out | | | | | ✓ |

## 6. Sizing from factors (ADR 0034)

A Universe query field ranks any number among the day's rows that pass `where`, optionally within a group:

```json
"rs_pct": {"type": "rank", "of": {"type": "ref", "ns": "row", "field": "rs_rating"}, "direction": "desc",
           "within": {"type": "ref", "ns": "row", "field": "sector"}}
```

Alpha combines factors into the insight's `confidence`, for example
`min(1, 0.5 × row.rs_pct + 0.3 × row.trend_pct + 0.2 × row.volume_pct)`. Portfolio sizes with one visible rule:
`target_weight = min(param.max_weight, param.risk_pct ÷ (param.atr_mult × row.atr_14_pct) × cand.confidence × max(param.min_scale, regime.score))`.
A rank-based exit is a Portfolio rule such as `row.rs_pct < param.hold_rank → exit`.
A holding that has left the universe (`row.in_universe` false) is ranked against the same day's rows that pass `where`, as if it were added to them (ADR 0041). So a hold buffer works: `where` and `limit` pick entries near the top, for example the top 10% by `rs_pct`, and the rule keeps a name until its rank falls below `param.hold_rank`, for example 0.70.

## 7. History over a ticker's sessions (ADR 0039)

Five Universe query nodes read the ticker's own screener sessions, counted back from the data date: `lag`, `window` (`mean`, `max`, `min`, `sum`, `std`), `count`, `since` and `value_at`. `sessions` is a whole-number literal or a parameter with `min` and `max` from 1 to 504. A ticker with too few sessions, or an unknown input inside the window, gives an unknown result. Rules read the results as row fields.

```json
"high_20": {"type": "window", "fn": "max", "of": {"type": "ref", "ns": "row", "field": "highadj"},
            "sessions": {"type": "lit", "value": 20}}
```

Recipes, written in the query's `where` or as fields:

- crossover: `close > sma50d` and `lag(close, 1) ≤ lag(sma50d, 1)`;
- N sessions in a row: `count(close > lag(close, 1), param.n) = param.n`;
- a setup, then a trigger within 10 sessions: `is_known(since(setup, 10))` and `highadj > value_at(setup, highadj, 10)`.

A history input can't be a `raw` price (`closeunadj`), because a split inside the window would change it. A comparison within the session can read one: `count(closeunadj >= 5, 20) = 20` is twenty sessions traded at $5 or more ([ADR 0049](../../adr/0049-raw-history-inputs.md)).

## 8. Not expressible yet

These are gaps for M2 and later, not things the examples work around:

- **Another symbol's fields:** a rule can't read them. Market fields (`mkt.*`) are the exception: a rule can gate on SPY being above its 200-day average with `mkt.s_ma200_macro_raw > 0` (ADR 0033).
- **Allocation by candidate fields:** allocation order keys can't read `cand.confidence` or `cand.weight`.
- **Short positions:** version 1 is long only (ADR 0011).
