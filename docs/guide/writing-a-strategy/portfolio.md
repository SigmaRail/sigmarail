# Portfolio

The Portfolio step decides how much of each stock to hold. Its rules set a target for each stock,
and its allocation then fits those targets into the account.

## Portfolio rules

Portfolio rules have three actions:

- **Exit the position**: hold nothing. It is terminal.
- **Target a share count**: hold this many shares.
- **Target a weight**: hold this fraction of equity, such as 0.1 for 10%.

A stock no rule matches keeps what it has. Execution places an order only when a target differs
from what is held.

## The worked example

The worked example's rule "Size from account risk, unless cooling down" applies when there is no
open position, no order working and no cooldown running. It targets a share count sized so that a
stop placed `stop_atr` average true ranges below the close risks `risk_pct` of equity:

(account equity × `risk_pct`) ÷ (unadjusted close × 14-day average true range % × `stop_atr` ÷ 100)

With $100,000 of equity, `risk_pct` 0.01, a close of $50, an average true range of 3% and
`stop_atr` 2, the stop sits 6% below the close, $3 a share. Risking $1,000 at $3 a share is about
333 shares.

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

The limits only restrain new buying. Nothing sells a holding back down to a limit: a position that
grows past 25% stays as it is until a rule sells it.

See [Target](../glossary.md#target), [Allocation](../glossary.md#allocation),
[Position sizing](../glossary.md#position_sizing) and
[Percent or fraction](../glossary.md#percent_fraction) in the glossary.

Back to [Writing a strategy](README.md). Next: [Risk](risk.md).
