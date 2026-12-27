# 0150. A strategy's nightly paper run is one LEAN container that stays up, decides on ClickHouse data and trades an Alpaca paper account

- **Status:** Proposed
- **Date:** 2026-12-27
- **Context doc:** [contracts.md](../architecture/contracts.md), "Run settings, costs and input capture" and "Timing, price basis, stops and order types"; `src/sigmarail_lab/live/` (`paper_runner.py`, `engine.py`), `src/sigmarail_lab/v3/lean_algorithm.py`. Builds on [0012](0012-strategy-state.md), [0098](0098-live-decisions-at-the-close.md), [0099](0099-live-session-inputs.md) and [0100](0100-paper-deployment-hosting.md). Who may start one is [0149](0149-paper-without-sign-off.md).
- **Need:** the owner, on a voice call of 2026-12-26 (speech-recognized, no link): "I think we would rely on lean as much as possible for this." "I think I just want the lean container running. It wakes, it's doing its own thing every night. It just uses Alpaca to get the data that it needs, and ClickHouse is available". On 2026-12-27 (typed): "Part of getting to live trading before the end of the day is being able to get the latest price before the close so we can submit the buy at close, in live trading that needs to come from alpaca, on a backtest on past dates that needs to come from clickhouse"; then, asked to be checked: whether LEAN already supports this. Also #33 M3, paper trading.
- **Cost:** no new table. The container, its supervisor and its files exist. New: the price bars in the session file and a fresh daily read in the LEAN fork (rule 3), the nightly price comparison (one small file per session), the paper report's return, dividends and benchmark (rule 6), rule 4's new timing choice, price call and backtest price (one column in the capture), and a memory measurement. No populate time, no paid data.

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
| Prices for many tickers at once | No. The live feed is one stream: consolidated if paid for, else IEX, at most 30 tickers. A history request is one call per ticker, and on the free plan stops 15 minutes ago | Missing. Alpaca's client library has a many-ticker snapshot call (`ListSnapshotsAsync`); the brokerage doesn't use it |
| Our five-minute bars in a backtest | No. LEAN has no five-minute resolution, and our ClickHouse provider serves only daily bars | Missing |
| SigmaRail's own fields with today's price: RS rank, breadth, stage, value scores | No | 0098 designs it: rerun their SQL at 15:45 |

## Decision

1. **Reuse the paper runner.** One LEAN container per strategy stays up and wakes itself for each session. No second runner and no nightly backtest.
2. **The broker is an Alpaca paper account,** one per strategy. *This is the owner's choice; see the comparison below.*
3. **Before the open, ClickHouse decides and Alpaca trades.** This rule covers only strategies with `decide: before_open`:
   - Everything a decision reads is from ClickHouse, for the same completed session, in one file. The session's file gains the raw price bar of every ticker in it, held ones included, beside the fields. A ticker without a bar has no price ([0042](0042-unpriced-symbols.md)). The engine asks LEAN's history for no decision price.
   - Before it decides, the algorithm sets each ticker's LEAN price to that close, adjusted for a split effective since. LEAN's account value and order checks then use it.
   - The LEAN fork's ClickHouse provider reads fresh data each day, so LEAN applies later splits.
   - Alpaca supplies fills, cash, positions, open orders and the clock. Its live stream stays on for LEAN's own use, and no decision reads it.
   - Each night the runner compares ClickHouse's close with Alpaca's full-market close for each held or ordered ticker, and records both. A gap above a limit stated at the start is an alert, not a stop.
4. **At the close, LEAN supplies today's price and last night's load supplies the fields.** *Proposed; it changes accepted record [0098](0098-live-decisions-at-the-close.md), so it needs the owner.*
   - A strategy can choose a third decision time, `before_close`. Its `row` and `mkt` fields are the ones loaded last night, including volume, ranks and the VIX. Today's price is a field of its own, with its own known or unknown fact: a ticker with no trade today has no price, never yesterday's. On a split day last night's prices are rescaled before the two are compared. Nothing is mixed silently, because the document says which it reads.
   - **Live and paper:** the price is Alpaca's at 15:45 ET, through LEAN. The order is LEAN's market-on-close order.
   - **Backtest:** the price is ClickHouse's 15:45 price from the five-minute bars, and the order fills at ClickHouse's close. Until those bars are wired in, it is the day's close, as today. The price read is saved in the session's file.
   - **Up to 30 tickers,** LEAN's own stream is enough. For more, our copy of the Alpaca brokerage makes one snapshot call for all of them before the decision.
   - 0098's rerun of the fields' SQL at 15:45 is left out of the first build. It stays the way to serve a strategy that must rank on today's prices.
