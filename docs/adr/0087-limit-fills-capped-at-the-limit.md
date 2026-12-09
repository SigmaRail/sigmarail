# 0087. Slippage never moves a limit fill past its limit

- **Status:** Accepted (2026-12-08, #717), by the owner under ADR 0066: "Yes across the board", in answer to the Lead's list, whose item 2 was "ADR 0087, capping limit fills at the limit: yes or no?"
- **Date:** 2026-12-08
- **Refined by:** [0096](0096-decide-and-trade-at-the-close.md) (2026-12-09, #816): unchanged in substance: under `at_close` resting orders' next-bar fills are judged on D+1's bar, and a `market` at `close` fill at D's stored close stays uncapped (0096 rule 2).
- **Context doc:** `src/sigmarail_lab/v3/fills.py` (the daily-bar fill model); slippage is applied in two places today: `sigmarail_spec/run_costs.py` `RunCosts.apply` for expression costs, and `src/sigmarail_lab/v3/lean_algorithm.py` (`ConstantSlippageModel`, added to the fill model's price) for version 1 costs. Refines [0028](0028-resting-session-orders.md) rule 4 ("Stated costs and slippage apply on top of these prices") and amends [0046](0046-cost-expressions.md) rule 1 and rule 6 (and so [0007](0007-explicit-run-settings.md)'s slippage). Issue #717.
- **Need:** #33 M3: evidence runs must not credit or charge fills that can't happen. The #715 text review (Execution analyst) found that a limit buy can be recorded above its limit, and a limit sell below it, because slippage is added after the fill model's price.
- **Cost:** none stored. A cap in both places slippage is applied: `RunCosts.apply` must be given the order's limit (it takes none today), and the version 1 path in `lean_algorithm.py`. Plus a focused test for each mode. Results change only for runs that have `limit` or `stop_limit` fills and nonzero slippage.

## Decision

1. **Market and stop fills:** slippage applies on top of the fill model's price, uncapped, as now.
2. **`limit` fills (day orders):** the price after slippage is capped at the limit. A buy pays min(price after slippage, `limit`); a sell gets max(price after slippage, `limit`). A limit order that fills at an open better than its limit can still slip, but only as far as the limit.
3. **`stop_limit` fills:** capped at the limit in the same way. The fill model already keeps the price before slippage at or below the limit.
4. **Costs (amends 0046 rule 1):** `slippage_bps` still reads `fill.price`, the fill model's price, and its value is recorded as evaluated. `fill_price`, which `commission` and `fees` read, becomes the price after slippage and the cap. The dollar slippage recorded for a fill is the difference between `fill_price` and `fill.price`, so a capped fill records less dollar slippage than its `slippage_bps` implies.
5. **Every limit fill is capped,** including a sell limit that fills at the open when a sell stop and a sell limit are both reached in one bar (0028 rule 4). Assumed fills are stop fills and stay uncapped.
6. **Both cost modes (amends 0046 rule 6):** the cap applies to expression costs and to version 1 cost objects, whose `slippage_bps` is capped the same way.

## Why

A real limit order never fills worse than its limit. With slippage applied after the fill price, the runtime recorded impossible fills and charged them to the strategy. That makes limit entries and limit targets look worse than they can be, and leaves the run as M3 evidence on a false price. Capping keeps slippage where it is real (market and stop fills, and limit fills that start better than the limit) and removes it only where the market couldn't produce it. The rejected alternative, applying no slippage to limit fills at all, would credit a limit order that fills at a better open with a price nobody could count on.

## Consequences

- The LEAN runtime developer builds #717: the cap goes in both places slippage is applied, with a focused test per cost mode that a limit buy never fills above its limit and a limit sell never below it.
- A deliberate exception to exact reproduction (0014, 0046): re-running an old run with the fixed runtime can differ on its `limit` and `stop_limit` fills. Stored results stay as recorded.
- The Learn text for limit orders says that slippage can't take a limit fill past its limit.
- Live trading is unchanged: the broker enforces the limit.
