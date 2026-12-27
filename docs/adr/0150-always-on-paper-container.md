# 0150. A strategy's nightly paper run is one LEAN container that stays up, decides on ClickHouse data and trades an Alpaca paper account

- **Status:** Proposed
- **Date:** 2026-12-27
- **Context doc:** [contracts.md](../architecture/contracts.md), "Run settings, costs and input capture" and "Timing, price basis, stops and order types"; `src/sigmarail_lab/live/` (`paper_runner.py`, `engine.py`), `src/sigmarail_lab/v3/lean_algorithm.py`. Builds on [0012](0012-strategy-state.md), [0098](0098-live-decisions-at-the-close.md), [0099](0099-live-session-inputs.md) and [0100](0100-paper-deployment-hosting.md). Who may start one is [0149](0149-paper-without-sign-off.md).
- **Need:** the owner, on a voice call of 2026-12-26 (speech-recognized, no link): "I think we would rely on lean as much as possible for this." "I think I just want the lean container running. It wakes, it's doing its own thing every night. It just uses Alpaca to get the data that it needs, and ClickHouse is available". On 2026-12-27 (typed): "Part of getting to live trading before the end of the day is being able to get the latest price before the close so we can submit the buy at close, in live trading that needs to come from alpaca, on a backtest on past dates that needs to come from clickhouse"; then, asked to be checked: whether LEAN already supports this. Offered last night's fields with today's price, or every field recomputed at 15:45, the owner chose: "Recompute every field". Also #33 M3, paper trading.
- **Cost:** no new table. The container, its supervisor and its files exist. New: the price bars in the session file and a fresh daily read in the LEAN fork (rule 3), the nightly price comparison (one small file per session), the paper report's return, dividends and benchmark (rule 7), and a memory measurement. Trading at the close costs what 0098 states: the stand-in producer and its scratch-database run (rule 4). Rule 5 would add a paid feed, $99 a month. Nothing is bought by accepting this record.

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
2. **The broker is an Alpaca paper account,** one per strategy. *This is the owner's choice; see the comparison below.*
3. **Before the open, ClickHouse decides and Alpaca trades.** This rule covers only strategies with `decide: before_open`:
   - Everything a decision reads is from ClickHouse, for the same completed session, in one file. The session's file gains the raw price bar of every ticker in it, held ones included, beside the fields. A ticker without a bar has no price ([0042](0042-unpriced-symbols.md)). The engine asks LEAN's history for no decision price.
   - Before it decides, the algorithm sets each ticker's LEAN price to that close, adjusted for a split effective since. LEAN's account value and order checks then use it.
   - The LEAN fork's ClickHouse provider reads fresh data each day, so LEAN applies later splits.
   - Alpaca supplies fills, cash, positions, open orders and the clock. Its live stream stays on for LEAN's own use, and no decision reads it.
   - Each night the runner compares ClickHouse's close with Alpaca's full-market close for each held or ordered ticker, and records both. A gap above a limit stated at the start is an alert, not a stop.
4. **At the close, [0098](0098-live-decisions-at-the-close.md) is built as accepted: every field that moves with the session is recomputed at 15:45** (the owner, 2026-12-27: "Recompute every field"). Facts that don't move, such as fundamentals, keep their latest value, as 0098 says.
   - **Kept from LEAN, not built again:** the wake before the close, early closes, the market-on-close order with its latest sending time as a setting, the current price of held stocks, and the data source switched by configuration.
   - **Ours to build:** one call for many tickers' prices up to 15:45, a provisional row for today, and the rerun of the fields' SQL over it in a scratch database. LEAN has none of these.
   - **Live and paper** read Alpaca's price at 15:45. **A backtest** reads the day's close from ClickHouse, as 0098 rule 3 says.