5. **A late load skips the day.** If the file isn't there at 09:00 ET, there is no decision, and an alert names the date. At the close, a missing 15:45 price does the same (0098 rule 6). Resting orders and stops keep working at the broker. The run never decides on older data and never makes up a missed day. This is 0099 rule 3, unchanged.
6. **Dividends are added in the report.** [Alpaca's paper accounts don't pay them](https://docs.alpaca.markets/us/docs/paper-trading), and LEAN live leaves them to the broker. So a paper run's `total_return` excludes them. The report says so, and shows the return with them beside it, from ClickHouse's corporate actions and the shares held. The benchmark comparison uses the return with dividends, and the benchmark's closes come from ClickHouse. The account and sizing don't change.
7. **One container per strategy, two at most** (0100), until a container's peak memory is measured over its first five sessions. 0100 says a container has a backtest's memory limit, but the code sets none. After the measurement each gets one, and the maximum is set from it, in an amendment here.
8. **What is recorded:** at the start, the strategy's content hash, start session, benchmark, costs, price-gap limit, code and image. Each session, the data date, the file and its hash, the decision, orders and fills. Nothing is rewritten. If a table is loaded again later, that is an alert, the record stands, and using the corrected data means a new paper run (0099 rule 2).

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
| Dividends | Not paid (rule 6) | Paid by LEAN |
| Limits | Three paper accounts per owner, by an Alpaca employee's [forum answer](https://forum.alpaca.markets/t/feature-request-more-paper-trading-accounts/18125) | None |
| Left to build | Nothing for the broker itself; it needs a key file only the owner can create. Rule 3 is needed either way | The launch path, the saved state, and the stops |

The owner asked why an Alpaca account is needed at all. The live stream needs an Alpaca key either way, and the account is what keeps positions and stops safe through a restart. LEAN's broker avoids one account and costs us a small order-keeping system of our own.

## Why

The owner asked to rely on LEAN, and the runner is mostly built. It exercises the real path: orders, partial fills, stops and restarts, which a replay never touches.

Rejected:
- **A nightly rerun of a backtest over saved inputs** (this pull request's first design). It has real advantages: it can run at-the-close strategies now, needs no broker, holds memory only while it runs, and isn't limited to three accounts. But it is a new system, its fills are a model's, and saved prices would be needed to stop old fills changing. The container is still the better choice: most of it is built, and it tests what live trading will use. The rerun is worth reopening only if at-the-close paper stays unbuilt or many strategies must run at once.
- **Decide on Alpaca's prices before the open.** The day is complete by then, so ClickHouse has its close. The fields are computed from ClickHouse's prices. An Alpaca close against a ClickHouse moving average can cross on a data difference alone, and the backtest reads ClickHouse.
- **Build 0098 first, as written.** It gives every field today's value, but needs a scratch database rebuilt in two minutes, a live source for every field, and refuses volume and the VIX.
- **Compute the fields with LEAN's indicators.** Averages and ranges could be; ranks, breadth and value scores couldn't. Every field that could would then have two definitions.
- **One container for several strategies.** LEAN runs one algorithm per process. Sharing would mix cash, state and failures, to save an amount of memory nobody has measured.

## Limits and risks

- **Strategies that trade at the close can't use it until rule 4 is built.** [#819](https://github.com/SigmaRail/sigmarail/issues/819) covers it, with a smaller scope.
- **Rule 4 misses what happens today outside last night's list.** A stock that qualifies only on today's prices is seen tomorrow. That is the price of not rerunning every field in two minutes.
- **What each saved strategy needs,** from five read on 2026-12-27:

  | Strategy | Under rule 4 | Under 0098 as written |
  |---|---|---|
  | `retirement_stage_spym_sso_draft` (2 funds) | Runs on LEAN's stream alone | Runs |
  | `buffett-quality-value-20-broad` (60 rows) | Runs, with the snapshot call | No refused field found |
  | `buffett-quality-value-50-large-risk-switch` (60 rows) | Runs, with the snapshot call, on last night's risk switch | Refused: the switch is built on the VIX, which has no live source |
  | `trend-template-breakout-at-close-838` (50 rows) | Runs, with the snapshot call, once its breakout rule compares today's price with last night's 90-day high | Refused: its dollar-volume floor includes today |
  | `leader_breakout_four_rule_draft` | Doesn't need it. Every order it sends is for the next session, so deciding before the open should place nearly the same ones. A backtest of both would confirm it | Refused: its volume averages include today |

- **The two sides still differ.** Live reads IEX's last trade unless the paid feed is bought; the backtest reads consolidated bars. 0098 rule 7's nightly comparison stays, for the price only.
- **Five-minute history.** ClickHouse holds MarketParquet from 2000-01-03 to 2026-11-27 and Alpaca's consolidated bars from 2016-01-04 to 2026-12-18. MarketParquet covers 67% of our stocks in September 2008 (95% of dollar volume) and 92% in 2026 ([data-sources.md](../architecture/data-sources.md)).
- **Memory is unmeasured.** Docker on Turnip had 7.75 GiB when a one-year backtest was killed for memory ([#447](https://github.com/SigmaRail/sigmarail/issues/447)). A container that is up all day shares that with backtests and the rest of the stack.
- **A dead Turnip is silent.** Until #1523 is built, nobody is told that a morning had no decision.
- **The nightly load is suspended while a staging fix is in development** ([0133](0133-work-folder-staging-channel.md)). Each of those nights is a skipped day.
- **Paper fills aren't live fills.** Alpaca's simulation has no slippage from size or delay. The stated costs stay in the report beside them.
- **Not checked:** how Alpaca treats two containers streaming at once, and its handling of a replaced order's client id. Both wait for a first paper run.

## Records this changes

| Record | Change |
|---|---|
| [0099](0099-live-session-inputs.md) rules 1, 2 and 4 | The session file holds the price bars, so a new ticker's bar no longer comes from LEAN's history |
| [0098](0098-live-decisions-at-the-close.md) rule 3 | The stand-in rows, scratch database, field classification and deploy check no longer gate trading at the close. They serve only a strategy that needs today's fields |
| 0098 rules 2, 7 and 8 | The decision needs a price at 15:45, not rows. The comparison covers the price. The live refusal lifts for `before_close` first |
| [0096](0096-decide-and-trade-at-the-close.md) rules 1 to 3 | `schedule.decide` gains `before_close`, with a field for today's price. Its order is sent at 15:47 and fills at that day's close, which the backtest's fill code must learn |
| [0015](0015-timing-price-basis-stops.md), [0033](0033-market-regime-and-drawdown-pause.md), 0042, [0043](0043-as-raw-conversion.md), [0061](0061-run-facts-and-tab-readers.md) | They assume one data date per decision. The new record says how each reads when the fields are last night's and the price is today's |
| [0089](0089-report-metrics.md) rule 1 | For a paper run, `total_return` excludes dividends. This redefinition needs the owner's yes (its rule 5) |
| [0101](0101-decision-timeline.md) rule 3 | Its list of backtest-to-paper differences gains unpaid dividends, in the pull request that builds rule 6 |
| 0100 rule 2 | The maximum of 2 becomes a measured number, with a memory limit per container |

## Consequences

- **Order of work, each its own issue, none before acceptance:**
  1. Rule 3, proved in the real LEAN image over several days without a restart.
  2. 0149's gate change, then the owner's paper key and a first start of the example.
  3. #819 in its smaller scope, rule 4. It starts with its own record, because `before_close` and today's price are new parts of the strategy document.
  4. #1523, so an alert reaches a person. It can be built beside #819.
  5. Rule 6, dividends in the report.

  Memory (rule 7) is measured during the first five sessions of step 2.
- **What #819 depends on.** Step 2 comes first: 0098 waits for [#883](https://github.com/SigmaRail/sigmarail/issues/883), which is done when a paper deployment makes its first decision. It also needs measurements on an Alpaca paper account before its refusal lifts, so choosing LEAN's own broker (rule 2) would mean amending 0098. 0098 rules 1, 4, 5 and 6 still hold: the order type, orders for later sessions, the stop beside a closing sale, and skipping when late. Nothing in it depends on #1523, dividends or the memory limit.
- Tests, on synthetic data: a held ticker's decision bar is ClickHouse's when the stream says otherwise; a new ticker's first order is accepted, also days after the start; a split after the start is applied; 31 tickers all have bars; a restart overnight changes no decision; a missing file skips the day; a close that differs past the limit alerts and changes no order.

## Open questions for the owner

1. Should trading at the close use last night's fields with today's price (rule 4), instead of recomputing every field at 15:45?
2. Should paper trades go through an Alpaca paper account (rule 2), or LEAN's own paper broker?
