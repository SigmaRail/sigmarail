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

Open **Strategies**. It reopens the last strategy you had open in this browser. Above the editor
are three ways to begin:

- **New blank strategy** starts empty.
- **Start from the worked example** opens an unsaved copy of the example strategy "Trend template
  breakout with a risk ladder". The pages in this section walk through it, step by step.
- **Strategy library** opens a strategy that already exists.

Start from the example if this is your first strategy: every step is filled in, so you can change
one thing and see what it does. The cost is that you inherit choices you didn't make. Read each
rule, and delete what you can't explain. A blank strategy has only your own choices in it, but it
can't run until you have made them all.

The editor has one tab per step (**Universe**, **Alpha**, **Portfolio**, **Risk** and
**Execution**), then **Settings**.

### More examples, through an assistant

SigmaRail has five example strategies. Studio opens only the worked example. An [AI assistant
connected to SigmaRail](../agents-and-mcp.md) can list all five, copy one, make the change you
describe, check it, and save it as a new strategy with a name you choose. Three of them
show the most when read side by side:

| Example | What it does | Read it to learn |
|---|---|---|
| SPY buy and hold | Buys the SPY ETF with 95% of equity and has no rule that sells it. | the least a complete strategy needs |
| Pullback in an uptrend | Buys stocks above their 200-day average that have fallen 5% or more in 5 sessions. Sells after 5 sessions, on a rebound to the 20-day average, or when down 8%. | buying weakness, with positions sized as a weight: 12% of equity, or 6% for a volatile stock |
| Trend template breakout with a risk ladder | Buys stocks in a strong uptrend after a 90-day high, and sizes each from the risk to its stop. | buying strength, with positions sized from risk |

The other two are Liquid relative-strength leaders and ETF momentum rotation. No example can be
edited or overwritten, and none is evidence that its rules make money.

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

To check that you understand a rule, read it as one sentence. The worked example's "Breakeven at
2R" reads: "Once per position, when the gain reaches twice the first risk, move the stop to the
average entry price." Then ask what happens the day after, and when the opposite is true. If the
sentence is hard to say, split the rule in two.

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

Nothing you change affects the saved strategy until you press **Save**. The badge beside the name
says where you are:

- **Draft**: a new strategy that has never been saved.
- **Unsaved changes**: a saved strategy with edits you haven't saved. **Revert** discards them
  all, and **Undo revert** brings them back until your next edit or save.
- **Saved**: what you see is what a backtest will run.

Studio checks the strategy as you edit, so there is no button to press. The line beside the badge
gives the result: **Runnable once saved**, **Saved · runnable**, or the number of things to do.
You can save a strategy that still has things to do, but **Run backtest** waits until there are
none. A runnable strategy is one SigmaRail can carry out, with only orders it can place.

The check can't tell what you meant. In the worked example, change "below" to "above" in the
rule that sells a stopped-out stock, and the strategy is still runnable. A stock that closes
above its new stop is then sold at the next open, right after it was bought. So read the rules aloud after every edit, and open a few trades in
the first backtest to see that they did what you said.

Each save makes a new version, and each run records the version it ran. **Change one thing, save,
and run the same period again**, then [compare the two runs](../backtests.md#compare-runs). If you
change three things at once, the result can't tell you which one mattered.

See [Saving a strategy](../glossary.md#save_strategy) and [Revision](../glossary.md#revision)
in the glossary. Next: [Backtests](../backtests.md).
