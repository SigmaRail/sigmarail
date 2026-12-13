# Execution

The Execution step turns each target into an order. Its one action, **Place an order**, has these
fields:

- **Order type**: **Market**, **Limit**, **Buy stop** or **Buy stop-limit**.
- **When it works**: when in the session the order works, such as **At the open**.
- **Limit price**, for a limit or stop-limit order.
- **Buy stop price**, for a buy stop or stop-limit order, such as a pivot.
- **Time in force**: how long the order rests.
- **Attached stop**: a sell stop that rests at the broker once the entry fills.

## Every target needs an order rule

Unlike the other steps, Execution can't do nothing. Every target must match an order rule, or the
run stops. The first matching rule's order wins. Most strategies keep one rule that always
matches, as the worked example does with its rule "Market on open": when true, place a market
order at the open.

An order is placed only when a target differs from what is held.

## How orders fill in a backtest

A backtest fills each order against the session's open, high, low and close:

- A market order fills at the open, or at the close under Trade at the close.
- A buy limit fills when the low reaches the limit.
- A buy stop fills when the high reaches the stop, or at the open if the stock opens above it,
  which is worse. It rests for one session; the rules place it again at the next decision if they
  still want it.
- An attached stop the stock opens below fills at the open.

Slippage from the run's costs then moves each fill against you, but never past a limit order's
limit.

See [Order](../glossary.md#order), [Entry stop](../glossary.md#entry_stop),
[How a daily bar fills an order](../glossary.md#daily_bar_fill) and
[When no rule matches](../glossary.md#no_match) in the glossary.

Back to [Writing a strategy](README.md). Next: [Backtests](../backtests.md).
