# 0150. A strategy's nightly paper run is one LEAN container that stays up, decides on ClickHouse data and trades with LEAN's own paper broker

- **Status:** Proposed
- **Date:** 2026-12-27
- **Context doc:** [contracts.md](../architecture/contracts.md), "Run settings, costs and input capture" and "Timing, price basis, stops and order types"; `src/sigmarail_lab/live/` (`paper_runner.py`, `engine.py`), `src/sigmarail_lab/v3/lean_algorithm.py`. Builds on [0012](0012-strategy-state.md), [0098](0098-live-decisions-at-the-close.md), [0099](0099-live-session-inputs.md) and [0100](0100-paper-deployment-hosting.md). Who may start one is [0149](0149-paper-without-sign-off.md).
- **Need:** the owner, on a voice call of 2026-12-26 (speech-recognized, no link): "I think we would rely on lean as much as possible for this." "I think I just want the lean container running. It wakes, it's doing its own thing every night. It just uses Alpaca to get the data that it needs, and ClickHouse is available". On 2026-12-27 (typed): "Part of getting to live trading before the end of the day is being able to get the latest price before the close so we can submit the buy at close, in live trading that needs to come from alpaca, on a backtest on past dates that needs to come from clickhouse"; then, asked to be checked: whether LEAN already supports this. Offered last night's fields with today's price, or every field recomputed at 15:45, the owner chose: "Recompute every field". Asked whether more than three strategies should run on paper at once: "More than three". Also #33 M3, paper trading.
- **Cost:** no new table. The container, its supervisor and its files exist. New: the price bars in the session file and its splits and dividends (rule 3), settling fills on the day's official bar (rule 3), a saved account (rule 4), a stop-and-sell without a broker's API, the paper report's return and benchmark (rule 8), and a memory measurement. Trading at the close costs what 0098 states (rule 5). Rule 6 would add a paid feed, $99 a month. Nothing is bought by accepting this record.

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
3. **ClickHouse decides, and ClickHouse's official bar fills.** *How orders fill is the owner's choice; see the comparison below.*
   - **Decision.** Everything a decision before the open reads is from ClickHouse, for the same completed session, in one file. The session's file gains the raw price bar of every ticker in it, held ones included, beside the fields. A ticker without a bar has no price ([0042](0042-unpriced-symbols.md)). The engine asks LEAN's history for no decision price.
   - Before it decides, the algorithm sets each ticker's LEAN price to that close, adjusted for a split effective since. LEAN's account value and order checks then use it.
   - **Splits and dividends** come from the session's file too, and SigmaRail applies each once, also after downtime. LEAN's paper broker adds a dividend to cash only when its feed delivers one, and ours would miss it: the factor file has no event past the last bar, and it is read once.
   - **Fills.** Orders wait in LEAN during the session. When the session's file arrives that evening, SigmaRail settles each order against the bar of the session it names, never against a later one: a market order at the official open or close, and a limit or stop by the daily rules a backtest uses ([0028](0028-resting-session-orders.md) rule 4). LEAN's broker asks our fill model for each fill, so the rules exist once.
   - The decision, with its orders, is written before the session trades and is never changed. That is what makes it a forward test and not a backtest.
4. **The account is saved, and a restart continues from it.**
   - After each settlement and each decision, the engine saves one file, whole or not at all: cash (unsettled cash too), holdings, stops and waiting orders, with the strategy's state. Each order keeps its session and its original time.
   - At a start, the runner gives LEAN the saved cash and holdings through its own settings (`live-cash-balance`, `live-holdings`). Waiting orders are placed again from the file, each once, under their own session. Then the built protection step puts missing stops back. LEAN's paper broker remembers no orders by itself.
   - So a container that is down during the day misses no fill: its orders and stops are judged on the day's bar when it is back.
   - **Stop and sell** cancels the waiting orders, sells everything at the next open, settles, and then stops. Today the runner asks Alpaca to do this.
