# Writing a strategy

A strategy is a set of rules in five fixed steps. Every strategy has all five, and at each
decision they run in this order:

1. [Universe](universe.md): which stocks to consider.
2. [Alpha](alpha.md): which of them show your setup today.
3. [Portfolio](portfolio.md): how much of each to hold.
4. [Risk](risk.md): what to cut or protect.
5. [Execution](execution.md): how orders reach the market.

[Expressions](expressions.md) explains how a condition or a value is written. This page covers
what every step shares: starting a strategy, how rules work, Settings, and saving.

## Start a strategy

Open **Strategies**. Above the editor are three ways in:

- **New blank strategy** starts empty.
- **Start from the worked example** gives you an editable copy of the example strategy "Trend
  template breakout with a risk ladder". The pages in this section walk through it, step by
  step.
- **Strategy library** opens a strategy that already exists.

The editor has one tab per step (**Universe**, **Alpha**, **Portfolio**, **Risk** and
**Execution**), then **Settings**.

## Rules

Each step is a list of rules. A rule has a condition and one or more actions: when the condition
is true for a stock, the actions apply to that stock. Every rule has the same controls:

- **Priority**: rules run from the highest number down. Rules with the same priority run in the
  order they are written, which the up and down arrows change.
- **Once**: how often the rule may fire: every time it matches, or once per position, once per
  symbol or once per strategy.
- The pencil beside a condition or a value edits it in the [Expression editor](expressions.md).
- **+ add action…** adds another action to the rule, × removes an action, and **Delete** removes
  the rule.
- **+ Add rule**, at the end of the list, adds a rule.

Some actions are terminal: they end the step for that stock, so the rules below are skipped.
Giving an insight, exiting a position and selling all of it are terminal. Each step's page says
which of its actions are.

When no rule matches a stock, the step does nothing for it: Universe leaves it out, Alpha gives no
insight, and Portfolio and Risk change nothing. Execution is the exception, as its page explains.

See [Rule](../glossary.md#rule), [Priority](../glossary.md#priority),
[Once](../glossary.md#once), [Terminal action](../glossary.md#terminal) and
[When no rule matches](../glossary.md#no_match) in the glossary.

## Settings

- **Name**: what the strategy is called.
- **When it trades**: **Trade at the open** decides before the market opens, from the previous
  close, and its orders fill at the open. **Trade at the close** decides at the close and trades
  at that close. Under Trade at the open, **Minutes before the open** sets how early it decides;
  the worked example decides 30 minutes before the open. Backtests run either choice. Paper
  trading runs Trade at the open only, for now. The **Decision timeline** shows one decision
  session and the ways paper trading differs from a backtest.
- **Parameters**: named values your rules read, such as `max_names` = 6. A number may have a
  minimum and a maximum, which an optimization may try. A parameter is never unknown.
- **Definitions**: a named expression written once and reused by any rule. The worked example
  defines `stop_distance` as the average entry price × the 14-day average true range (as a
  percent) × `stop_atr` ÷ 100, and its Risk rules use it to place the first stop.

See [When it trades](../glossary.md#when_it_trades), [Parameter](../glossary.md#param) and
[Definition](../glossary.md#def) in the glossary.

## Save

Your edits are a draft until you **Save**, and the header says **Draft**. Save keeps the strategy
as a new version; Revert throws the draft away. **Run backtest** waits until the strategy is
saved and has no problems. Each run records the version it ran, so compare two versions over the
same period to see what an edit did.

See [Saving a strategy](../glossary.md#save_strategy) and [Revision](../glossary.md#revision)
in the glossary. Next: [Backtests](../backtests.md).
