# Execution

The Execution step turns each target into an order. Its one action, **Place an order**, has these
fields:

- **Order type**: **Market**, **Limit**, **Buy stop** or **Buy stop-limit**.
- **When it works**: when in the session the order works, such as **At the open**.
- **Limit price**, for a limit or stop-limit order.
- **Buy stop price**, for a buy stop or stop-limit order, such as a pivot.
- **Time in force**: how long the order rests.
- **Attached stop**: a sell stop that rests at the broker once the entry fills.

Which orders run depends on **When it trades** in Settings:

| When it trades | Market order | Limit, buy stop or buy stop-limit order |
|---|---|---|
| **Trade at the open** | At that session's open | For that day |
| **Trade at the close** | At that close, or at the next session's open | For the next session |

Check refuses any other pair, such as a limit order at the open or the close.

## Every target needs an order rule

An order is needed only when a target differs from what you hold. Unlike the other steps, Execution
can't skip one: a run stops at the first order that no rule matches. So Check looks for the gap
before a run. If your rules could miss a buy or a sell, the strategy isn't runnable, and the message
at the top of the Execution tab names the side and what to add.

A side is covered only when one rule is sure to match every order on it:

| Your Execution rules | What Check finds |
|---|---|
| One rule that is always true | Both sides are covered |
| "Order side equals buy", and "Order side equals sell" | Both sides are covered |
| Order side equals buy **and** the average true range is above 1%; "Order side equals sell" | Buys can be missed: the range can be 1% or less, or unknown |
| The same two, and below them a rule that is always true | Both sides are covered |

Two other kinds of rule don't cover a side by themselves: one that **Once** limits, and one that
depends on a [definition](../glossary.md#def), because Check doesn't look inside definitions here.

Most strategies keep one rule that always matches, as the worked example does with its rule "Market
on open": when true, place a market order at the open. Know what it does below a narrower rule. In
the last row of the table, a stock whose range is 1% or less is still bought, by the last rule. To
skip that buy, put the test in the [Portfolio](portfolio.md) rule that asks for it.

The first matching rule that can place its order wins. A rule whose limit or stop price is unknown
that day places nothing, and the next rule is tried. If no later rule places an order, that stock
gets none that day and the run goes on. Each rule holds one order, and Check refuses a second. To
have a fallback, write another rule with a lower priority.

## How orders fill in a backtest

A backtest fills each order against the session's open, high, low and close:

- Under Trade at the open, a market order fills at that session's open. Under Trade at the close, it
  fills at the close the strategy decides on or at the next session's open, whichever its rule asks
  for.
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
