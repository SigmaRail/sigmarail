# Portfolio

The Portfolio step answers one question: how much of each stock should you hold? Its rules set a
target for each stock, and its allocation then fits those targets into the account. This step,
more than the choice of stocks, decides how much a bad day costs you.

## Portfolio rules

Portfolio rules have three actions:

- **Exit the position**: hold nothing.
- **Target a share count**: hold this many shares.
- **Target a weight**: hold this fraction of equity, such as 0.1 for 10%.

Every one of them is terminal: the first matching rule, by priority, decides the stock, and lower
rules are skipped. If that rule has two target actions, the first that gives a target is used. When a
value the size needs is unknown, the rule sets no target and the rules below it still run.

So put the exception above the general rule. Suppose one rule targets 5% of equity in any candidate,
and another targets 10% when its relative strength rating is 95 or more. With the 10% rule higher, a
stock rated 97 gets 10% and a stock rated 80 gets 5%. With the 5% rule higher, both get 5%, and the
10% rule never decides anything. An exit rule has the same problem: below a target rule that matches
the holding, it never sells.

A stock no rule matches keeps what it has. Execution places an order only when a target differs
from what is held.

A strategy begun from a screen already has one exit rule and a candidate order.
[Start from a screen](README.md#start-from-a-screen) says what they do and what to check.

## A weight or a share count

- **A weight** makes every position the same number of dollars. It is easy to read and keeps the
  account evenly spread. The cost is uneven risk: 10% in a stock that moves 5% a day can lose far
  more than 10% in one that moves 1%.
- **A share count sized from risk** gives every position about the same *planned* loss at its stop.
  The actual loss depends on the price you get, and a gap can make it much larger. The cost is uneven
  dollars: a quiet stock gets a large position. It also depends on the stop: if no rule sells at the
  stop, the size means nothing.

## The worked example

The worked example's rule "Size from account risk, unless cooling down" applies when there is no
open position, no order working and no cooldown running. It targets a share count sized so that a
stop placed `stop_atr` average true ranges below the close risks `risk_pct` of equity:

(account equity × `risk_pct`) ÷ (raw close × 14-day average true range % × `stop_atr` ÷ 100)

The raw close is the price as it traded that day, before any later adjustment for splits or
dividends. Take $100,000 of equity, `risk_pct` 0.01, a close of $50 and an average true range of 5%:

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
adds new candidates in order while the limits allow. Every field in this table is required; there
are no defaults.

| Field | What it sets | Worked example |
|---|---|---|
| **Candidate order** | which new candidates go first | relative strength rating, highest first, then ticker |
| **Most positions** | how many stocks may be held; a new one past it is skipped, and an add takes no slot | `max_names` (6) |
| **Largest position** | the largest weight one stock may reach by buying | 0.25, 25% of equity |
| **Most invested** | the most of equity that may be invested | 1, 100% |
| **Cash kept back** | equity left uninvested | 0 |
| **When buys don't fit** | **Skip** the first buy that doesn't fit and every one after it, or **Scale down** the new buys to fit | Scale down |

Three of these change the risk you thought you had chosen:

- **Largest position** cuts a quiet stock, and a stock with a tight stop. At $50 with an average
  true range of 1%, the sizing rule asks for 1,000 shares, half the account. The limit cuts it to
  500 shares, 25%, so the planned loss is $500, not $1,000. A tighter stop reaches the limit sooner:
  with an average true range of 3%, a `stop_atr` of 2 asks for 333 shares, which fits, but a
  `stop_atr` of 1 asks for 666, which is cut to 500. This is the limit that bounds a gap: a 25%
  position that opens 40% lower costs 10% of the account, whatever its stop. The example's 25% shows
  how the field works; it isn't a recommendation.
- **When buys don't fit** chooses between fewer positions and smaller ones. Suppose eight
  candidates at $50 each ask for 500 shares, 25% of equity. **Skip** buys the first four in full.
  **Scale down** buys six, the most allowed, at 333 shares each.
  - Skip keeps each position's planned risk but leans on your candidate order. After the first buy
    that doesn't fit, it buys nothing more, even a smaller buy that would have fit.
  - Scale down cuts every new buy by the same percentage, large or small. With room for 30% of equity,
    buys of 20%, 15% and 5% become 15%, 11.25% and 3.75%. Each position then risks less than the 1%
    you wrote.
- **Most positions** also sets how much you can lose together. Six positions that each risk 1% can
  lose about 6% in one bad session, and more if they open below their stops. Stocks picked by the
  same rule often fall on the same day.

The limits only restrain new buying. Nothing sells a holding back down to a limit: a position that
grows past 25% stays as it is until a rule sells it.

## Group limits

Group limits are optional. They cap how much you hold in one sector, industry or other text field
the screen returns. Each has three settings: the most positions in a group, the largest weight a
group may reach, and whether a candidate that takes the group past that weight is skipped or clipped
to the room left. Studio's Allocation panel has no control for them; an agent can set them through
SigmaRail MCP.

Suppose the limits are 2 positions and 30% of equity in each sector, and you hold one technology
stock at 18%. Two technology candidates follow, one asking for 15%, then one asking for 10%. The
sector has 12% left:

- **Skip** leaves out the first, which needs more than 12%, and buys the second at 10%.
- **Clip** buys the first at 12%. The sector then holds two positions, so the second is skipped.

A full group doesn't hold up candidates from other groups. A stock whose group is unknown belongs to
none, so the limit doesn't apply to it. And like the other limits, these only restrain buying: a
sector that grows to 35% stays there until a rule sells.

## Mistakes that look like success

- **The win rate is high, so the size goes up.** Win rate says nothing about the size of the
  losses. Winning $100 seven times and losing $300 three times is a 70% win rate and a loss of
  $200.
- **Raising `risk_pct` improves the return.** It raises the planned loss on each trade in the same
  proportion, until a limit cuts the position. Compare the maximum drawdown of the two runs, not only
  the return.
- **The strategy never reaches its most positions.** Another limit may stop it first. Suppose a
  strategy allows 8 stocks and invests up to 90% of equity. When each position is 12%, seven fit and
  the eighth doesn't.

## What Risk receives

Risk receives the final targets, after the limits. It can cut or sell a position, but it can't add
to one.

See [Target](../glossary.md#target), [Allocation](../glossary.md#allocation),
[Position sizing](../glossary.md#position_sizing) and
[Percent or fraction](../glossary.md#percent_fraction) in the glossary.

Back to [Writing a strategy](README.md). Next: [Risk](risk.md).