5. **At the close, [0098](0098-live-decisions-at-the-close.md) is built as accepted: every field that moves with the session is recomputed at 15:45** (the owner, 2026-12-27: "Recompute every field"). Facts that don't move, such as fundamentals, keep their latest value, as 0098 says.
   - **Kept from LEAN, not built again:** the wake before the close, early closes, the market-on-close order with its latest sending time as a setting, and the data source switched by configuration.
   - **Ours to build:** one call for many tickers' prices up to 15:45, a provisional row for today, and the rerun of the fields' SQL over it in a scratch database. LEAN has none of these.
   - **Live and paper** read Alpaca's price at 15:45, in a call that needs no live stream. **A backtest** reads the day's close from ClickHouse, as 0098 rule 3 says. On paper, the market-on-close order then settles at the official close (rule 3).
   - 0098 rule 5 holds: a stop is cancelled or reduced before a closing sale is sent, so shares are never sold twice. A backtest did sell twice on 2026-12-27, when an add and its stop filled in one bar ([#1545](https://github.com/SigmaRail/sigmarail/issues/1545)). Its fix lands before the first paper start. One addition: if the day's low up to 15:45 has already reached the stop, the stop counts as hit and no closing sale is sent. IEX can miss such a low, and then the sale stands.
6. **Today's volume gets a live source; the VIX waits for one answer.** *An option for the owner: it costs money. Until it is accepted and measured, 0098 stands and refuses both.*
   - **Volume.** `stand_in_source` gains a second value, `alpaca_sip`: Alpaca's real-time feed from every US exchange. The same feed supplies today's price, high and low, so they stop depending on IEX's few percent of trading.
   - **Volume to 15:45 isn't the day's volume,** so the provisional row holds an estimate: volume to 15:45, divided by the share of its day that this ticker usually trades by 15:45. The share is the ticker's median over its last 20 sessions before today, from Alpaca's consolidated five-minute bars, which the nightly load already stores. Early closes and sessions whose load didn't finish don't count. A ticker with fewer than 20 such sessions in the last 30, or a share below a stated minimum, has no volume that day. Every field that reads volume is then recomputed by its own SQL.
   - **Its known weak spot** is a day with a large closing auction. The auction is about 9% of a normal day's volume and about 20% on index-rebalance and option-expiry days ([BMLL, 2024](https://www.bmlltech.com/news/market-insight/into-the-close-unpacking-u-s-closing-auction-dynamics-and-the-impact-of-the-russell-reconstitution)). By arithmetic, the estimate is then about 12% low. In a 20-day average that is about 0.6%; a rule on today's volume alone takes all of it.
   - **It is measured before it is used,** on Alpaca's five-minute bars from 2016: the estimate's median and 90th-percentile error by dollar volume, on ordinary and on expiry or rebalance days, and how often a volume rule changes its answer. The owner sets the pass limit before the result is seen. Stored bars can include trades reported late, so live pulls at 15:45 are compared as well. The fields leave `none` in an amendment that states those numbers. *Not measured yet: ClickHouse didn't answer a small sample query within 60 seconds on 2026-12-27.*
   - **The VIX** is the last published value at or before 15:45. If none was published in the five minutes before, only the fields built on it are unknown; the rest of the market row stands. That needs [#720](https://github.com/SigmaRail/sigmarail/issues/720) first: today's SQL turns a missing VIX into a neutral 0.5 in `s_vix` and into calm in `s_risk_off`.
7. **A late load skips the day.** If the file isn't there at 09:00 ET, there is no decision, and an alert names the date. At the close, late stand-in rows do the same (0098 rule 6). Waiting orders and stops settle when their session's file arrives. The run never decides on older data and never makes up a missed day. This is 0099 rule 3, unchanged.
8. **Dividends are part of the result.** They are added to cash from the session's file (rule 3), so `total_return` includes them, as in a backtest. The benchmark's closes and dividends come from ClickHouse. The report shows the stated costs, as a backtest does.
9. **One container per strategy, and memory sets how many.** The broker no longer limits it; Turnip does. The code allows two today (0100), and Docker had 7.75 GiB there when a one-year backtest was killed for memory ([#447](https://github.com/SigmaRail/sigmarail/issues/447)). The first container runs for five sessions and its peak memory is measured. Each then gets a memory limit, and the maximum is set from it, in an amendment here. More than three is the goal, not yet a promise.
10. **What is recorded:** at the start, the strategy's content hash, start session, starting cash, account type, benchmark, costs, code and image. Each session, the data date, the file and its hash, the decision, orders and fills. Nothing is rewritten. If a table is loaded again later, that is an alert, the record stands, and using the corrected data means a new paper run (0099 rule 2).

## Example: `research-964-growth-breakout-at-open`

- **Monday, 20:00 ET:** the nightly load runs. When it finishes, the runner saves Monday's fields and price bars for this strategy.
- **Tuesday, 09:00:** the container wakes, reads the file, decides, and saves its market-on-open orders.
- **Tuesday, 20:00:** Tuesday's load runs. The orders settle at Tuesday's official open, and any stop is judged on Tuesday's bar. The account is saved.
- **Wednesday, load late:** no file for Tuesday at 09:00. No decision, one alert. Tuesday's orders still settle on Tuesday's bar when the file arrives.
- **Turnip restarts overnight:** the runner starts the container again from the saved account.

So it wakes in the morning, not at night: the data is final at night, and the orders are for the open.

## Which broker

| | LEAN's own paper broker (chosen) | Alpaca paper account |
|---|---|---|
| Accounts | No limit | Three per login, by an Alpaca employee's [forum answer](https://forum.alpaca.markets/t/feature-request-more-paper-trading-accounts/18125) |
| After a restart | Cash and holdings are given back from our saved file; LEAN has settings for both | Kept by Alpaca |
| Dividends | Added from the session's file | [Not paid](https://docs.alpaca.markets/us/docs/paper-trading) |
| Fills | Our fill rules, the same as a backtest's | Alpaca's simulation against the national best quote, with random partial fills |
| Tests the order path live trading will use | No | Mostly |
| Left to build | The saved account, dividends and splits, the fills, and stop and sell | Nothing for the broker; a key only the owner can create |

**What this gives up.** Refused orders, partial fills and slow cancels at a real broker are not exercised. So before real money, a strategy also runs on an Alpaca paper account. The live record sets how long. The Alpaca connector stays for that.

## Where fills come from

| | The day's official bar, in the evening (proposed) | Alpaca's live prices, during the day |
|---|---|---|
| Price of a fill at the open or close | The official one, from ClickHouse | On the free plan, IEX's, a few percent of trading |
| Stops and limits | Judged on the day's high and low, as in a backtest | Judged as prices arrive |
| Number of tickers | No limit | 30 on the free plan, shared by all strategies. The first two strategies can hold 13 between them; adding `buffett-quality-value-20-broad` makes 33 |
| Number of containers | No limit | Alpaca allows most users [one stream at a time](https://docs.alpaca.markets/us/docs/streaming-market-data), and a second is refused, even with the same key. One more container would hold the stream and pass prices on. We would write it: the only ready image found was last updated almost six years ago |
| Container down during the day | Nothing is lost | Its fills are missed |
| Seen in Studio | Fills that evening | Fills during the day |
| Left to build | Settling an order on its own session's bar, and running LEAN with no live stream | The price container, and a refusal when the tickers run out |
| Cost | $0 | $99 a month past 30 tickers |

Both need the saved account, dividends and splits from the file, and LEAN's paper order handler in place of the broker one the runner sets today.

**Recommendation:** the official bar. Every decision is made before the open or at 15:45, so no rule reads a price in between, and the fill is more accurate than IEX's. Live prices are worth adding only to watch fills during the day. They could be added later without changing a decision.

## Live sources for volume and the VIX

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
- **Paper fills aren't live fills.** They use the stated costs, and assume the full size fills at the official price. An order the size of a stock's opening auction would not.
- **Not proven: settling after the close.** LEAN's live engine must accept a fill while the market is closed, dated to the session it belongs to. It must also run with no live price stream. Read from code, both look possible. Today they fail: the runner sets the handler for a real broker, LEAN's default live feed raises an error, and the algorithm takes its bars only from that feed. Step 1 proves the change before anything else is built.

## Records this changes

| Record | Change |
|---|---|
| [0099](0099-live-session-inputs.md) rules 1, 2 and 4 | The session file holds the price bars, so a new ticker's bar no longer comes from LEAN's history. Held tickers come from the saved account |
| [0028](0028-resting-session-orders.md) rule 4 | It covers paper as well. Today the live path skips the rule for a stop on its entry day |
| 0098 rule 5 | A stop already reached by 15:45 counts as hit |
| 0099 rule 5 | Cash and account type are stated at the start, and the brokerage is LEAN's paper broker |
| [0012](0012-strategy-state.md) | On paper the saved account is authoritative, since no outside broker holds one |
| [0098](0098-live-decisions-at-the-close.md) rule 3 | Nothing for rule 5. If the owner accepts rule 6: `stand_in_source` gains `alpaca_sip`, and volume leaves the `none` list once its measurement is recorded. The VIX leaves it only when its source is named |
| 0098 rule 7 and Consequences | Its measurements on an Alpaca paper account (order cutoff, cancel times, close fills) move to before real money. The build-time measurement stays before paper |
| [0101](0101-decision-timeline.md) rule 3 | Its list of backtest-to-paper differences: fills settle in the evening |
| 0100 rule 2 | The maximum of 2 becomes a measured number, with a memory limit per container |
| 0100 rules 4 and 5 | No broker keys for paper before the open. The clock check uses a time source that needs no account; the 15:45 price uses the data updater's Alpaca key |
| [0103](0103-served-deployment-states-and-checks.md) | A deployment holds a slot but no shared paper account |

## Consequences

- **Order of work, each its own issue, none before acceptance:**
  1. Rules 2 to 4, proved in the real LEAN image over several days, with a restart in the middle. #1545's fix comes first, because paper uses the same fill rules.
  2. 0149's gate change, then a first start. It needs no key and no account. *Proposed order:*
     - **First, `research-964-growth-breakout-at-open`.** It already decides before the open and needs no edit.
     - **Second, `leader_breakout_four_rule_draft`, once the backtests started on 2026-12-27 are finished and compared.** If they don't support it, another strategy takes this place. Today it decides at the close, so it needs a saved copy that decides before the open. Every order it sends is for the next session, and it reads the same completed day either way.
     - **Neither needs step 3 or the paid feed.** Both would start in cash: both buy only after the same market score has been at least 0.5 for three sessions, and it was 0.37 on 2026-12-24 (last at 0.5 on 2026-11-04). The run is still useful, because it tests the files, the wake-up and the decision, but no order.
  3. #819 as 0098 describes it (rule 5). Its two measurements, the two-minute rebuild and the volume estimate, can come first.
  4. #1523, so an alert reaches a person. It can be built beside #819.

  Memory (rule 9) is measured during the first five sessions of step 2. More strategies start after that.
- **What #819 depends on.** Step 2 comes first: 0098 waits for [#883](https://github.com/SigmaRail/sigmarail/issues/883), which is done when a paper deployment makes its first decision. Nothing in it depends on #1523 or the memory limit.
- Tests, on synthetic data: a held ticker's decision bar is ClickHouse's; a new ticker's first order is accepted, also days after the start; a split and a dividend after the start are applied; an order settles once, at the official price of its own session; a stop and a closing sale on the same day sell the shares once; a restart before, during and after a settlement, also days later, gives the same account; a missing file skips the day and settles later; the same decisions and bars in a backtest give the same fills.

## Open questions for the owner

1. Should paper fills settle each evening on the day's official bar (rule 3), or come from Alpaca's live prices during the day, through a shared price container?
2. Should trading at the close plan on Alpaca's paid feed, $99 a month, for today's volume (rule 6)? Without it, a strategy that reads today's volume stays refused at the close. This can wait until #819 is built.
