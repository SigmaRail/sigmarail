# 0154. The data updater loads five-minute bars every 30 minutes through the trading day

- **Status:** Proposed
- **Date:** 2026-12-27
- **Context doc:** [INTRADAY_BARS.md](../INTRADAY_BARS.md). Adds a daytime schedule to [0133](0133-work-folder-staging-channel.md)'s nightly container. Needs [0152](0152-one-joined-five-minute-dataset.md).
- **Need:** owner, 2026-12-27: "Syncing it periodically through the trading day, more often than the current nightly sync", and "find out what loads the 5-minute bars today … it needs some cleanup."
- **Cost:** no table and no fee. Twelve short runs a day on the workstation; their time and memory are not measured.

## Decision

1. **When.** On trading days, New York time: 10:20, then every 30 minutes to 15:20, then 16:25. Nothing runs from 30 minutes before the close until the close. An early close moves both limits with it, and the last run is 25 minutes after the close.
2. **How fresh.** Alpaca's free plan serves consolidated bars only [15 minutes late](https://docs.alpaca.markets/docs/market-data-faq), and the loader waits 16. Each run therefore has bars up to 20 minutes old. Just before the next run they are 50 minutes old, or 85 minutes across the pause at the close. Bars after 16:05 wait for the nightly run.
3. **Where.** The `data-updater` container, built from `main`, gets this second schedule. A run takes the nightly job's lock, and skips if another job holds it. Today `scripts/data-dev.sh` checks for other jobs only when it starts and doesn't take that lock, so the build makes its jobs take it too. The nightly run will also wait for the lock instead of exiting; today it would skip the night without an error. Otherwise a daytime run could overlap the Lead's job. Stopping the container stops both schedules. One writer at a time stays the rule (0133).
4. **What a run does.** It fetches only bars finished since the last run, then rebuilds today's rows of `price_5m` and `price_65m`. They stay `provisional`. The nightly run fetches the whole session again, which picks up late corrections, then logs it as complete and builds the final rows once the daily prices are in. The last bar can be fetched from 20:16, so the nightly bar step waits until then; today an earlier start leaves the session to the next night. If it still isn't complete by morning, its facts are unknown for that decision ([0153](0153-reading-five-minute-bars.md) rule 5).
5. **Request budget.** The free plan allows [200 historical requests a minute](https://docs.alpaca.markets/docs/about-market-data-api). Reading a whole session takes about 230 requests in 70 seconds, close to that limit. The sync holds itself to 100 a minute, leaving the rest for paper trading if both use one Alpaca account.
6. **Failure.** The next run starts from the last complete bar, so it closes the gap. Two failures in a row raise an alert. The nightly run retries the last 7 days, and does so even when the daily price load fails; today that failure stops it before the bars. After a longer stop, the Lead loads the missing sessions by hand. Nothing is filled in: readiness shows the latest bar's time.
7. **Decisions don't use these bars.** At 15:45 the newest bar this schedule has loaded ended at 15:00, and the free plan's newest ends at about 15:25. A decision before the open reads the completed session from ClickHouse. A decision at the close reads the live 15:45 price ([0098](0098-live-decisions-at-the-close.md)), and paper fills use live prices too ([0150](0150-always-on-paper-container.md)). On the free plan that price is current but comes from one exchange, for the symbols a strategy needs, and goes into the run's own record. The sync covers the whole market and is late. Neither can replace the other.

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

Half-hourly runs show the day as it develops for about 12 short jobs. Running every five minutes would still be 16 minutes late. The paid plan ($99 a month) removes the delay; it isn't accepted, and nothing here needs it.

## Consequences

- The loader needs a start time: today it reads an unfinished session again from 04:00.
- The schedule stays off while the container is stopped, until the owner and Lead agree to restart it.
- Measure one run's requests, time and memory while the workstation is in normal use before turning it on.
