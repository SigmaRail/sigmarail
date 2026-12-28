# 0154. The data updater refreshes five-minute bars, and the tables built from them, through the trading day

- **Status:** Proposed
- **Date:** 2026-12-27
- **Context doc:** [INTRADAY_BARS.md](../INTRADAY_BARS.md). Adds a daytime schedule to [0133](0133-work-folder-staging-channel.md)'s nightly container. Needs [0152](0152-one-joined-five-minute-dataset.md).
- **Need:** owner, 2026-12-27: "Syncing it periodically through the trading day, more often than the current nightly sync." Owner, 2026-12-28: "we want to support shorter periods interaday for refresh, that includes testing at 5 minutes, 15 minutes and so on so that we can ensure the PR can create a stable intraday flow. That would include populating derivative tables as well."
- **Cost:** no fee. About 70 short runs a day on the workstation at 5 minutes. Requests are measured; database writes, memory and the build of the derived tables are not, and rule 8 measures them before this merges.

## Decision

1. **When.** The interval is a setting: 5, 10, 15, 30 or 60 minutes. The daytime schedule doesn't start without one, and rule 8's tests choose the value used. On trading days, New York time, the first run is at 09:51, when the first regular bar can be read; runs then follow at the interval, one minute after a five-minute mark. Nothing runs from 30 minutes before the close until the close, unless the tests show a run doesn't slow a decision at the close. At every interval, one extra run 26 minutes after the close is the last. An early close moves these times with it.
2. **How fresh.** Alpaca's free plan serves consolidated bars only [15 minutes late](https://docs.alpaca.markets/docs/market-data-faq), and the loader waits 16. When a run starts, its newest bar ended 16 minutes ago. Just before the next run that is 21 minutes at a 5-minute interval, 31 at 15 and 46 at 30, plus the time a run takes. It is longer across the pause at the close. Bars after the last run wait for the nightly run.
3. **Where.** The `data-updater` container, built from `main`, gets this second schedule. A run takes the nightly job's lock, and skips if another job holds it. Today `scripts/data-dev.sh` checks for other jobs only when it starts and doesn't take that lock, so the build makes its jobs take it too. The nightly run will also wait for the lock instead of exiting; today it would skip the night without an error. Otherwise a daytime run could overlap the Lead's job. Stopping the container stops both schedules. It also takes the populate's lock before it builds (0068 rule 7). One writer at a time stays the rule (0133).
4. **What a run does.** It is one job with one result:
   - **Read** only the bars since the last finished run, plus a short overlap, because a late trade can change a recent bar. The tests set the overlap. The start point is the last bar of the last finished run, kept in the load log, never the clock. A progress entry can't be read as a completed session.
   - **The day's first run** has no earlier run to start from, so it reads from 04:00.
   - **Build** today's rows of every table made from the bars, in order, for the securities that got bars: `price_5m`, then `price_65m`. A 65-minute bar that is still open is rebuilt from the bars so far. A table added later joins this step. These rows are a preview outside the lineage: the run records no fingerprint and no `build_state`, so the nightly populate still finds the piece stale and builds it whole (0068).
   - **Finish** only when every table has the new bars. If a step fails, the next run repeats it from the same start point. Running it twice gives the same rows.
   - Today's rows stay `provisional`. The daily facts of [0153](0153-reading-five-minute-bars.md) stay unknown while a session is provisional (its rule 6), so only the nightly run can write them. If the daily prices are late, a complete session stays provisional until they arrive. Tables made from the daily vendor's prices aren't part of this refresh.
   - **The nightly run** fetches the whole session again, which picks up late corrections, then logs it as complete and builds the final rows once the daily prices are in. The last bar can be fetched from 20:16, so the nightly bar step waits until then; today an earlier start leaves the session to the next night. If it still isn't complete by morning, its facts are unknown for that decision (0153 rule 6).
