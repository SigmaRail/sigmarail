# Risk

The Risk step protects what the strategy holds: it sets stops, sells, and pauses buying. Under
**Risk mode**, choose **No Risk rules** to leave the step empty, or **Risk rules** to write them.

## Risk actions

- **Set the stop**: store a price on the position, below which you mean to sell.
- **Sell part of the position**: sell a fraction of it. Selling a fraction of 1 sells it all and
  is terminal.
- **Start a cooldown**: start a waiting period, in sessions, on the stock.
- **Pause new entries**: stop new positions for a number of calendar days. Exits still run.

A stop is a price, in raw prices, not an order at the broker. A Risk rule compares the last close
with it and sells. Under Trade at the open, that sale fills at the next open, often below the
stop. To rest a sell stop at the broker instead, attach one to the entry order in
[Execution](execution.md).

A cooldown blocks nothing by itself. Only rules that read it act on it, such as the worked
example's Portfolio rule, which buys nothing while a cooldown is running.

## The worked example: a risk ladder

The worked example's five Risk rules run from the highest priority down:

| Rule | Priority | When | Then |
|---|---|---|---|
| Stopped out: sell all and cool down | 40 | the stop is known and the last close is below it | sell all; cool down 10 sessions |
| Initial stop | 30 | the stop is not known | set the stop at the average entry price less the stop distance |
| Breakeven at 2R, once per position | 20 | the gain is at least 2R | set the stop at the average entry price |
| Sell a third at 3R, once per position | 10 | the gain is at least 3R | sell 0.33 of the position |
| Exit below the 50-day average | 0 | the close is not above the 50-day moving average | sell all; cool down 10 sessions |

R measures the gain in units of the first risk: (last close − average entry price) ÷ (average
entry price − first stop). Bought at $100 with a first stop at $92, 1R is $8, so a close of $116
is 2R.

Two things in this ladder are worth copying:

- **Unknown is handled on purpose.** Before the first stop is set, the stop is unknown, and a test
  that reads it is neither true nor false. The first rule asks whether the stop is known before it
  compares, and the second sets a stop exactly when there is none.
- **Selling all is terminal.** When the first rule sells, the rules below are skipped for that
  stock, so the last rule doesn't sell it a second time.

See [Stop](../glossary.md#stop), [R (R-multiple)](../glossary.md#r),
[Cooldown](../glossary.md#cooldown), [Entry pause](../glossary.md#pause) and
[Unknown](../glossary.md#unknown) in the glossary.

Back to [Writing a strategy](README.md). Next: [Execution](execution.md).
