# 0150. A strategy's nightly paper run is one LEAN container that stays up, decides on ClickHouse data and trades with LEAN's own paper broker

- **Status:** Accepted (owner, 2026-12-27, [#1543](https://github.com/SigmaRail/sigmarail/pull/1543)): "Mark both accepted", with 0149. Rule 6, the paid feed, is not accepted and stays open for the owner. Partly built: what is built is in [contracts.md](../architecture/contracts.md), "Known gaps between records and code". Where the price source's code sits (the Cost line, and "Left to build" under "How live prices reach the containers") is superseded by [0156](0156-minute-price-source-outside-the-lean-fork.md)
- **Date:** 2026-12-27
- **Context doc:** [contracts.md](../architecture/contracts.md), "Run settings, costs and input capture" and "Timing, price basis, stops and order types"; `src/sigmarail_lab/live/` (`paper_runner.py`, `engine.py`), `src/sigmarail_lab/v3/lean_algorithm.py`. Builds on [0012](0012-strategy-state.md), [0098](0098-live-decisions-at-the-close.md), [0099](0099-live-session-inputs.md) and [0100](0100-paper-deployment-hosting.md). Who may start one is [0149](0149-paper-without-sign-off.md).
- **Need:** the owner, on a voice call of 2026-12-26 (speech-recognized, no link): "I think we would rely on lean as much as possible for this." "I think I just want the lean container running. It wakes, it's doing its own thing every night. It just uses Alpaca to get the data that it needs, and ClickHouse is available". On 2026-12-27 (typed): "Part of getting to live trading before the end of the day is being able to get the latest price before the close so we can submit the buy at close, in live trading that needs to come from alpaca, on a backtest on past dates that needs to come from clickhouse"; then, asked to be checked: whether LEAN already supports this. Offered last night's fields with today's price, or every field recomputed at 15:45, the owner chose: "Recompute every field". Asked whether more than three strategies should run on paper at once: "More than three". Asked whether paper fills should come in the evening from official prices or during the day from live ones: "orders should get their fill prices when scheduled in Lean", "IE during the day". Also #33 M3, paper trading.
- **Cost:** no new table. The container, its supervisor and its files exist. New: the price bars in the session file and its splits and dividends (rule 3), a price source in the LEAN fork that asks Alpaca once a minute (rule 3), a saved account (rule 4), a stop-and-sell without a broker's API, the paper report's return and benchmark (rule 8), and a memory measurement. Trading at the close costs what 0098 states (rule 5). Rule 6 would add a paid feed, $99 a month. Nothing is bought by accepting this record.

## What exists

[#896](https://github.com/SigmaRail/sigmarail/pull/896) built nearly all of this on 2026-12-10. It has never made a paper decision: [#883](https://github.com/SigmaRail/sigmarail/issues/883) is open and nothing was deployed on 2026-12-26.

| Part | Today |
|---|---|
| Engine | One LEAN live container per strategy, up for weeks. No LEAN CLI, no QuantConnect account |
| Fields | After each load, the runner writes that session's ClickHouse values to a hashed file, once. It looks every 10 minutes |
| Decision | At 09:00 ET, on the file for the session before. No file, no decision |
| Broker | Alpaca paper account |
| Restarts | Up to 3 a day after an unexpected exit, and after a host restart. Strategy state comes back from LEAN's object store; cash, positions and open orders from the broker; a mismatch stops it |
| Alerts | In Studio's Monitor. Nothing sends them to a person ([#1523](https://github.com/SigmaRail/sigmarail/issues/1523)) |

**Three faults, found by reading the code and not yet reproduced:**
- **LEAN's ClickHouse prices go stale.** The provider fixes its end date when the engine starts and keeps each ticker's file in memory (`ClickHouseDataProvider` in the LEAN fork). That suits a backtest. In a container that stays up, a ticker first seen in week two gets an old bar or none, and a later split is missed.
- **The price source changes after a ticker's first day.** From then on its bar is LEAN's live daily bar, built from Alpaca's stream. On the free plan that is one exchange, IEX, and at most [30 tickers](https://docs.alpaca.markets/us/docs/about-market-data-api). Exit rules would then read an IEX close beside ClickHouse fields. After an overnight restart, a held ticker has no bar at all.
- **A new ticker's first order is refused.** LEAN refuses an order for a security whose price is still zero, and nothing sets a new ticker's price. The [#883 plan](https://github.com/SigmaRail/sigmarail/issues/883#issuecomment-7588798493) called for setting it; the code doesn't.

## What LEAN already does at the close

Read in the SigmaRail LEAN fork and its Alpaca brokerage on 2026-12-27; nothing was run.

| Part | In LEAN | Our use |
|---|---|---|
| Same algorithm, data source swapped by configuration | Yes: the live feed and history provider are settings (`HistoryProviderManager`) | Used: Alpaca live, ClickHouse in a backtest (`live/engine.py`) |
| Today's price during the session | Yes: live, a daily subscription also gets a hidden minute feed that keeps the price current (`InternalSubscriptionManager`) | Not read. The live run refuses strategies that trade at the close |
| Wake before the close, early closes included | Yes: `BeforeMarketClose` | Used, in backtests only |
| Market-on-close order | Yes. The latest sending time is a setting, 15.5 minutes before the close by default (`MarketOnCloseOrder`). The Alpaca brokerage sends it as `cls` | Used, in backtests only |
| Indicators that include today's price | Yes, fed by hand before the close | Not used: each field has one SQL definition ([principle 7](../architecture/principles.md)) |
| Prices for many tickers at once | No. The live feed is one stream: consolidated if paid for, else IEX, at most 30 tickers. A history request is one call per ticker, and on the free plan stops 15 minutes ago | Ours to build, in the data area: 0098's producer reads Alpaca directly. `alpaca_bars.py` already asks for up to 200 tickers in one call |
| Our five-minute bars in a backtest | No. LEAN has no five-minute resolution, and our ClickHouse provider serves only daily bars | Not needed: a backtest decides on the day's close from ClickHouse (0098 rule 3) |
| SigmaRail's own fields with today's price: RS rank, breadth, stage, value scores | No | Ours to build: 0098 reruns their SQL at 15:45 |

## Decision

1. **Reuse the paper runner.** One LEAN container per strategy stays up and wakes itself for each session. No second runner and no nightly backtest.
2. **The broker is LEAN's own paper broker** (`PaperBrokerage`), one account per container. The owner wants more than three strategies at once, and Alpaca allows three paper accounts per login. There is no broker account to create. The starting cash and the account type are stated at the start, with no default.
3. **ClickHouse decides, and each order fills at its scheduled time on Alpaca's live price** (the owner, 2026-12-27).
   - **Decision.** Everything a decision before the open reads is from ClickHouse, for the same completed session, in one file. The session's file gains the raw price bar of every ticker in it, held ones included, beside the fields. A ticker without a bar has no price ([0042](0042-unpriced-symbols.md)). The engine asks LEAN's history for no decision price.
   - Before it decides, the algorithm sets each ticker's LEAN price to that close, adjusted for a split effective since. LEAN's account value and order checks then use it.
   - **Fills.** LEAN's broker asks our fill model for each fill while the market is open: at the open, at the close, or in the minute a stop or limit is reached. The [table below](#how-each-order-gets-its-price) gives each price. A fill reads only one-minute bars of the regular session that start after the order was placed, never LEAN's own daily bar of the same day, which includes the time before the order.
   - **The price source** is a setting, `alpaca_iex` at first. Once a minute it asks Alpaca for the latest one-minute bar of every ticker held or with a waiting order, in one call. It doesn't open a stream, so neither the 30-ticker limit nor the one-stream limit applies.
   - **No price, no fill.** A ticker that hasn't traded, or whose price can't be read, waits. An order at the open fills at the first price that comes that session, with its time recorded. If none comes before the close, the order expires, an alert says so, and the next decision decides again.
   - **Each evening,** the official price and the fill a backtest would have given are written beside each fill. The fill itself never changes.
   - **Splits and dividends.** A live price already includes a split on its first morning, so the split must be known before the open. At 09:00 the runner asks Alpaca for the day's [corporate actions](https://docs.alpaca.markets/us/reference/corporateactions-1), and SigmaRail applies each split once to shares, stops and waiting orders. Alpaca doesn't guarantee when a split appears there. So if the list can't be read, nothing trades that day, and a ticker that opens below 60% or above 170% of its last close with no split listed doesn't trade either. Both raise an alert. Dividends are cash, and come from the evening's file. LEAN's own route would miss both: the factor file has no event past the last bar, and it is read once.
   - The decision, with its orders, is written before the session trades and is never changed. That is what makes it a forward test and not a backtest.
4. **The account is saved, and a restart continues from it.**
   - After each fill and each decision, the engine saves one file, whole or not at all: cash (unsettled cash too), holdings, stops and waiting orders, with the strategy's state. Each order keeps its session and its original time.
   - At a start, the runner gives LEAN the saved cash and holdings through its own settings (`live-cash-balance`, `live-holdings`). Waiting orders are placed again from the file, each once, under their own session. Then the built protection step puts missing stops back. LEAN's paper broker remembers no orders by itself.
   - **Down at the scheduled time.** LEAN's broker lives in the container, so nothing fills while it is down. An order whose time passed expires with an alert, and the next decision decides again. A stop is put back and judged from then on: if the price is already below it, the shares sell at that price, marked late. No fill is made up from an earlier price. At a real broker, orders and stops keep working while our container is down, so these alerts count against the container, not the strategy.
   - **Stop and sell** cancels the waiting orders, sells everything at the next price of a regular session, and then stops. The engine does this inside its own account when the runner asks it to, and the runner reports it sold only from the engine's answer and the saved account ([#1582](https://github.com/SigmaRail/sigmarail/issues/1582)). A holding with no price before that session's close stays held, and the deployment reads partly sold.
5. **At the close, [0098](0098-live-decisions-at-the-close.md) is built as accepted: every field that moves with the session is recomputed at 15:45** (the owner, 2026-12-27: "Recompute every field"). Facts that don't move, such as fundamentals, keep their latest value, as 0098 says.
   - **Kept from LEAN, not built again:** the wake before the close, early closes, the market-on-close order with its latest sending time as a setting, and the data source switched by configuration.
   - **Ours to build:** one call for many tickers' prices up to 15:45, a provisional row for today, and the rerun of the fields' SQL over it in a scratch database. LEAN has none of these.
   - **Live and paper** read Alpaca's price at 15:45, in a call that needs no live stream. **A backtest** reads the day's close from ClickHouse, as 0098 rule 3 says. On paper, the market-on-close order fills after 16:00 at the day's last live price (rule 3), not at the closing auction's.
   - 0098 rule 5 holds: a stop is cancelled or reduced before a closing sale is sent, so shares are never sold twice. A backtest did sell twice on 2026-12-27, when an add and its stop filled in one bar ([#1545](https://github.com/SigmaRail/sigmarail/issues/1545)). Its fix lands before the first paper start.
6. **Today's volume gets a live source; the VIX waits for one answer.** *Not accepted yet: it costs money, and the owner decides it later. Until it is accepted and measured, 0098 stands and refuses both.*
   - **Volume.** `stand_in_source` gains a second value, `alpaca_sip`: Alpaca's real-time feed from every US exchange. The same feed supplies today's price, high and low, so they stop depending on IEX's few percent of trading.
   - **Volume to 15:45 isn't the day's volume,** so the provisional row holds an estimate: volume to 15:45, divided by the share of its day that this ticker usually trades by 15:45. The share is the ticker's median over its last 20 sessions before today, from Alpaca's consolidated five-minute bars, which the nightly load already stores. Early closes and sessions whose load didn't finish don't count. A ticker with fewer than 20 such sessions in the last 30, or a share below a stated minimum, has no volume that day. Every field that reads volume is then recomputed by its own SQL.
   - **Its known weak spot** is a day with a large closing auction. The auction is about 9% of a normal day's volume and about 20% on index-rebalance and option-expiry days ([BMLL, 2024](https://www.bmlltech.com/news/market-insight/into-the-close-unpacking-u-s-closing-auction-dynamics-and-the-impact-of-the-russell-reconstitution)). By arithmetic, the estimate is then about 12% low. In a 20-day average that is about 0.6%; a rule on today's volume alone takes all of it.
   - **It is measured before it is used,** on Alpaca's five-minute bars from 2016: the estimate's median and 90th-percentile error by dollar volume, on ordinary and on expiry or rebalance days, and how often a volume rule changes its answer. The owner sets the pass limit before the result is seen. Stored bars can include trades reported late, so live pulls at 15:45 are compared as well. The fields leave `none` in an amendment that states those numbers. *Not measured yet: ClickHouse didn't answer a small sample query within 60 seconds on 2026-12-27.*
   - **The VIX** is the last published value at or before 15:45. If none was published in the five minutes before, only the fields built on it are unknown; the rest of the market row stands. That needs [#720](https://github.com/SigmaRail/sigmarail/issues/720) first: today's SQL turns a missing VIX into a neutral 0.5 in `s_vix` and into calm in `s_risk_off`.
7. **A late load skips the day.** If the file isn't there at 09:00 ET, there is no decision, and an alert names the date. At the close, late stand-in rows do the same (0098 rule 6). Stops and orders already waiting keep working on live prices. The run never decides on older data and never makes up a missed day. This is 0099 rule 3, unchanged.
   - A before-the-open decision that starts at or after 09:25 ET is skipped and recorded like any missed session.
8. **Dividends are part of the result.** They are added to cash from the session's file (rule 3), so `total_return` includes them, as in a backtest. The benchmark's closes and dividends come from ClickHouse. The report shows the stated costs, as a backtest does.
9. **One container per strategy, and memory sets how many.** The broker no longer limits it; Turnip does. The code allows two today (0100), and Docker had 7.75 GiB there when a one-year backtest was killed for memory ([#447](https://github.com/SigmaRail/sigmarail/issues/447)). The first container runs for five sessions and its peak memory is measured. Each then gets a memory limit, and the maximum is set from it, in an amendment here. More than three is the goal, not yet a promise.
10. **What is recorded:** at the start, the strategy's content hash, start session, starting cash, account type, benchmark, costs, code and image. Each session, the data date, the file and its hash, the decision, orders and fills. Nothing is rewritten. If a table is loaded again later, that is an alert, the record stands, and using the corrected data means a new paper run (0099 rule 2).

## Example: `research-964-growth-breakout-at-open`

- **Monday, 20:00 ET:** the nightly load runs. When it finishes, the runner saves Monday's fields and price bars for this strategy.
- **Tuesday, 09:00:** the container wakes, applies the day's splits, reads the file, decides, and places its market-on-open orders.
- **Tuesday, 09:31:** the first minute's prices arrive. Each order fills at that minute's first trade, and the account is saved.
- **Tuesday, 20:00:** Tuesday's load runs. The official open is written beside each fill.
- **Wednesday, load late:** no file for Tuesday at 09:00. No decision, one alert. Positions stay as they are.
- **Turnip restarts overnight:** the runner starts the container again from the saved account.

So it wakes in the morning, not at night: the data is final at night, and the orders are for the open.

## How each order gets its price

Read in LEAN's `EquityFillModel` and `PaperBrokerage` and in `lean_algorithm.py` on 2026-12-27; nothing was run. Our algorithm asks LEAN for daily bars. Live, LEAN adds a hidden one-minute feed for each of those tickers, and its broker looks for fills about once a second.

| Order | LEAN's own rule on that feed | On paper here | In our backtest |
|---|---|---|---|
| Market at the open | The first trade of the first regular-session minute that has one, known when that minute ends | LEAN's rule as it is: about 09:31, later for a ticker that trades late | The official open |
| Market at the close | At 16:00, the last bar it has, which may be a minute old | Waits for the last minute's bar, then its close | The official close |
| Stop | The stop price in the first minute that reaches it, or that minute's open if it opened below | The same, by our rules ([0028](0028-resting-session-orders.md) rule 4), minute by minute | The same rules, on the whole day's bar |
| Limit | The same way | The same | The same rules, on the whole day's bar |

The stated slippage and costs are added to all of them, as in a backtest.

**Where paper and backtest will differ:**
- **At the open and the close,** IEX's first or last trade isn't the official auction price. The free feed sees a few percent of trading.
- **Stops and limits** can be missed on paper, because IEX may not see the day's exact low or high. The backtest sees both.
- **On the day a position is bought,** paper knows whether the stop was reached before or after the buy. The backtest has to assume it when the day's bar can't say.

The evening comparison (rule 3) measures all three.

**Our live code needs two changes for this.** The market-on-close fill uses the decision's price instead of the last one. And nothing keeps a fill from reading a bar from before the open, or the day's own daily bar.

## Which broker

| | LEAN's own paper broker (chosen) | Alpaca paper account |
|---|---|---|
| Accounts | No limit | Three per login, by an Alpaca employee's [forum answer](https://forum.alpaca.markets/t/feature-request-more-paper-trading-accounts/18125) |
| After a restart | Cash and holdings are given back from our saved file; LEAN has settings for both | Kept by Alpaca |
| Dividends | Added from the session's file | [Not paid](https://docs.alpaca.markets/us/docs/paper-trading) |
| Fills | Our fill rules, on live one-minute prices | Alpaca's simulation against the national best quote, with random partial fills |
| Tests the order path live trading will use | No | Mostly |
| Left to build | The saved account, dividends and splits, and the price source (stop and sell is built, [#1582](https://github.com/SigmaRail/sigmarail/issues/1582)) | Nothing for the broker; a trading key only the owner can create |

**What this gives up.** Refused orders, partial fills and slow cancels at a real broker are not exercised. So before real money, a strategy also runs on an Alpaca paper account. The live record sets how long. The Alpaca connector stays for that.

## How live prices reach the containers

| | One call a minute (chosen) | A stream through one shared container |
|---|---|---|
| Tickers on the free plan | No stated limit per call. The limit is 200 calls a minute, and each strategy uses about one | [30 in all](https://docs.alpaca.markets/us/docs/about-market-data-api), shared by every strategy. The first two can hold 13 between them, and on a day of replacements the buys and sales are both counted. Adding `buffett-quality-value-20-broad` makes 33 |
| Strategies | Each container makes its own call | Alpaca allows most users [one stream at a time](https://docs.alpaca.markets/us/docs/streaming-market-data) and refuses a second, even with the same key. So one more container holds it and passes prices on |
| If it stops | One strategy waits for prices | Every strategy waits for prices |
| Price of a fill | The minute bar's | The same: LEAN builds a minute bar from the stream before it fills |
| Left to build | A small price source in the LEAN fork | The container: the only ready image found was last updated almost six years ago. Also a rule for which orders to refuse past 30 tickers |

**Recommendation:** one call a minute. LEAN fills on finished minutes either way, so the stream would add a container and a ticker limit without a better price. Alpaca's [latest bars](https://docs.alpaca.markets/us/reference/stocklatestbars-1) call takes a list of tickers and gives IEX prices on the free plan. How soon after a minute its bar appears isn't stated, and step 1 measures it. If it is too slow, the shared container is the fallback.

**A more accurate free price exists, 15 minutes late.** By an Alpaca employee's [forum answer](https://forum.alpaca.markets/t/latest-bar-api-not-returning-most-recent-bar/17672), the same call can give every exchange's trades with that delay. Fills would then arrive 15 minutes after their time. It isn't proposed, but it is the first thing to try if the evening comparison shows IEX's gap is too large. Rule 6's paid feed gives the same prices with no delay.

## Live sources for volume## Live sources for volume and the VIX

Prices are from the vendors' own pages, read as copies stored between December 26 and 27, 2026. Nothing was bought or signed up for.

| Source | Volume at 15:45 | VIX at 15:45 | Cost |
|---|---|---|---|
| Alpaca, free plan (0098 today) | IEX only, a few percent of the day | No | $0 |
| **Alpaca, Algo Trader Plus (proposed)** | Yes: [every US exchange, no ticker limit](https://docs.alpaca.markets/us/docs/about-market-data-api) | Listed, not confirmed. The docs name [the VIX](https://docs.alpaca.markets/docs/real-time-index-data), one value every 15 seconds, and say only that it "requires a subscription". The [index options page](https://docs.alpaca.markets/us/docs/index-options) says the VIX isn't in the first offering | $99 a month. No price is shown for index data |
| Massive (formerly Polygon), Indices Advanced | No | Very likely: [all index tickers, real time](https://massive.com/indices); the plan page doesn't name the VIX | $99 a month more |
| Tradier | No, not for this use | [Live Cboe index values](https://docs.tradier.com/brokerage-api/market-data), for customers who trade there | No price shown; needs a brokerage account |
| Interactive Brokers | No, not for this use | A [Cboe index package](https://www.interactivebrokers.com/en/pricing/research-news-marketdata.php); the page doesn't name the VIX | $3.50 a month; needs a brokerage account |
| Cboe's own delayed quotes page | No | Delayed, and the page [forbids automated reading](https://www.cboe.com/delayed_quotes/vix) | Can't be used |

**Recommendation:** plan on Algo Trader Plus, and buy it only when #819 is ready to run on paper and the measurements above have passed their stated limits. One subscription gives volume and better prices for every ticker. Before buying, ask Alpaca two things:
- Does it include the VIX? If not, the VIX stays refused. One saved strategy needs it, and a second $99 a month for one number isn't worth it.
- Which account does it need? Alpaca says a paper-only account [gets IEX data only](https://docs.alpaca.markets/us/docs/paper-trading), so the feed may need a live account, opened by the owner.

Rejected for volume: the raw volume to 15:45, which is always too low; yesterday's volume, which 0098 already rejects; and IEX's volume scaled up, from a few percent of the trading. Rejected for the VIX: computing it ourselves from S&P 500 option quotes, a second definition of a published number.

## Can everything be recomputed in two minutes?

0098 rule 2 allows two minutes, from 15:45 to 15:47, for the prices, the provisional rows and every recomputed field.

**Known:**
- By their declared sources, about 48 of the 64 transforms read daily prices, directly or through another table. Some, such as forward returns, no strategy may read. Many need the one before them, so they can't all run at once.
- One of them has been timed for one session. The daily EMAs took 1.25 seconds for all tickers when the day before was stored, and about 20 seconds when it wasn't ([#1265](https://github.com/SigmaRail/sigmarail/issues/1265#issuecomment-7790748863)). That run also showed that transform SQL works in a second database.
- Every transform over ten sessions took about 11 minutes on 2026-12-07 ([#121](https://github.com/SigmaRail/sigmarail/issues/121#issuecomment-7483120143)). That is no estimate for one session: it wrote stored tables, rebuilt whole weeks and months at a time, and the SQL has changed since.
- The price fetch can mostly be done early. A whole session of five-minute bars was about 230 requests when last measured ([INTRADAY_BARS.md](../INTRADAY_BARS.md)), and all but the last few minutes can be read before 15:45.
- `marketcap` needs its own answer. It is read from Sharadar's daily table for the same date, so a plain rerun gives nothing for today. `buffett-quality-value-20-broad` ranks on it. The build classifies it, as 0098 rule 3 asks.

**Unknown:** the time to fetch the last bars, the time for one session through all of them, the slowest chain, the peak memory beside running paper containers, and how the scratch database reads years of history without a copy.

**The measurement that settles it,** on Turnip with the owner's go-ahead, outside the nightly load:
1. Take 20 past sessions. For each, build the provisional rows from the five-minute bars up to 15:45.
2. Rerun every transform a strategy field needs, for that one session, in a scratch database. Do each session five times, with two paper-sized containers running.
3. Record the seconds and peak memory of each transform and of the whole. Time 100 real fetches of the last bars as well. The 99th percentiles of the two, added, must stay under two minutes.
4. Run once more with the session's stored daily row, with every stored row from that day on hidden. The results must equal the stored fields, which proves the scratch run is the same definition.

**If it is too slow:** first, build before 15:47 only the fields that running strategies read, found from the lineage manifest. That keeps the owner's choice, because every moving field a decision reads is still recomputed. If that isn't enough, 0098 rule 2 already says what to do: move all three times earlier in five-minute steps, by amendment.

## Why

The owner asked to rely on LEAN, and the runner is mostly built. Most of what live trading needs runs every day: the wake-up, the files, the saved state and restarts.

Rejected:
- **Filling in the evening on ClickHouse's official bar** (an earlier version of this pull request). It would match the backtest and lose nothing while the container is down. The owner wants each order filled at its scheduled time, as live trading does.
- **A nightly rerun of a backtest over saved inputs** (this pull request's first design). It would repeat every past decision each night, so a later data correction or code change could alter one. The container decides once, saves the decision and goes on from its own account. It is also mostly built, and it is what live trading will use.
- **Alpaca paper accounts** (an earlier version of this pull request): three per login, and the owner wants more than three strategies at once.
- **Decide on Alpaca's prices before the open.** The day is complete by then, so ClickHouse has its close. The fields are computed from ClickHouse's prices. An Alpaca close against a ClickHouse moving average can cross on a data difference alone, and the backtest reads ClickHouse.
- **Last night's fields with today's price** (an earlier version of this pull request: a third decision time, `before_close`). It needs no scratch database, and volume and the VIX would be last night's. But a stock that qualifies only on today's prices is seen a day late, the document gains a timing the backtest must learn, and five accepted records assume one data date per decision. The owner chose to recompute every field.
- **Compute the fields with LEAN's indicators.** Averages and ranges could be; ranks, breadth and value scores couldn't. Every field that could would then have two definitions.
- **One container for several strategies.** LEAN runs one algorithm per process. Sharing would mix cash, state and failures, to save an amount of memory nobody has measured.

## Limits and risks

- **Strategies that trade at the close can't use it until [#819](https://github.com/SigmaRail/sigmarail/issues/819) is built** (rule 5).
- **What each saved strategy needs,** from five read on 2026-12-27:

  | Strategy | 0098, free feed | With rule 6 |
  |---|---|---|
  | `retirement_stage_spym_sso_draft` (2 funds) | Runs | Runs |
  | `buffett-quality-value-20-broad` (60 rows) | No refused field found | The same, on better prices |
  | `buffett-quality-value-50-large-risk-switch` (60 rows) | Refused: its risk switch is built on the VIX | Runs only if a live VIX source is found |
  | `trend-template-breakout-at-close-838` (50 rows) | Refused: its dollar-volume floor includes today. Reading the floor a day back with `lag` fixes it, for free | Runs unchanged |
  | `leader_breakout_four_rule_draft` | Refused: its volume averages include today. But every order it sends is for the next session, so deciding before the open should place nearly the same ones. A backtest of both would confirm it | Runs unchanged |

- **The two sides still differ.** Live decides on a 15:45 price and, with rule 6, an estimated volume; a backtest reads the day's final values. 0098 rule 7's nightly comparison measures the gap for every field a decision read, and it covers volume too.
- **Memory is unmeasured.** Docker on Turnip had 7.75 GiB when a one-year backtest was killed for memory ([#447](https://github.com/SigmaRail/sigmarail/issues/447)). A container that is up all day shares that with backtests and the rest of the stack.
- **A dead Turnip is silent.** Until #1523 is built, nobody is told that a morning had no decision.
- **The nightly load is suspended while a staging fix is in development** ([0133](0133-work-folder-staging-channel.md)). Each of those nights is a skipped day.
- **Paper fills aren't live fills.** They use the stated costs, and assume the full size fills at one IEX price. An order the size of a stock's opening auction would not.
- **Not proven: the live price source.** The runner sets the order handler for a real broker, and LEAN's paper broker needs the other one, as LEAN's own `live-paper` settings do. The price source is new code. Step 1 proves both before anything else is built.
- **A container that is down misses trades.** Two restarts at the wrong minute can change a month's result. The report counts missed and late fills, so a poor paper result can be told from a poor strategy.

## Records this changes

| Record | Change |
|---|---|
| [0099](0099-live-session-inputs.md) rules 1, 2 and 4 | The session file holds the price bars, so a new ticker's bar no longer comes from LEAN's history. Held tickers come from the saved account |
| [0028](0028-resting-session-orders.md) rule 4 | On paper its fill rules are applied minute by minute, so a stop works from the minute after its position is bought |
| 0098 rules 1 and 3 | On paper, a market-on-close order fills at the last live price, not at the official close |
| 0099 rule 5 | Cash and account type are stated at the start, and the brokerage is LEAN's paper broker |
| [0012](0012-strategy-state.md) | On paper the saved account is authoritative, since no outside broker holds one |
| [0098](0098-live-decisions-at-the-close.md) rule 3 | Nothing for rule 5. If the owner accepts rule 6: `stand_in_source` gains `alpaca_sip`, and volume leaves the `none` list once its measurement is recorded. The VIX leaves it only when its source is named |
| 0098 rule 7 and Consequences | Its measurements on an Alpaca paper account (order cutoff, cancel times, close fills) move to before real money. The build-time measurement stays before paper |
| [0101](0101-decision-timeline.md) rule 3 | Its list of backtest-to-paper differences: paper fills on IEX's one-minute prices |
| 0100 rule 2 | The maximum of 2 becomes a measured number, with a memory limit per container |
| 0100 rules 4 and 5 | Paper uses the data updater's Alpaca key, for prices only. No key that can trade. The clock check uses a time source that needs no account |
| [0103](0103-served-deployment-states-and-checks.md) | A deployment holds a slot but no shared paper account |

## Consequences

- **Order of work, each its own issue:**
  1. Rules 2 to 4, proved in the real LEAN image over several days, with a restart in the middle. #1545's fix comes first, because paper uses the same fill rules. This step also measures how soon a minute's bar arrives.
  2. 0149's gate change, then a first start. It needs no broker account and no new key. *Proposed order:*
     - **First, `research-964-growth-breakout-at-open`.** It already decides before the open and needs no edit. It has no backtest yet, so it needs one and the Validator's `accept` first (0149).
     - **Second, `leader_breakout_four_rule_draft`, once the backtests started on 2026-12-27 are finished and compared.** If they don't support it, another strategy takes this place. Today it decides at the close, so it needs a saved copy that decides before the open. That copy is a new version, with its own backtest and `accept`. Every order it sends is for the next session, and it reads the same completed day either way.
     - **Neither needs step 3 or the paid feed.** Both would start in cash: both buy only after the same market score has been at least 0.5 for three sessions, and it was 0.37 on 2026-12-24 (last at 0.5 on 2026-11-04). The run is still useful, because it tests the files, the wake-up and the decision, but no order.
  3. #819 as 0098 describes it (rule 5). Its two measurements, the two-minute rebuild and the volume estimate, can come first.
  4. #1523, so an alert reaches a person. It can be built beside #819.

  Memory (rule 9) is measured during the first five sessions of step 2. More strategies start after that.
- **What #819 depends on.** Step 2 comes first: 0098 waits for [#883](https://github.com/SigmaRail/sigmarail/issues/883), which is done when a paper deployment makes its first decision. Nothing in it depends on #1523 or the memory limit.
- Tests, on synthetic data: a held ticker's decision bar is ClickHouse's; a new ticker's first order is accepted, also days after the start; a split and a dividend after the start are applied; an order at the open, at the close and at a stop fills once, at its own minute's price; a bar from before the order, from before the open, or for the whole day fills nothing; a ticker with no trade waits, then expires at the close; a stop and a closing sale on the same day sell the shares once; a restart before the open, during the session and after the close gives the same account; an order whose time passed while the container was down expires; a missing split list stops the day's trading; a day whose minutes add up to its daily bar gives the backtest's fills, except where the table above says they differ.

## Open questions for the owner

1. Should trading at the close plan on Alpaca's paid feed, $99 a month, for today's volume (rule 6)? Without it, a strategy that reads today's volume stays refused at the close. It would also price every fill from all exchanges. This can wait until #819 is built.
