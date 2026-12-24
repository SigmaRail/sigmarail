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

Open **Strategies** and press **New strategy**. The page asks "How do you want to begin?", and
nothing is created until you choose:

| Begin from | What you get | What it costs you |
|---|---|---|
| A working example | every step filled in, ready to backtest | choices you didn't make |
| One of your screens | the stocks to consider, a rule that sells and an order to buy in | you write the buying, and check that the selling suits it |
| Blank | an empty strategy | you write every rule, including one that sells |

If this is your first strategy, start from an example, so that you can change one thing and see what
it does. You can change everything later, whichever you choose.

**Strategies** shows this page if an unsaved draft is waiting or you have no earlier strategy.
Otherwise it reopens the last strategy you had open in this browser. To open a different one, use
**Strategy library** above the editor, or **Open a saved strategy** on this page.

The editor has one tab per step (**Universe**, **Alpha**, **Portfolio**, **Risk** and
**Execution**), then **Settings**.

### Start from an example

There are five examples. Each card says what the example buys first, when it sells and when it
trades, and **Read it** shows every rule as a sentence without creating anything. **Copy and edit**
asks for a name, then opens an unsaved copy with the same rules. No example can be edited or
overwritten.

The pages in this section walk through one of them, "Trend template breakout with a risk ladder",
and call it the worked example. It buys strength and sizes each position from the risk to its stop.
It is also the only one of the five that trades at the open. The others trade at the close, which
paper trading can't run yet.

Read each rule in your copy, and delete what you can't explain. The examples show how a strategy is
written. None is evidence that its rules make money.

### Start from a screen

Press **Choose a screen**, pick one you saved, and press **Use this screen**. **Use in strategy** in
the [Screener](../screening.md) does the same with the screen in front of you. A draft opens, named
after the screen, with three things in it:

- **The screen, as its Universe.** Its filters, sort and limit are unchanged.
- **One Portfolio rule, "Starting sell rule".** It reads: "Sell when the stock has left the Universe,
  or its RS rating is below 70. A day with no RS rating never sells it." The RS rating, from 0 to
  100, ranks a stock's price gains over the past month to year against other stocks and ETFs. If your
  screen doesn't return it, Studio adds it to the Universe's columns and says so.
- **An order to buy in**, under **Candidate order** in Portfolio: RS rating, then "Average daily
  dollar volume, 20 sessions (USD)", highest first. Dollar volume is there only if your screen
  returns it. The order matters when more stocks qualify than your limits have room for. A stock with
  no RS rating that day goes last.

The draft can't run yet. You still write:

1. a **Universe** rule that says which of the screen's stocks to keep. One that includes every row
   keeps them all;
2. an **Alpha** rule that says when to buy;
3. a **Portfolio** rule that says how much to buy, and the limits under Allocation, such as the most
   positions to hold;
