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

On **Strategies**, the quickest start is **Start from the worked example**. It buys stocks that
pass the trend template as they break out, sizes each position from the risk you allow on the
account, and protects it with a ladder of five risk rules. You can also start blank or open a
strategy you saved. A strategy can be backtested only once it is saved.
[Writing a strategy](writing-a-strategy/README.md) explains each step.

### 3. Backtest it

**Run backtest** replays the strategy over past trading days. Each day it makes one decision
using only the data available that day, and its orders fill against the stored daily prices,
less the costs you enter. A backtest shows what the rules would have done; it is a model of
trading, not a record of it.

**Runs** lists every backtest with its return, Sharpe ratio and worst drawdown. Open one to
read its results, or compare it with another run. [Backtests](backtests.md) covers
reading the results.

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
