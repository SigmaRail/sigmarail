# Backtests

A [backtest](glossary.md#backtest) replays the past one trading day at a time and shows what your
strategy's rules would have done. Each day the strategy makes one decision, using only the data it
would have had at that moment. Its orders fill against stored daily prices by fixed rules, and the
costs you enter are taken from every fill your rules cause (a stock that stops trading is sold for
you, free of costs). It's a model of trading, not a record of it.

Backtests live under **Backtests** in Studio's left menu: **Strategies** holds what you've written,
and **Runs** holds every backtest of it.

## Run a backtest

A backtest always runs a saved version of a strategy. In the strategy editor, save your edits,
then press **Run backtest**. You can also press **New backtest** on the **Runs** page and choose
a saved strategy there.

The **New backtest** form asks for:

- **Start date** and **End date**: the period to replay.
- **Initial capital**: the cash the account starts with.
- **Benchmark**: the fund the results are compared with, such as SPY for the S&P 500. The
  benchmark never trades; it is only a yardstick.
- **Trading costs**: a commission per share, a minimum commission per order, and slippage in
  basis points (5 bps is 0.05%). Every cost is required: enter 0 to leave one out.

The form opens with the latest 252 trading days that have data (about a year), $100,000 and SPY. The
costs start empty; the grey numbers in their boxes are examples, not defaults. If the strategy has
been run before, the form fills in that run's settings instead, and says so. Change what you need,
then press **Queue backtest**. The run waits its turn, then runs. **Explain this form** opens the
Learn panel on the form.

The [glossary](glossary.md#run_backtest) has the same steps in short form.

## Find a run

The **Runs** page lists every backtest, newest first. Each card shows the strategy's name, the
period, whether it traded at the open or the close, and its total return, Sharpe ratio (the return
compared with how much it swings from day to day) and maximum drawdown. **⚠ older version** on a
card means the strategy has been saved again since that run, so the run doesn't show what the
strategy does now.

To narrow the list, search by strategy name or run ID, pick one strategy, or show only runs that
are done, still running or failed. **More filters** narrows it by Sharpe ratio, total return or
worst drawdown, or to runs that placed orders.

**Run details** shows the list beside the open run; **Table** shows every run as one wide table.

A run that didn't finish says why on its card, with a link to its log. For example, the backtest
ran out of memory, the strategy stopped with an error, or the run was cancelled.

## Read the results

Open a run to see its results. Across the top are its total return, Sharpe ratio and maximum
drawdown, with **Open in the editor** to go back to the version it ran.

A bar shows where this strategy version stands on the way to live trading: written, backtested,
approved for paper, and live. Beside it, Studio says what the next step is.

### Overview

The overview starts with how the run did against its benchmark over the same sessions, for
example "Returned −2.8% against −3.5% for SPY over the same sessions (+0.8 points)." Below it:

- [Max drawdown](glossary.md#max_drawdown): the largest fall of the account from a previous high,
  measured on each day's ending equity.
- **Trades**: how many [trades](glossary.md#trade) closed. A trade is one buy and the sale that
  closes it.
- [Win rate](glossary.md#win_rate): the share of closing sales that made money after fees.
- **Trading costs**: the fees and slippage the run paid. Slippage is already in the returns: buys
  filled a little higher and sells a little lower than the price before costs.

A line under the tiles repeats the run's settings: period, starting equity, costs and benchmark.

Further down, **Benchmark comparison & active risk** charts the growth of $100 in the strategy and
the benchmark. You can add other benchmarks to the chart. Beside correlation and up- and down-market
capture, it shows three measures worked out from daily returns:

- **Beta**: how much the strategy tended to move when the benchmark moved 1%. A beta of 0.5 means
  about half as much.
- **Return above SPY (annualised)**, with your benchmark's name in place of SPY: the average daily
  return above the benchmark's, multiplied by 252 sessions, about a year of trading. On a run of
  fewer than 252 sessions the label says how many it was scaled up from, such as "annualised from 67
  sessions", and the figure can be large and unstable. It isn't alpha. Alpha also takes out the part
  of the return that came from moving with the benchmark (beta), and the risk-free rate, which is
  what cash earns without risk. SigmaRail holds no risk-free rate, so the panel shows no alpha. That
  alpha has nothing to do with the Alpha step, which picks stocks.
- **Information ratio**: the return above the benchmark divided by how far the strategy's daily
  returns typically differ from the benchmark's, scaled to a year. Higher means the lead over the
  benchmark was steadier.

A measure that can't be calculated shows a dash, and a line under the figures says why.

**Drawdowns and recoveries** lists the worst falls, when each started, bottomed and recovered, and
whether it is still going. **Where the result comes from** shows, per session on average, how many
stocks each step of the strategy passed along: rows the Universe read, its members, the Alpha picks,
the targets and the positions held.

### Trades

The **Trades** tab measures the closed trades: expectancy, average win and loss, largest win and
loss, average time held, the longest winning and losing streaks, and how far trades went against you
and for you while they were open. Expectancy is what each closing sale earned on average, after
fees, as a multiple of the average losing sale: +0.20 means a fifth of an average loss gained per
sale, and below zero means the sales lost money on average. A chart plots each trade's worst point
against its best.

The trades table lists each closed trade with its entry and exit, profit or loss, return, worst
and best while open, and days held. Filter it to wins or losses, or switch to the lots still open
at the end. Profit on a trade is before commission; slippage is already in its prices.

Click a trade to open it: its price chart with the buys and sells marked, every fill, and what the
whole position in that stock made. Under **Why this trade**, the window explains the trade from what
the run recorded, one step at a time:

- **Why it was picked**: whether the stock was in the Universe, and the Alpha rule that matched, with
  the values it read.
- **How much to buy**: the size the rule asked for, the target it was given, and any limit that cut
  it.
- **Orders and fills**: each order, the rule behind it, and its fills, with fees and slippage.
- **Stops**: each change to the stop in force, and the rule that made it.
- **What closed the trade**: the stop or the rule that sold it, or that the trade is still open.

**Not recorded** means the run didn't save that value. It doesn't mean the value was zero, or that
nothing happened. When more than one rule could have closed the trade, the window says so and doesn't
pick one. When it can't explain the trade at all, it gives the reason instead of the steps.

If you added to the position later, each purchase has its own row in the table. Opening any of them
explains the whole trade, from its first buy.

Below the steps is a list headed with the ticker, such as **NVDA, session by session**. Click the
heading to open it. It shows what each part of the strategy decided about that stock, and can include
other trades in the same stock. Sessions where nothing changed are left out.

The **Orders** table under the trades lists every order the run placed, its fill price and how it
ended.

### Attribution

The **Attribution** tab groups closed trades two ways. **Results by market regime** splits them by
how broad the market was in the week each was bought: the share of S&P 500 stocks above their
40-week average. **Results by sector** shows the net profit and the share of winning trades in
each sector, with the tickers that made it.

## Why a trade happened

Under **Strategy slots**, a tab for each of the five steps shows what that step decided on each
session of the run. Pick a session to see it stock by stock.

- **Universe**: the members each session, and which entered and left.
- **Alpha**: for each stock, which rule gave a signal, or "No rule matched".
- **Portfolio**: the candidates, what each was given, and the account after the session closed.
- **Risk**: what each Risk rule did over the run, and for each position: its stop in force, and
  any exit or stop a rule set.
- **Execution**: each order, what it was for (open, add, trim or close), its type, how it filled,
  its fees and slippage, and the rule that placed it.

To trace one trade, open it from the [Trades](#trades) tab and read **Why this trade**. To see what
else the strategy weighed that day, take the session it was bought in and read across the tabs here:
the Alpha rule that picked the stock, the size Portfolio gave it, and the Execution order that bought
it. This is [why a trade happened](glossary.md#why).

When a rule stops the others for a stock, the trace names the rule it was [stopped
by](glossary.md#stopped_by), and the later rules that were [also true](glossary.md#also_true).

## Compare runs

On the **Runs** page, tick **Select for comparison** on two or more runs, then press **Compare**.
The comparison charts each run's equity from the same start and lists their results side by side:
total and annual return, Sharpe and Sortino ratios, maximum drawdown, win rate, expectancy,
profit factor, trades, fees and streaks. Two of these are new here:

- **Sortino ratio**: like the Sharpe ratio, but it compares the return only with the swings on
  losing days, so large gains don't count against it.
- **Profit factor**: the total made on winning trades divided by the total lost on losing ones,
  before commission. Above 1, the winners made more than the losers lost.

**What differs** lists every setting that isn't the same across the runs. When the runs cover
different periods, start with different capital or have different costs, Studio says they can't
be ranked against each other and marks no result best. To see what an
edit to the strategy did, compare two [revisions](glossary.md#revision) over the same period,
costs and starting capital.

## What a backtest can and can't tell you

A backtest shows what your rules would have done on history, under the fills and costs you set.
It can't show what the market will do next, and its fills are a model:

- Orders fill against each session's open, high, low and close by [fixed
  rules](glossary.md#daily_bar_fill). Under Trade at the open, a market order fills at
  that session's open. Under Trade at the close, it fills at the close the strategy decides on or at
  the next session's open, whichever its rule asks for. Your orders never move the price.
- Under Trade at the close, a backtest decides on the session's official close, and a market
  order at the close fills at that same close. Live trading can't see that close in time; [the 15:45
  stand-in](glossary.md#close_stand_in) explains the difference.
- Slippage is the fixed amount you entered, on every fill your rules cause.
- **A stock that stops trading is sold for you.** When a stock you hold is delisted, the backtest
  sells the whole position after the stock's last session, at the last price it had for that stock.
  None of your rules places this sale. It pays no commission, fee or slippage, so **Trading costs**
  count it as $0.00. That price can flatter the run. After a bankruptcy, the last price is usually a
  few cents to a few dimes, because most of the fall has already happened by then.

### Before you believe a good result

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
- **Does a rule read a stock's sector, industry, exchange or type, or its industry's rank?** Those
  labels were recorded daily only from December 2026. Before that, a backtest may use a label the
  stock didn't have yet. Today's ticker list also decides which stocks a past day includes, which
  rarely matters.

### From a good result to paper

A good backtest is not enough to trade a strategy on paper. [Promotion to
paper](glossary.md#promotion) also needs a [Validator review](glossary.md#validator_review) that
accepted that exact version or, if anyone rejected it, the workspace's owner's override of each
rejection. [Getting
started](getting-started.md#4-run-it-on-paper) explains the review, and what it means when you work
alone.

Next: [Paper trading](paper-trading.md).