4. an **Execution** rule that places the orders,
   [sells as well as buys](execution.md#every-target-needs-an-order-rule).

The sell rule is a place to start, not advice. It sells the whole position. At each decision, a stock
you hold is treated like this:

| The stock you hold | RS rating | What the rule does |
|---|---|---|
| is in the Universe | 70 or more | keeps it |
| is in the Universe | below 70 | sells it |
| has left the Universe | any known rating | sells it |
| is in the Universe or has left it | unknown that day | keeps it |

Three things to check before you rely on it:

- **Your screen now decides sales too.** A stock leaves the Universe when it fails any filter, when a
  Universe rule leaves it out, or when it falls past the number the screen keeps. If the screen keeps
  50 and your stock slips from 48th to 51st, it is sold, even with an RS rating of 92. A small limit
  or a strict filter means more trades, and each one pays costs.
- **It is not a stop.** It never looks at what you paid or how far the price has fallen. A stock
  whose rating stays unknown isn't sold by this rule at all. To limit the loss on a position, add a
  [Risk](risk.md) rule.
- **It can undo your own buying.** If your rules buy a stock rated 65, this rule sells it at the next
  decision. Buy only above the level you sell at, or change the 70.

You can change the rule or delete it. If you delete it, write another that sells.

Sometimes Studio can't add the RS rating: the screen already returns 200 columns, the most allowed,
or uses the name for something else. The draft then has no sell rule and no buying order, and Studio
says that you need to write a rule that sells.

Putting a screen into a draft you already have changes only its Universe. No sell rule or buying order
is added.

### If you already have an unsaved draft

Studio keeps one draft that has never been saved, in this browser. **Continue**, at the top of the
page, opens it again. If you reload the editor, press **Restore** there instead. If a choice would
replace it, Studio asks first. **Keep my draft** leaves it as it is. Discarding it can't be undone.
When you begin from a screen, you can also put the screen in the draft.

The draft belongs to the browser tab you wrote it in. If you edit another new strategy in a second
tab, a notice there says that its edits aren't being kept. Press **Save** in that tab before you
leave it. If the same draft is open in two tabs, the first one you edit is kept, and the other shows
the notice at its next edit.

To be sure of keeping a draft, press **Save**. You can save a strategy that isn't finished.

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
They are: giving an [insight](../glossary.md#insight), which is Alpha's note that a stock shows
your setup; every Portfolio action; and selling all of a position in Risk. In Execution, too, the
first matching rule's order wins. Rules that should all apply go in Risk.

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
- **When it trades**: when, once each trading day, the strategy decides and trades.
  - **Trade at the open** decides before the market opens, from the previous close, and a market
    order fills at the open. **Minutes before the open** sets how early it decides; the worked example
    decides 30 minutes before. Choose it when your rules can wait overnight: every price they read is
    final, and paper trading can do the same. The cost is the overnight gap: a stock that jumps on
    news is bought at the higher price.
  - **Trade at the close** decides at the close, and a market order fills at that close or at
    the next session's open, whichever its rule asks for. Choose it when the idea depends on getting
    that day's price. The cost is realism: a backtest decides on the final close,
    which live trading [can't see in time](../glossary.md#close_stand_in), and paper trading can't
    run it yet.

  The **Decision timeline** shows one decision session and the ways paper trading differs from a
  backtest.
- **Parameters**: named values your rules read, such as `max_names` = 6. A number may have a
  minimum and a maximum. Its value must stay between them, and they are the range **Optimize** may
  try when it backtests many values.
- **Definitions**: a named expression written once and reused by any rule. The worked example
  defines `stop_distance` as the average entry price × the 14-day average true range (as a
  percent) × `stop_atr` ÷ 100, and its Risk rules use it to place the first stop.

See [When it trades](../glossary.md#when_it_trades), [Parameter](../glossary.md#param) and
[Definition](../glossary.md#def) in the glossary.

## Save

Nothing you change affects the saved strategy until you press **Save**. The badge under the name
says whether your edits are saved:

- **Draft**: a new strategy that has never been saved.
- **Unsaved changes**: a saved strategy with edits you haven't saved. **Revert** discards them
  all, and **Undo revert** brings them back until your next edit or save.
- **Saved**: what you see is what a backtest will run.

What you type during a first save isn't in that save. Press **Save** again. If you went to another
page first, Studio opens the strategy when the save finishes; press **Restore** to get those edits
back.

Studio checks the strategy as you edit, so there is no button to press. The status line beside the
badge gives the result: **Runnable once saved**, **Saved · runnable**, or the number of things to do.
You can save a strategy that still has things to do, but **Run backtest** waits until there are none.
A runnable strategy is one Check finds no problem in. A run can still fail, for example because it
ran out of memory. Its card under [Backtests](../backtests.md#find-a-run) then says why.

Check can't tell what you meant. In the worked example, change "below" to "above" in the
rule that sells a stopped-out stock, and the strategy is still runnable. A stock that closes
above its new stop is then sold at the next open, right after it was bought. So read the rules
aloud after every edit, and open a few trades in the first backtest to see that they did what you
said.

Each save makes a new version, and each run records the version it ran. **Change one thing, save,
and run the same period again**, then [compare the two runs](../backtests.md#compare-runs). If you
change three things at once, the result can't tell you which one mattered.

See [Saving a strategy](../glossary.md#save_strategy) and [Revision](../glossary.md#revision)
in the glossary. Next: [Backtests](../backtests.md).