5. **Today's volume gets a live source; the VIX waits for one answer.** *An option for the owner: it costs money. Until it is accepted and measured, 0098 stands and refuses both.*
   - **Volume.** `stand_in_source` gains a second value, `alpaca_sip`: Alpaca's real-time feed from every US exchange. The same feed supplies today's price, high and low, so they stop depending on IEX's few percent of trading.
   - **Volume to 15:45 isn't the day's volume,** so the provisional row holds an estimate: volume to 15:45, divided by the share of its day that this ticker usually trades by 15:45. The share is the ticker's median over its last 20 sessions before today, from Alpaca's consolidated five-minute bars, which the nightly load already stores. Early closes and sessions whose load didn't finish don't count. A ticker with fewer than 20 such sessions in the last 30, or a share below a stated minimum, has no volume that day. Every field that reads volume is then recomputed by its own SQL.
   - **Its known weak spot** is a day with a large closing auction. The auction is about 9% of a normal day's volume and about 20% on index-rebalance and option-expiry days ([BMLL, 2024](https://www.bmlltech.com/news/market-insight/into-the-close-unpacking-u-s-closing-auction-dynamics-and-the-impact-of-the-russell-reconstitution)). By arithmetic, the estimate is then about 12% low. In a 20-day average that is about 0.6%; a rule on today's volume alone takes all of it.
   - **It is measured before it is used,** on Alpaca's five-minute bars from 2016: the estimate's median and 90th-percentile error by dollar volume, on ordinary and on expiry or rebalance days, and how often a volume rule changes its answer. The owner sets the pass limit before the result is seen. Stored bars can include trades reported late, so live pulls at 15:45 are compared as well. The fields leave `none` in an amendment that states those numbers. *Not measured yet: ClickHouse didn't answer a small sample query within 60 seconds on 2026-12-27.*
   - **The VIX** is the last published value at or before 15:45. If none was published in the five minutes before, only the fields built on it are unknown; the rest of the market row stands. That needs [#720](https://github.com/SigmaRail/sigmarail/issues/720) first: today's SQL turns a missing VIX into a neutral 0.5 in `s_vix` and into calm in `s_risk_off`.
6. **A late load skips the day.** If the file isn't there at 09:00 ET, there is no decision, and an alert names the date. At the close, late stand-in rows do the same (0098 rule 6). Resting orders and stops keep working at the broker. The run never decides on older data and never makes up a missed day. This is 0099 rule 3, unchanged.
7. **Dividends are added in the report.** [Alpaca's paper accounts don't pay them](https://docs.alpaca.markets/us/docs/paper-trading), and LEAN live leaves them to the broker. So a paper run's `total_return` excludes them. The report says so, and shows the return with them beside it, from ClickHouse's corporate actions and the shares held. The benchmark comparison uses the return with dividends, and the benchmark's closes come from ClickHouse. The account and sizing don't change.
8. **One container per strategy, two at most** (0100), until a container's peak memory is measured over its first five sessions. 0100 says a container has a backtest's memory limit, but the code sets none. After the measurement each gets one, and the maximum is set from it, in an amendment here.
9. **What is recorded:** at the start, the strategy's content hash, start session, benchmark, costs, price-gap limit, code and image. Each session, the data date, the file and its hash, the decision, orders and fills. Nothing is rewritten. If a table is loaded again later, that is an alert, the record stands, and using the corrected data means a new paper run (0099 rule 2).

## Example: `research-964-growth-breakout-at-open`

- **Monday, 20:00 ET:** the nightly load runs. When it finishes, the runner saves Monday's fields and price bars for this strategy.
- **Tuesday, 09:00:** the container wakes, reads the file, decides, and sends market-on-open orders to Alpaca.
- **Tuesday, 09:30:** Alpaca fills them. The container places the stops, saves its state and waits.
- **Wednesday, load late:** no file for Tuesday at 09:00. No decision, one alert, and the stops keep working.
- **Turnip restarts overnight:** the runner starts the container again. It reads positions and stops from Alpaca and the strategy's state from the object store.

So it wakes in the morning, not at night: the data is final at night, and the orders are for the open.

## Which broker

| | Alpaca paper account (proposed) | LEAN's own paper broker |
|---|---|---|
| Cash and positions after a restart | Kept by Alpaca | Lost, unless we save them and pass them back in at each start |
| Open orders and stops after a restart | Kept, and they work while Turnip is off | Lost, and nothing fills while it is off. We would build saving and replacing them |
| Fills | Alpaca's simulation, against the [national best quote](https://docs.alpaca.markets/us/docs/paper-trading), with random partial fills and no fees | LEAN's fill models on the live stream, so on the free plan IEX prices for 30 tickers |
| Dividends | Not paid (rule 7) | Paid by LEAN |
| Limits | Three paper accounts per owner, by an Alpaca employee's [forum answer](https://forum.alpaca.markets/t/feature-request-more-paper-trading-accounts/18125) | None |
| Left to build | Nothing for the broker itself; it needs a key file only the owner can create. Rule 3 is needed either way | The launch path, the saved state, and the stops |

The owner asked why an Alpaca account is needed at all. The live stream needs an Alpaca key either way, and the account is what keeps positions and stops safe through a restart. LEAN's broker avoids one account and costs us a small order-keeping system of our own.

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

The owner asked to rely on LEAN, and the runner is mostly built. It exercises the real path: orders, partial fills, stops and restarts, which a replay never touches.

Rejected:
- **A nightly rerun of a backtest over saved inputs** (this pull request's first design). It has real advantages: it can run at-the-close strategies now, needs no broker, holds memory only while it runs, and isn't limited to three accounts. But it is a new system, its fills are a model's, and saved prices would be needed to stop old fills changing. The container is still the better choice: most of it is built, and it tests what live trading will use. The rerun is worth reopening only if at-the-close paper stays unbuilt or many strategies must run at once.
- **Decide on Alpaca's prices before the open.** The day is complete by then, so ClickHouse has its close. The fields are computed from ClickHouse's prices. An Alpaca close against a ClickHouse moving average can cross on a data difference alone, and the backtest reads ClickHouse.
- **Last night's fields with today's price** (an earlier version of this pull request: a third decision time, `before_close`). It needs no scratch database, and volume and the VIX would be last night's. But a stock that qualifies only on today's prices is seen a day late, the document gains a timing the backtest must learn, and five accepted records assume one data date per decision. The owner chose to recompute every field.
- **Compute the fields with LEAN's indicators.** Averages and ranges could be; ranks, breadth and value scores couldn't. Every field that could would then have two definitions.
- **One container for several strategies.** LEAN runs one algorithm per process. Sharing would mix cash, state and failures, to save an amount of memory nobody has measured.

## Limits and risks

- **Strategies that trade at the close can't use it until [#819](https://github.com/SigmaRail/sigmarail/issues/819) is built** (rule 4).
- **What each saved strategy needs,** from five read on 2026-12-27:

  | Strategy | 0098, free feed | With rule 5 |
  |---|---|---|
  | `retirement_stage_spym_sso_draft` (2 funds) | Runs | Runs |
  | `buffett-quality-value-20-broad` (60 rows) | No refused field found | The same, on better prices |
  | `buffett-quality-value-50-large-risk-switch` (60 rows) | Refused: its risk switch is built on the VIX | Runs only if a live VIX source is found |
  | `trend-template-breakout-at-close-838` (50 rows) | Refused: its dollar-volume floor includes today. Reading the floor a day back with `lag` fixes it, for free | Runs unchanged |
  | `leader_breakout_four_rule_draft` | Refused: its volume averages include today. But every order it sends is for the next session, so deciding before the open should place nearly the same ones. A backtest of both would confirm it | Runs unchanged |

- **The two sides still differ.** Live decides on a 15:45 price and, with rule 5, an estimated volume; a backtest reads the day's final values. 0098 rule 7's nightly comparison measures the gap for every field a decision read, and it covers volume too.
- **Memory is unmeasured.** Docker on Turnip had 7.75 GiB when a one-year backtest was killed for memory ([#447](https://github.com/SigmaRail/sigmarail/issues/447)). A container that is up all day shares that with backtests and the rest of the stack.
- **A dead Turnip is silent.** Until #1523 is built, nobody is told that a morning had no decision.
- **The nightly load is suspended while a staging fix is in development** ([0133](0133-work-folder-staging-channel.md)). Each of those nights is a skipped day.
- **Paper fills aren't live fills.** Alpaca's simulation has no slippage from size or delay. The stated costs stay in the report beside them.
- **Not checked:** how Alpaca treats two containers streaming at once, and its handling of a replaced order's client id. Both wait for a first paper run.

## Records this changes

| Record | Change |
|---|---|
| [0099](0099-live-session-inputs.md) rules 1, 2 and 4 | The session file holds the price bars, so a new ticker's bar no longer comes from LEAN's history |
| [0098](0098-live-decisions-at-the-close.md) rule 3 | Nothing for rule 4. If the owner accepts rule 5: `stand_in_source` gains `alpaca_sip`, and volume leaves the `none` list once its measurement is recorded. The VIX leaves it only when its source is named |
| [0089](0089-report-metrics.md) rule 1 | For a paper run, `total_return` excludes dividends. This redefinition needs the owner's yes (its rule 5) |
| [0101](0101-decision-timeline.md) rule 3 | Its list of backtest-to-paper differences gains unpaid dividends, in the pull request that builds rule 7 |
| 0100 rule 2 | The maximum of 2 becomes a measured number, with a memory limit per container |

## Consequences

- **Order of work, each its own issue, none before acceptance:**
  1. Rule 3, proved in the real LEAN image over several days without a restart.
  2. 0149's gate change, then the owner's paper key and a first start. *Proposed order:*
     - **First, `research-964-growth-breakout-at-open`.** It already decides before the open and needs no edit.
     - **Second, `leader_breakout_four_rule_draft`.** It has never been backtested. Today it decides at the close, so it needs a saved copy that decides before the open. Every order it sends is for the next session, and it reads the same completed day either way.
     - **Neither needs step 3 or the paid feed.** Both would start in cash: both buy only after the same market score has been at least 0.5 for three sessions, and it was 0.37 on 2026-12-24 (last at 0.5 on 2026-11-04). The run is still useful, because it tests the files, the wake-up and the decision, but no order.
  3. #819 as 0098 describes it (rule 4). Its two measurements, the two-minute rebuild and the volume estimate, need no paper account, so they can come first.
  4. #1523, so an alert reaches a person. It can be built beside #819.
  5. Rule 7, dividends in the report.

  Memory (rule 8) is measured during the first five sessions of step 2.
- **What #819 depends on.** Step 2 comes first: 0098 waits for [#883](https://github.com/SigmaRail/sigmarail/issues/883), which is done when a paper deployment makes its first decision. It also needs measurements on an Alpaca paper account before its refusal lifts, so choosing LEAN's own broker (rule 2) would mean amending 0098. Nothing in it depends on #1523, dividends or the memory limit.
- Tests, on synthetic data: a held ticker's decision bar is ClickHouse's when the stream says otherwise; a new ticker's first order is accepted, also days after the start; a split after the start is applied; 31 tickers all have bars; a restart overnight changes no decision; a missing file skips the day; a close that differs past the limit alerts and changes no order.

## Open questions for the owner

1. Should trading at the close plan on Alpaca's paid feed, $99 a month, for today's volume (rule 5)? Without it, a strategy that reads today's volume stays refused at the close.
2. Should paper trades go through an Alpaca paper account (rule 2), or LEAN's own paper broker?
