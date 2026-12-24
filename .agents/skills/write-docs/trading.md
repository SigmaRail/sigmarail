# Trading content

What the writer must get right about investing and systematic trading. It is a checklist for thinking, not text to paste: anything about SigmaRail itself still has to be checked against the code.

## Rules for claims

- **Explain a mechanism; don't promise a result.** "Selling when the rating drops below 70 frees money for stronger stocks, and sometimes sells just before a recovery" is teaching. "This rule improves returns" is not.
- **Every choice has a cost.** If you can't name it, you don't understand the choice yet.
- **No advice.** Real tickers appear only in past examples, with dates. Never "you should buy", never a "best" setting. Say what kind of trader picks which, and why.
- **Practice is not proof.** Many rules of thumb (cut losses at 7–8%, buy within 5% of the breakout) are conventions. Say so.
- **A strategy style has weather.** Say in which market a method tends to work and in which it hurts: breakouts in choppy markets, momentum in sharp rebounds from a low, mean reversion in a crash.

## Arithmetic people get wrong

- **Size from risk.** Shares = money at risk ÷ (entry − stop). With $100,000 of equity and 1% at risk, entry $50 and stop $46: $1,000 ÷ $4 = 250 shares, a $12,500 position. Risk is 1% of equity; the position is 12.5%. Keep the two apart.
- **A tighter stop buys a bigger position** for the same risk, and so a bigger loss in a gap.
- **Expectancy, not win rate.** Winning 40% of trades with an average gain of 3R and an average loss of 1R makes 0.4 × 3 − 0.6 × 1 = 0.6R a trade. R is the amount risked at entry.
- **Losses are lopsided.** A 20% fall needs a 25% gain to recover; a 50% fall needs 100%.
- **Returns compound.** Yearly returns are not averaged to get growth.
- **Percent and percentage points** differ: from 10% to 12% is two points, or a 20% increase.
- **Growth from a loss has no meaning** as a percentage, and neither does a price-to-earnings ratio on negative earnings.

## Why a backtest flatters

Any page about results covers the ones that apply, and says which of them SigmaRail handles and which are left to the author. Check each in the code.

- **Look-ahead:** using a number before it was public. A quarter ends weeks before its filing. A closing price can't be known before the close.
- **Survivorship:** testing only companies that still exist.
- **Fills:** assuming the closing price that triggered the signal is also the price paid.
- **Costs and size:** spread, slippage, and a position that is large beside the stock's daily dollar volume.
- **Too many tries:** the best of fifty variations looks good by luck. What counts is the number tried, not the one kept.
- **One lucky stretch, or a few trades:** look at how much of the profit comes from the best five trades and the best year.
- **The wrong yardstick:** compare with a benchmark over the same dates, and look at the worst fall beside the return. A strategy half in cash is not beaten by the index in the same way as one fully invested.
- **Start date:** results from one start date are one sample.

## Ideas readers mix up

- **RS rating and RSI.** The first ranks a stock against other stocks; the second compares a stock with its own recent moves.
- **A signal, a target, an order and a fill.** Four events, often on two different days.
- **A condition for entering and one for leaving.** Not opposites: an entry at 80 and an exit at 70 leave a gap on purpose, so a stock near the line isn't bought and sold every week.
- **Leaving the universe and being sold.** Leaving the universe sells nothing by itself. A rule sells, or a stop resting at the broker, or a person choosing Stop and sell everything.
- **A stop and a stop order.** A strategy's stop may be a level its rules read; whether an order rests at the broker depends on the strategy.
- **Zero, unknown and not applicable.** An unknown debt figure is not a company with no debt.
- **Quarter, trailing twelve months and fiscal year.** Always say which.
- **Period end and filing date.** The first is what the figures describe, the second is when anyone could know them.
- **Raw, split-adjusted and total-return prices.** Raw is what traded that day; orders and stops use it. Split-adjusted restates for later splits only. Total-return also restates for dividends.
- **Buying order.** When more stocks qualify than the money allows, the order decides which are bought, so it is part of the strategy.

## Sources

The reader's own background is trend and momentum trading of US stocks: relative strength, moving averages, volatility-based stops, market regime. Use it as shared vocabulary, not as authority.

For an outside claim, prefer the original study or an exchange or regulator's page. Open it. Record what market and years it covers and whether later work disagreed. Don't quote more than a few words. Product and vendor names stay out of the repository.
