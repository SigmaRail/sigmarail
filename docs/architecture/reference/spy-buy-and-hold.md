# Reference strategy: SPY buy-and-hold, expected results

**Status:** Accepted acceptance test for implementation step 5. The strategy document is section 4.7 of [strategy-expression-architecture.md](../strategy-expression-architecture.md), with the allocation block from [ADR 0013](../../adr/0013-portfolio-allocation.md).

## Fixture assumptions

These are test inputs, not defaults. Each is stated in the fixture's run spec ([ADR 0007](../../adr/0007-explicit-run-settings.md)).

| Item | Value |
|---|---|
| Cash | $100,000.00 |
| Fees, slippage | $0, none |
| Target | `param.target` = 0.95 |
| Allocation | `max_positions` 1, `max_weight` 0.95, `max_exposure` 0.95, `cash_buffer` 0, `overflow` skip |
| Quantity | floor(target × equity ÷ last raw close), whole shares |
| Timing | decide before open of session D on D−1 data; market-on-open orders ([ADR 0015](../../adr/0015-timing-price-basis-stops.md)) |
| Prices (raw) | D0 close 500.00; D1 open 502.00, close 505.00; D2 open 506.00, close 504.00; D3 open 503.00, close 508.00 |

## Case 1: order fills

| Session | Universe | Alpha | Portfolio rule `p1` | Allocation | Execution | Fill and state after the session |
|---|---|---|---|---|---|---|
| D1 | SPY included | insight up, 1 day | matches: not open, not pending → target 0.95 | SPY at 0.95 | buy 190 at open | 190 @ 502.00 = $95,380.00; cash $4,620.00; equity $100,570.00 |
| D2 | SPY included | insight up | no match: `pos.is_open` | no change | no order | equity 190 × 504.00 + 4,620.00 = $100,380.00 |
| D3 | SPY included | insight up | no match | no change | no order | equity 190 × 508.00 + 4,620.00 = $101,140.00 |

190 = floor(0.95 × 100,000 ÷ 500.00).

## Case 2: first order rejected

Same prices. The broker rejects the D1 order for insufficient buying power.

| Session | Portfolio rule `p1` | Execution | State after the session |
|---|---|---|---|
| D1 | matches → target 0.95 | buy 190 at open, **rejected** | no position; `order.last_status` = rejected, `order.is_pending` = false; cash $100,000.00 |
| D2 | matches again: not open, not pending → target 0.95 | buy 188 at open | 188 = floor(0.95 × 100,000 ÷ 505.00); fill 188 @ 506.00 = $95,128.00; cash $4,872.00; equity 188 × 504.00 + 4,872.00 = $99,624.00 |
| D3 | no match | no order | equity 188 × 508.00 + 4,872.00 = $100,376.00 |

## Checks

- Each session's rule trace shows the rule results above, including `unknown` parts if any.
- Exactly one order per case fills; no duplicate orders while one is pending.
- A dividend credits cash and buys nothing, because no rule reinvests.
- Cash, position value and equity reconcile to $0.01 every session, without balancing entries.
- The benchmark and schedule anchor do not create SPY orders on their own.
