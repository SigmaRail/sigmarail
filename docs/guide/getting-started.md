# Getting started

SigmaRail is for researching U.S. stocks and trading them by rules you write. You find stocks
with a screen, turn an idea into a strategy and test it on past data. The step after that, running
it on paper with pretend money, isn't available yet.

This page walks that path once and names the Studio page for each step. Installing SigmaRail
and loading its data are covered in the [README](../../README.md#get-started).

## Find your way around Studio

Studio's menu runs down the left side, grouped by what you are doing:

- **Research:** Screener, Charts, Watchlists and Market.
- **Backtests:** Strategies, Runs and Optimize, which backtests one strategy with many parameter
  values and compares the results.
- **Paper Trading:** Deploy and Monitor.

**Learn**, at the top right of every page, explains what each part of the page you are on
means. Open it whenever a number or a word is unfamiliar; the [glossary](glossary.md) has the
same definitions.

## From an idea to paper trading

### 1. Screen for stocks

The **Screener** lists the stocks that pass your filters on one trading day, ranked by a field
you choose, keeping the top number you set. It opens on the latest day that has data loaded
and tells you when a later day has none yet. To see one working, pick an example screen; to
build your own, add a filter, pick how to rank, and choose how many to keep.

When the list looks right, **Use in strategy** takes it into a strategy's Universe step. A new
strategy begun this way also gets a first rule that sells, and leaves the buying to you:
[Start from a screen](writing-a-strategy/README.md#start-from-a-screen) says what is left to write.
For your first strategy, start from an example instead, as the next section does.
[Screening stocks](screening.md) covers the Screener, Charts, Watchlists and Market.

### 2. Write a strategy

A strategy is a set of rules in five steps, always in this order: **Universe** (which stocks
to consider), **Alpha** (which of them show your setup today), **Portfolio** (how much of each
to hold), **Risk** (what to cut or protect) and **Execution** (how orders reach the market).
Each trading day, every step reads what the one before it handed on.

The surest way to learn the steps is to start from an example whose steps are all filled in,
change one thing, and predict what the change does:

1. Open **Strategies**. If it opens a strategy, press **New strategy**. The page asks "How do you
   want to begin?"
2. Under **Start from a working example**, find **Trend template breakout with a risk ladder** and
   press **Copy and edit**. Name the copy something you will recognize in a list of runs, and press
   **Create copy**. The copy opens, not yet saved. The example itself never changes.
3. Open the **Risk** tab and read one rule as a sentence: "When the last close is below the stop,
   sell all of the position and start a 10-session cooldown." If you can say each rule this way,
   you understand the strategy. If you can't, press **Learn**.
4. Open the **Settings** tab and, under **Parameters**, change `stop_atr` from 2 to 3. This puts
   the first stop three average true ranges below the entry instead of two. A stock's average true
   range is how far it typically moves in a day, overnight gaps included. Before you go on, decide
   what the change does to the number of shares bought.
5. Read the status line under the name. **Runnable once saved** means that nothing is left to fix.
   **Not runnable** gives the number of things to do, and each tab shows how many are on it.
6. Press **Save**, at the top right of the editor. The status line now reads **Saved · runnable**.

The answer to step 4: it buys fewer shares. The example risks 1% of the account between the entry
and the stop, so a stop further away means a smaller position. For a $50 stock with an average true
range of 5%, $100,000 of equity buys 133 shares instead of 200.
[Portfolio](writing-a-strategy/portfolio.md) shows the arithmetic, and
[Risk](writing-a-strategy/risk.md) shows what the stop does afterwards.

**Runnable** means that Check found no problem in the rules. Check is the test Studio runs as you
edit. A run can still stop part-way, and runnable doesn't mean that the rules say what you meant, or
that they are any good. [Writing a strategy](writing-a-strategy/README.md) covers the editor, the
other example strategies, and each step.

### 3. Backtest it

A backtest replays the strategy over past trading days. Each day it makes one decision using only
the data available that day, and its orders fill against the stored daily prices, less the costs
you enter. It is a model of trading, not a record of it.

1. Press **Run backtest**, beside **Save**. The **New backtest** form opens.
2. For a first run, keep the dates, cash and benchmark it opens with: the latest 252 trading days
   that have data (about a year), $100,000, and the SPY fund to compare with.
3. Enter the three trading costs, which start empty. Each box shows an example in grey: $0.005 a
   share, at least $1 an order, and slippage of 5 basis points (0.05%), which is how much worse than
   the market price each order fills. Use those, or your own broker's. A 0 makes that cost free.
4. Press **Queue backtest**. The run waits its turn, then appears in **Runs**.

**Runs** lists every backtest with its return, its worst drawdown (the largest fall from a previous
high) and its Sharpe ratio (the return compared with how much it swings from day to day). Open one
to read its results. [Backtests](backtests.md) covers reading them and comparing runs.

The example shows how a strategy is written. It isn't evidence that the strategy makes money, and
neither is one good backtest. Start with one doubt: open **Trades** and see whether two or three
trades made most of the profit. If they did, you have learned about those trades, not about the
rules. [Before you believe a good result](backtests.md#before-you-believe-a-good-result) has the
other questions to ask.

### 4. Run it on paper

Paper trading runs a strategy day by day in a simulated account, with pretend cash and no broker. **It
isn't available yet.** A finished backtest can already be approved for it, and **Deploy** shows what
each run still needs, but a start you ask for there only waits. Approval needs two things:

- **A [Validator review](glossary.md#validator_review) accepted this version.** Someone examined runs
  of this version, tried to prove the result wrong, and recorded an accept. If anyone rejected the
  version, the workspace's owner must have overridden each rejection instead.
- **The run states its trading costs.** Every run you make from the form does.

SigmaRail stores the review; it doesn't do it. If you work alone, you do the review yourself, and
SigmaRail doesn't check that someone else recorded it. It still helps if you do it honestly: try to
prove the result wrong before you accept it. It is easier to be honest if you decide, before you see
a result, what would make you reject it, such as the largest drawdown you accept. SigmaRail doesn't
ask for that before paper trading. Studio shows the review but has no button that records one. For
now it is recorded through an AI assistant connected to SigmaRail MCP.

If a Validator review rejects a version, a later accept doesn't clear the rejection. Change the
strategy, run a new backtest and have the new version reviewed. Or, while the rejected version is
still the strategy's saved version, the workspace's owner can override the rejection: open the
strategy in the editor and, under **Sign-offs and decisions**, press **Override this rejection**,
give a reason and confirm. That part of the page also shows a Risk review, which may say "None
recorded." Paper trading doesn't need one.

So your first backtest is approved once a Validator review accepts its version, if the strategy
trades at the open, as this example does. You don't need to run it again. Any edit you save makes a
new version, which needs its own finished backtest and its own Validator review. Choose a run on
**Deploy** to see what it still needs.

[Paper trading](paper-trading.md) says what happens today if you ask for a start, and how to withdraw
it.

## Working with an AI assistant

An AI assistant connected to SigmaRail MCP can do much of this alongside you: look up stocks,
preview screens, draft and check strategies, and run backtests for you to review.
[Working with an AI agent](agents-and-mcp.md) covers connecting one.