5. **Request budget.** The free plan allows [200 historical requests a minute](https://docs.alpaca.markets/docs/about-market-data-api). [Measured on 2026-12-28](https://github.com/SigmaRail/sigmarail/issues/1188#issuecomment-8155973081) for 11,648 symbols, mid-morning: 3 requests for 5 minutes of bars, 6 for 10 and 14 for 30, against about 230 for a whole session. This needs up to 4,000 symbols in a request; the loader's limit today is 500. The sync holds itself to 100 a minute, leaving the rest for paper trading if both use one Alpaca account.
6. **Failure.** The next run starts from the last complete bar, so it closes the gap. Two runs in a row that fail or are skipped raise an alert. A symbol Alpaca refuses is counted and listed; today the loader drops it without a word. The nightly run retries the last 7 days, and does so even when the daily price load fails; today that failure stops it before the bars. After a longer stop, the Lead loads the missing sessions by hand. Nothing is filled in: readiness shows the latest bar's time.
7. **Decisions don't use these bars.** At 15:45 the newest bar a direct read of the free plan could return ended at about 15:25. The synced tables are older still, because of the pause before the close: 15:10 at a 5-minute interval, 15:05 at 10, 15 or 30, and 14:35 at 60. A decision before the open reads the completed session from ClickHouse. A decision at the close reads the live 15:45 price ([0098](0098-live-decisions-at-the-close.md)), and paper fills use live prices too ([0150](0150-always-on-paper-container.md)). On the free plan that price is current but comes from one exchange, for the symbols a strategy needs, and goes into the run's own record. The sync covers the whole market and is late. Neither can replace the other.
8. **Tested before it merges.** The code, the tables and these tests are in the same pull request as this record.
   - **Replay, on a test ClickHouse, in CI.** Stored responses for one small synthetic session are played through a simulated clock at 5, 10, 15, 30 and 60 minutes, and once as a single full read. `price_5m` and `price_65m` must equal expected rows written by hand, not only each other. After the nightly run is played too, every interval must end with the same final rows and none provisional.
   - **Faults played in the replay:** a run killed during the read, during a table's write and between the two tables; the scheduler restarted mid-session; a refused request and a refused symbol; a bar changed inside the overlap, and one changed before it, which only the nightly run corrects; a symbol that first trades mid-session, with and without a `ticker_identity` row, which must be listed when it can't be matched; a daytime run meeting the nightly job, a Lead's job or a populate, and the nightly job waiting for a daytime run; a failed daily load; an early close, a holiday and both clock changes.
   - **Live, on staging from the work folder (0133).** The development container has no scheduler, so the Lead starts one command that runs a single session at a given interval and ends with it. The updater's schedule will start that same command. After 20:16 the Lead runs the full read by hand. At least one full session each at 5, 15 and 30 minutes, one 5-minute session beside a backtest, and one without the pause before the close. While paper trading isn't running, `scripts/measure-minute-bars.py` stands in for its price requests and reports how long after each minute its bar appears. Each run records its requests, read, write and build times, peak memory, the newest bar's age and ClickHouse's active parts.
   - **An interval passes** when all of these hold:
     - every bar in the evening's full read that ended by the end of the last run's read was already in the tables with the same values. Every difference is listed, since Alpaca doesn't say when it published a bar, and more than 0.1% of those bars is a failure until it is explained;
     - a copy of both tables taken before the full read matches a rebuild from it over the same hours, apart from the listed bars;
     - the slowest run takes under half the interval, and no run is skipped because the one before it is still going;
     - active parts are back to the morning's level by the next morning;
     - the backtest beside it takes no more than 10% longer than the same backtest alone, and the 95th percentile of the delay that script reports is less than a second above a session without the sync.
   - **The shortest interval that passes is used.** It runs three sessions in a row in the work folder with nobody stepping in, and then this merges. The updater's schedule is switched on after that, and its first session is watched. If 5 minutes fails, the record gives the reason and the next interval is used. The 0.1%, 10% and one second are starting values; a change to one is written here with its reason.

## What loads the bars today

| Item | Where and when | State on 2026-12-27 |
|---|---|---|
| `sigmarail-load-intraday` (`intraday_bars.py`) | the one loader in use, for both vendors | working |
| Last step of `scripts/daily-update.sh` | `data-updater`, weekdays from 20:00; Alpaca, last 7 days; a failure only warns | **stopped with its container, so nothing loads bars automatically** |
| `scripts/data-dev.sh` | `data-dev`, run by the Lead by hand | how recent sessions were loaded |
| `sigmarail-load-alpaca` (`alpaca_bars.py`) | older loader, by hand, into its own table | left over; the loader in use imports its helpers |

## Proposed cleanup. Nothing here is approved for removal

| Item | Proposal | Why | First |
|---|---|---|---|
| `intraday_bars.py`, `ext_price_5m`, its load log, `ext_alpaca_market_calendar` | keep | in use | — |
| Nightly bar step | keep, as the completing run | closes each session | build `price_5m` after it |
| Shared helpers in `alpaca_bars.py` | move to a small Alpaca client module | the loader in use needs them | — |
| `sigmarail-load-alpaca`, `sigmarail-alpaca-schema`, their tests, `docs/ALPACA_INTRADAY.md` | remove | second path to the same data | helpers and calendar schema moved |
| Tables `alpaca_price` (2.65 million rows), `alpaca_market_calendar` (5 rows), view `alpaca_price_65m` | remove | no code outside the old loader and its tests reads them | confirm that `ext_price_5m` has the same bars. Names confirmed on staging, 2026-12-27; the code now creates `ext_alpaca_…` |
| MarketParquet bars from 2016-01-04 on | owner decides | `price_5m` never reads them | a kept copy, and a check of Alpaca reloads: the loader uses their symbols to choose what to ask for, until it asks by `ticker_identity` (0152, rule 3), and 0152's comparison needs both vendors |

## Why

Reading only new bars makes a short interval cheap: 3 requests, where reading the session again took about 230. What limits the interval is now the database writes, the build of the derived tables and the workstation's memory, and those must be measured, not assumed. Building the derived tables in the same job means a reader never sees new five-minute bars beside old 65-minute ones once a run has finished. The paid plan ($99 a month) removes the 15-minute delay; it isn't accepted, and nothing here needs it.

## Consequences

- The loader needs a start time and larger requests: today it reads an unfinished session again from 04:00, 200 symbols at a time.
- Many small writes leave repeats in `ext_price_5m` until ClickHouse merges them; builds already read it deduplicated (0152 rule 1).
- The live tests write to staging, so this pull request must be the work folder's branch while they run, and the Lead runs them.
- The daytime schedule stays off while the container is stopped, and until rule 8 has passed.
