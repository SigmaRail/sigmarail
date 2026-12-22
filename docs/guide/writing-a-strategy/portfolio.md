# Portfolio

The Portfolio step answers one question: how much of each stock should you hold? Its rules set a
target for each stock, and its allocation then fits those targets into the account. This step,
more than the choice of stocks, decides how much a bad day costs you.

## Portfolio rules

Portfolio rules have three actions:

- **Exit the position**: hold nothing. It is terminal.
- **Target a share count**: hold this many shares.
- **Target a weight**: hold this fraction of equity, such as 0.1 for 10%.

A stock no rule matches keeps what it has. Execution places an order only when a target differs
from what is held.

## A weight or a share count

- **A weight** makes every position the same number of dollars. It is easy to read and keeps the
  account evenly spread. The cost is uneven risk: 10% in a stock that moves 5% a day can lose far
  more than 10% in one that moves 1%.
- **A share count sized from risk** makes every position lose about the same if it is stopped out.
  The cost is uneven dollars: a quiet stock gets a large position. It also depends on the stop: if
  no rule sells at the stop, the size means nothing.

## The worked example

The worked example's rule "Size from account risk, unless cooling down" applies when there is no
open position, no order working and no cooldown running. It targets a share count sized so that a
stop placed `stop_atr` average true ranges below the close risks `risk_pct` of equity:

(account equity × `risk_pct`) ÷ (unadjusted close × 14-day average true range % × `stop_atr` ÷ 100)

Take $100,000 of equity, `risk_pct` 0.01, a close of $50 and an average true range of 5%:

| `stop_atr` | Stop | Risk per share | Shares | Position | Planned loss at the stop |
|---|---|---|---|---|---|
| 1 | $47.50 | $2.50 | 400 | $20,000, 20% of equity | $1,000 |
| 2, the example's | $45.00 | $5.00 | 200 | $10,000, 10% of equity | $1,000 |
| 3 | $42.50 | $7.50 | 133 | $6,650, 6.7% of equity | $998 |

Keep the two percentages apart: 1% is what you plan to lose, and 10% is what you hold. **A tighter
stop doesn't lower the planned loss. It buys more shares.** If the stock then opens at $40, below
every one of these stops, 200 shares lose $2,000 and 400 shares lose $4,000. The tighter stop lost
twice as much.

The rule only sizes new positions, so it never adds to or trims a holding. Selling is left to the
Risk rules. The cooldown it reads is started by those Risk rules after a sale.

## Allocation

The allocation turns the targets the rules want into final targets. It keeps holdings first, then
adds new candidates in order while the limits allow. Every field is required; there are no
defaults.

| Field | What it sets | Worked example |
|---|---|---|
| **Candidate order** | which new candidates go first | relative strength rating, highest first, then ticker |
| **Most positions** | how many stocks may be held; a new one past it is skipped, and an add takes no slot | `max_names` (6) |
| **Largest position** | the largest weight one stock may reach by buying | 0.25, 25% of equity |
| **Most invested** | the most of equity that may be invested | 1, 100% |
| **Cash kept back** | equity left uninvested | 0 |
| **When buys don't fit** | **Skip** a buy that doesn't fit, or **Scale down** the buys to fit | Scale down |

Three of these change the risk you thought you had chosen:

- **Largest position** cuts a quiet stock. At $50 with an average true range of 1%, the sizing
  rule asks for 1,000 shares, half the account. The limit cuts it to 500 shares, 25%, so the
  planned loss is $500, not $1,000.
- **When buys don't fit** chooses between fewer positions and smaller ones. Suppose eight
  candidates at $50 each ask for 500 shares, 25% of equity. **Skip** buys the first four in full.
  **Scale down** buys six, the most allowed, at 333 shares each. Skip keeps each position's
  planned risk but leans on your candidate order. Scale down spreads the money, but each position
  risks less than the 1% you wrote.
- **Most positions** also sets how much you can lose together. Six positions that each risk 1% can
  lose about 6% in one bad session, and more if they open below their stops. Stocks picked by the
  same rule often fall on the same day.

The limits only restrain new buying. Nothing sells a holding back down to a limit: a position that
grows past 25% stays as it is until a rule sells it.

## Mistakes that look like success

- **The win rate is high, so the size goes up.** Win rate says nothing about the size of the
  losses. Winning $100 seven times and losing $300 three times is a 70% win rate and a loss of
  $200.
- **Raising `risk_pct` improves the return.** It raises the losses in the same proportion. Compare
  the maximum drawdown of the two runs, not only the return.
- **The strategy never reaches its most positions.** Another limit may stop it first. The example
  "Pullback in an uptrend" allows 8 stocks and invests up to 90% of equity. When each position is
  12%, seven fit and the eighth doesn't.

## What Risk receives

Risk receives the final targets, after the limits. It can cut or sell a position, but it can't add
to one.

See [Target](../glossary.md#target), [Allocation](../glossary.md#allocation),
[Position sizing](../glossary.md#position_sizing) and
[Percent or fraction](../glossary.md#percent_fraction) in the glossary.

Back to [Writing a strategy](README.md). Next: [Risk](risk.md).
