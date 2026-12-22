# Getting started

SigmaRail is for researching U.S. stocks and trading them by rules you write. You find stocks
with a screen, turn an idea into a strategy, test it on past data, and then run it on a paper
account, where the money is pretend and the market prices are real.

This page walks that path once and names the Studio page for each step. Installing SigmaRail
and loading its data are covered in the [README](../../README.md#get-started).

## Find your way around Studio

Studio's menu runs down the left side, grouped by what you are doing:

- **Research:** Screener, Charts, Watchlists and Market.
- **Build and test:** Strategies, Runs and Optimize.
- **Trade on paper:** Deploy and Monitor.

**Learn**, at the top right of every page, explains what each part of the page you are on
means. Open it whenever a number or a word is unfamiliar; the [glossary](glossary.md) has the
same definitions.

## From an idea to paper trading

### 1. Screen for stocks

The **Screener** lists the stocks that pass your filters on one trading day, ranked by a field
you choose, keeping the top number you set. It opens on the latest day that has data loaded
and tells you when a later day has none yet. To see one working, pick an example screen; to
build your own, add a filter, pick how to rank, and choose how many to keep.

When the list looks right, **Use in strategy** takes it into a strategy's Universe step.
[Screening stocks](screening.md) covers the Screener, Charts, Watchlists and Market.

### 2. Write a strategy

A strategy is a set of rules in five steps, always in this order: **Universe** (which stocks
to consider), **Alpha** (which of them show your setup today), **Portfolio** (how much of each
to hold), **Risk** (what to cut or protect) and **Execution** (how orders reach the market).
Each trading day, every step reads what the one before it handed on.

The surest way to learn the steps is to start from a strategy that already works as a document,
change one thing, and predict what the change does:

1. Open **Strategies** and press **Start from the worked example**. An unsaved copy opens, named
   "Copy of Trend template breakout with a risk ladder". The example itself never changes.
2. Open the **Risk** tab and read one rule as a sentence: "When the last close is below the stop,
   sell all of the position and start a 10-session cooldown." If you can say each rule this way,
   you understand the strategy. If you can't, press **Learn**.
3. Open **Settings** and change the name to one you will recognize in a list of runs.
4. Under **Parameters**, change `stop_atr` from 2 to 3. This puts the first stop three average
   daily ranges below the entry instead of two. Before you go on, decide what that does to the
   number of shares bought.
5. Read the line beside the name. **Runnable once saved** means that nothing is left to fix.
   **Not runnable** gives the number of things to do, and each tab shows how many are on it.
6. Press **Save**. The line now reads **Saved · runnable**.

The answer to step 4: it buys fewer shares. The example risks 1% of the account between the entry
and the stop, so a stop further away means a smaller position. For a $50 stock that moves 5% a
day, $100,000 of equity buys 133 shares instead of 200. [Portfolio](writing-a-strategy/portfolio.md)
shows the arithmetic, and [Risk](writing-a-strategy/risk.md) shows what the stop does afterwards.

**Runnable** means that SigmaRail can carry out the rules. It doesn't mean that the rules say what
you meant, or that they are any good. [Writing a strategy](writing-a-strategy/README.md) covers
the editor, the other example strategies, and each step.

### 3. Backtest it

**Run backtest** replays the strategy over past trading days. Each day it makes one decision
using only the data available that day, and its orders fill against the stored daily prices,
less the costs you enter. A backtest shows what the rules would have done; it is a model of
trading, not a record of it.

**Runs** lists every backtest with its return, Sharpe ratio and worst drawdown. Open one to
read its results, or compare it with another run. [Backtests](backtests.md) covers
reading the results.

The example shows how a strategy is written. It isn't evidence that the strategy makes money, and
neither is one good backtest. Before you believe a result, ask:

- **How many trades made it?** Open **Trades**. If two or three trades made most of the profit,
  you have learned about those trades, not about the rules.
- **How many versions did you try?** Try 20 versions and the best will look good partly by luck.
  Keep count, and set aside a period you don't look at until you have finished choosing.
- **What did the benchmark do?** A gain of 12% in a year when the benchmark gained 20% is a poor
  result with more work.
- **Would another start date change the answer?** Run the same version over a period with a bad
  market in it.
- **Did you enter real costs?** Commission and slippage are the numbers you typed. At 0, every
  trade is free, which flatters a strategy that trades often.
- **Does a rule read a stock's sector, industry, exchange or type?** SigmaRail lets a rule read
  only what was known by that day's close, with this exception: those labels were recorded daily
  only from December 2026. Before that, a backtest may use a label the stock didn't have yet.

[What a backtest can and can't tell you](backtests.md#what-a-backtest-can-and-cant-tell-you)
covers how the fills are modelled.

### 4. Run it on paper

**Deploy** starts a strategy on a paper account from a finished backtest. A run can be deployed
only once it is approved for paper: Risk has signed off the limits of that exact strategy
version before the run was made, the Validator has accepted the version, and the run's trading
costs are stated. Choose a run on Deploy to see what it still needs. Any edit makes a new
version, which needs its own approval.

Once a deployment is running, **Monitor** shows what the paper runner last reported for each
one; its alerts and the button that stops it are on Deploy. [Paper trading](paper-trading.md)
covers deploying and stopping.

## Working with an AI assistant

An AI assistant connected to SigmaRail MCP can do much of this alongside you: look up stocks,
preview screens, draft and check strategies, and run backtests for you to review.
[Working with an AI agent](agents-and-mcp.md) covers connecting one.
