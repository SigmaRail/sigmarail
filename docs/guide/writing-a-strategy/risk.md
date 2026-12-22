# Risk

The Risk step answers one question: what would make you sell, or stop buying? It sets stops, sells,
and pauses buying. Under **Risk mode**, choose **Risk rules** to write them, or **No Risk rules**
to leave the step empty. With no Risk rules, the strategy sells only through a Portfolio rule or
a stop attached to the entry order.

## Risk actions

- **Set the stop**: store a price on the position, below which you mean to sell.
- **Sell part of the position**: sell a fraction of it. Selling a fraction of 1 sells it all.
- **Start a cooldown**: start a waiting period, in sessions, on the stock.
- **Pause new entries**: for a number of calendar days, buy nothing: no new positions and no adds to
  holdings. Exits still run.

Selling all is terminal: the Risk rules below it are skipped for that stock. After any other action,
they still run.

A stop is a raw price (the price as traded, before later adjustments), not an order at the broker. A
Risk rule compares the last close with it and sells. Under Trade at the open, that sale fills at the
next open, often below the stop. To rest a sell stop at the broker instead, attach one to the entry
order in [Execution](execution.md). A resting stop can sell during the day, so it reacts sooner, but
it also sells on a dip that recovers by the close. Neither kind protects you from a gap: if the
stock opens below the stop, you get the lower price.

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

**When protection starts.** The strategy trades at the open, so it buys at one session's open and
makes its next decision after that session's close. During that first session no stop exists,
however far the price falls. Only a stop attached to the entry order can sell then, and the worked
example attaches none.

The next decision both sets the first stop and checks it, although "Stopped out" is above "Initial
stop" in the table. When a rule changes the stop, the Risk rules that haven't matched yet in that
decision are read again, from the top, with the new stop and the same close. Take a stock bought at
$100 with a $5 stop distance that closes its first session at $94:

1. On the first reading there is no stop, so "Stopped out" doesn't match. "Initial stop" sets it at
   $95.
2. On the second reading the stop is known and $94 is below it, so "Stopped out" matches. The stock
   is sold at the next open, and the cooldown starts.

Read the first rule as a sentence: "When there is a stop and the last close is below it, sell
everything, and start a 10-session cooldown."

### One trade, from entry to exit

With $100,000 of equity, the strategy buys 200 shares at $100. The average true range is 2.5%, so
the stop distance is $5 and the planned loss is $1,000.

| Last close | Gain | Rule that acts | What happens |
|---|---|---|---|
| $102 | 0.4R | Initial stop | the stop is set at $95 |
| $111 | 2.2R | Breakeven at 2R | the stop moves up to $100 |
| $116 | 3.2R | Sell a third at 3R | 66 shares sell at the next open, $115 |
| $99 | | Stopped out | 134 shares sell at the next open, $98 |

The trade makes $722 before costs: 66 shares gain $15 each and 134 lose $2 each. The "breakeven"
stop sold for less than the entry price, because the sale waits for the next open.

### The same rules on a bad day

Now buy 200 shares of a $50 stock with a stop at $45, again planning to lose $1,000:

- It closes at $44.90 and opens the next day at $44.50. The loss is $1,100, close to the plan.
- It closes at $44 and opens the next day at $40. The loss is $2,000, twice the plan.

The stop did its job both times. It decides when you sell, not the price you get. Only a smaller
position limits what a gap can cost, and [Portfolio](portfolio.md) sets that.

### Worth copying

Two things in this ladder are worth copying:

- **Unknown is handled on purpose.** Before the first stop is set, the stop is unknown, and a test
  that reads it is neither true nor false. The first rule asks whether the stop is known before it
  compares, and the second sets a stop exactly when there is none.
- **Selling all is terminal.** When the first rule sells, the rules below are skipped for that
  stock, so the last rule doesn't sell it a second time.

## Choices that matter

- **How far away the stop is.** A tight stop sells on ordinary daily movement, so you take many
  small losses and miss some recoveries. A far stop gives the trade room, but each position must be
  smaller for the same planned loss, and you wait longer to learn that you were wrong.
- **Moving the stop to the entry price.** It makes it less likely that a gain turns into a full
  loss, but a gap below your entry price can still cost you money. The cost is being sold out by a
  normal dip before the trend goes on.
- **Selling part at a target.** It banks some of the gain and makes a losing trade less likely. The
  cost is a smaller position in the few trades that run furthest, which often make most of a trend
  strategy's profit.
- **A cooldown.** It keeps you from buying back a stock that has just stopped you out. The cost is
  missing a quick recovery.
- **Pausing after losses.** It stops you from refilling the account while your stocks are falling
  together. The cost is missing the start of a recovery.

## Mistakes that look like success

- **The stop rule never sells, and the result looks calm.** Without the "Initial stop" rule no
  stop is ever set, so "Stopped out" never matches. The strategy is still runnable. In a backtest,
  open a losing trade and check which rule sold it.
- **The stock is bought straight back.** Remove the cooldown check from the Portfolio rule, and the
  strategy can buy the same stock at the open after it was stopped out.
- **Selling winners early raises the win rate.** Compare the average win with the average loss too.
  Winning 7 trades in 10 loses money if each loss is three times each win.
- **"Down 8%" is read as "loses at most 8%".** A rule checked at the close acts only on what the
  close shows. A stock that falls 20% overnight loses 20%. If it was already down 7%, you are now
  down about 26%.

## What Execution receives

Execution receives the target for each stock after Risk's cuts and sales. Selling all of a stock
here overrides what Portfolio wanted. Execution then decides what kind of order carries it out.

See [Stop](../glossary.md#stop), [R (R-multiple)](../glossary.md#r),
[Cooldown](../glossary.md#cooldown), [Entry pause](../glossary.md#pause) and
[Unknown](../glossary.md#unknown) in the glossary.

Back to [Writing a strategy](README.md). Next: [Execution](execution.md).
