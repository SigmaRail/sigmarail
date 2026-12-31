# Screening stocks

Research in Studio happens on four pages: the **Screener** finds the stocks that meet your
criteria, **Charts** shows one stock in depth, **Watchlists** keeps the stocks you follow, and
**Market** shows the condition of the market as a whole.

## Screener

A screen is a set of filters, a way to rank the stocks that pass them, and how many of the top
ones to keep. The Screener runs it on one trading day and lists the result.

### Start from an example or build your own

When no screen is open, the Screener offers a few example screens; pick one to see a working
screen and its filters. To build your own:

1. **Add a filter** to say which stocks qualify, for example price above its 50-day average.
   Filters joined by "and" must all be met.
2. **Pick how to rank** the stocks that pass: a field or a formula, highest or lowest first.
3. **Choose how many to keep** with **Keep top**.

**Edit**, beside the filters, opens them for changing. Each filter shows the field's full name
and its unit, so you can see exactly what it compares.

### Choose the day

The date at the top right picks the trading day the screen runs on. The Screener opens on the
latest day that has data loaded and says so when a later day has none yet. Pick an earlier date
to see which stocks passed on that day.

### Read the result

The result lists each stock that passed, ranked as you chose, with columns such as price,
[relative strength](../concepts/relative-strength.md), average true range and sector. **Columns** chooses which ones show, and
the buttons beside **Keep top** switch between a list and a grid. When no stock passes, the
Screener says so and offers to edit the filters.

**Membership history** shows how many stocks passed the screen on each day over a period you
pick, from one month to all loaded history, and how that list was spread across sectors.

### Save, load and use a screen

**Save** keeps the screen under your account. **Load screen** opens a system screen or one you
saved; you can filter the list and search it by name.

**Use in strategy** takes the screen into a strategy's Universe step, where it decides which
stocks the strategy considers each day. A new strategy begun this way also gets a first rule that
sells and an order to buy in.
[Start from a screen](writing-a-strategy/README.md#start-from-a-screen) explains both and lists what
you still have to write.

## Charts

**Charts** shows one stock: type its symbol and choose **View**. The page opens on the
**Overview**, which groups the stock's facts for the chosen day:

- **Trading:** price, 5-day change, average volume over 50 days, market cap, distance from the
  52-week high, and average true range.
- **Ratings:** relative strength, the technical, setup, growth and overall ratings, and the
  latest earnings surprise.
- **Company metrics:** earnings per share over the last twelve months, returns on equity and
  invested capital, margins, debt to equity, and the price-to-earnings and price-to-sales
  ratios.

A dash means that value is not available for that stock on that day.

Below the overview is the price chart, which shows daily or weekly bars over the range you pick;
**Indicators** adds lines to it. Further down, the stock's reported revenue and earnings are set
against analysts' estimates, quarter by quarter or year by year, with each beat or miss marked.

## Watchlists

**Watchlists** keeps lists of the stocks you follow. **New list** starts one, and **Import
symbols** adds many symbols at once. Each stock in a list shows its latest price, change and
relative strength; **More details** opens the rest, and the cross removes it from the list.

## Market

**Market** shows the market's condition through time: its regime, its breadth and its
volatility. Choose a date range and **Load** to see how they moved. The summary for the current
session includes whether a bear market is active and the share of stocks trading above their
200-day average; **All session metrics** lists the rest, and the **Metric guide** explains each one.

## With an AI assistant

An AI assistant connected to SigmaRail MCP can look up a stock, preview a screen on a date, and
save a screen to your account. [Working with an AI agent](agents-and-mcp.md) covers connecting
one.
