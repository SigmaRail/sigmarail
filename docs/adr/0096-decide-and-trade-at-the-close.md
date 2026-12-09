# 0096. Decisions run at the close and trade at the close

- **Status:** Proposed. It waits on the late-session price measurement (#816 item 1), which sets the live decision time in rule 3.
- **Date:** 2026-12-09
- **Context doc:** [0015](0015-timing-price-basis-stops.md) (timing), [0028](0028-resting-session-orders.md) (order sessions and fills), [0078](0078-entry-stop-lifetime-and-price.md) (entry stop lifetime); `src/sigmarail_lab/v3` (the decision schedule, order kinds, the daily fill model). Redefines 0015's timing paragraph, with the owner's direction quoted below as the ADR 0066 approval. Issue #816.
- **Need:** the owner's direction on #816, 2026-12-09: "decisions shouldn't run 30 minutes before the open with orders at the open. Trades should happen at a set time in the day, normally the close: the market is already open, backtests can use the stored closes, and intraday data can approximate the close live. A different time needs intraday analysis to support it." This is on the M3 path, paper trading from the same document, because it sets when live decides and trades.
- **Cost:** none stored in the warehouse. Spec timing text and order kinds, the Python runtime's decision schedule and fill model, the run record's timing field, the backend and MCP run tools, and one data-area dependency for live (rule 3). No SigmaRail/Lean change and no image bump (owner scope on #816).

## Decision

1. **One decision per session, at its close.** The decision for session D reads data through D's close; the data date is D. It replaces 0015's pre-open decision on D−1 data, which is removed.
   - The time is the platform's, not an author's choice. Stored history holds only daily closes, so any other time can't be backtested. The owner left a different time to intraday analysis, which would be its own record.
   - Entries and exits share the one time.
2. **Backtests decide on D's stored close and fill market orders at that close.** A market order is market-on-close at D (`moc`). Stated costs and slippage (0007) apply on top. The stored close stands in for the price live decides on. The gap between the two is reported, not hidden: the run report states the measured late-session gap (rule 3) as the expected difference between backtest and live.
3. **Live decides shortly before the close-order cutoff on an intraday stand-in for D's close.**
   - The decision time is T, before the exchanges' market-on-close cutoff. T is set by the measurement on #816: the latest of 15:45, 15:50 and 15:55 ET whose price is close enough to the close and whose orders still meet the cutoff.
   - Row fields are computed with the last trade at T in place of D's close. This is a data-area dependency, filed with the build.
   - If the stand-in fields aren't ready by T, the session's decisions are skipped and an alert is raised, as 0015 does for stale data today.
4. **Resting orders rest through the next session.** A `limit`, `stop` or `stop_limit` order decided at D's close is good for session D+1. It fills on D+1's bar under 0028 rule 4's fill rules, and expires at D+1's close.
   - This keeps 0028's one-session lifetime (rule 1, and 0078 rule 1), moved one session later. A buy stop at a pivot still rests through a full session.
   - `moo` is removed. Market orders trade at the close, and a resting order covers the next session.
5. **Corporate actions.** A split or dividend effective at D+1's open reaches the next decision, at D+1's close, as today's actions reach the pre-open decision.
   - A resting order placed at D for a symbol with a split effective at D+1 isn't placed. The trace records `split_next_session`, because its raw price would be wrong for the whole session it rests.
   - Market-on-close orders at D are unaffected.
6. **Stops in the decision window.**
   - In a backtest, the attached stop is judged on D's bar before the decision. A stop that D's low reached has filled, and the decision sees the position as sold.
   - Live, a sale that closes the position goes out only after the stop's cancel is confirmed (0028 rule 6, #814). The position has no stop from the confirmed cancel to the close, which is minutes; this is stated. If the stop fills first, the sale is dropped.
7. **Runs name their timing.** The run record carries `timing`: `pre_open` for runs before this record and `close` after it.
   - Old runs stay as recorded and are labelled.
   - Run comparison flags runs of different timing.
   - Re-running a document under `close` gives a new run, and its document hash is unchanged.

## Why

The owner directed the change, and these rules make it explicit where it could otherwise hide look-ahead.
- Deciding on D's close in a backtest is exact for the backtest but sees a price live can't. Measuring the late-session gap, and reporting it on every run, keeps that honest.
- One platform time follows from the data: daily closes are what the history holds.
- Moving resting orders to the next session keeps their full-session lifetime, rather than leaving them the minutes before the close.

Rejected:
- **Deciding at the close on D−1 data and filling at D's close:** no look-ahead and no intraday fields, but it decides on a day-old price while trading at today's close. That is the opposite of what the owner asked.
- **An author-set decision time:** no stored data backs any time but the close.

## Consequences

- **Spec:** 0015's timing text is replaced. The order kinds lose `moo`, and market means market-on-close. Order lifetimes run through the next session. Generated documents and the LEAN subset are regenerated.
- **Runtime** (`src/sigmarail_lab/v3`): the decision schedule, `moc` fills at D's close, resting orders judged on D+1's bar, the `split_next_session` skip, and the run record's `timing`.
- **Live:** the decision at T, the stand-in row fields (data area), and the skip and alert when they're late.
- **Backend and MCP:** run tools show `timing` and flag mixed-timing comparisons.
- **Records this touches:** 0015 (superseded in its timing part), 0028 rules 1, 4 and 6 (sessions moved one later), 0078 rule 1 (an entry stop rests through D+1), and 0091 (`week_return`'s anchor reads D's week, unchanged in form). Each gets a refined-by line.
