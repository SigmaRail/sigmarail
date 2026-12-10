# 0096. A strategy can decide and trade at the close

- **Status:** Accepted (2026-12-09), by the Lead (ADR 0065 rule 8). It adds a schedule beside the existing one and removes nothing, so ADR 0066 needs no owner yes. The spec-checker re-run's fixes are folded in.
- **Date:** 2026-12-09
- **Amended:** 2026-12-09 (#816), rule 6 and the three clauses below, on the owner's answer on #816: "there are two modes, trade at the open and trade at the close: the only two a daily bar ... can backtest accurately. Keep both, so authors can choose ... Focus now: trading at the close. Later, with intraday data, more modes come: a set time of day, intraday highs or lows, or reaching a set stop or entry level ... the architecture should leave room to add them."
  - **Titles name when the trade happens.** In Spec text (0082), Studio and MCP, `before_open` is titled "Trade at the open" (decide before the open on the prior close; market orders fill at the open) and `at_close` is titled "Trade at the close" (decide on the day's close; market orders fill at that close). The stored values don't change.
  - **Both modes stay** (rule 6): `before_open` isn't removed and no saved document is migrated. New work and the served examples use "Trade at the close".
  - **`schedule.decide` is the extension point for intraday modes:** a set time of day, an intraday high or low, or reaching a set stop or entry level. Each would be a new value with its own record and data. Nothing built now may treat the schedule as two-valued: code branches on each known value, and Check refuses any value the runtime doesn't run (0080), never mapping it to one of the two. No build for this point.
  - Accepted by the Lead 2026-12-09 (ADR 0065 rule 8)
- **Amended:** 2026-12-09 (#816), rule 3, three readings settled as facts, checked against `state.py` and `runtime.py` with a lean-quant-expert:
  - **Session counts run from the fill's session.** `pos.days_held`, `pos.sessions_since_entry` and `sym.days_since_exit` count sessions from the session the fill happened in to the decision's data date. Under `before_open` that is 0 at the first decision after a fill (0058 rule 7, as built). Under `at_close`, a `market`-at-`close` fill at D's close reads 1 at D+1's decision; an order filled during D+1 (a resting `stop`, `stop_limit` or `limit`) reads 0 at D+1's decision, whose `row` is the fill day's bar. `pos.entry_date` is the fill's session. `order.days_since_reject` counts the same way from the session of the rejection: an order rejected at submission at D's close reads 1 at D+1's decision, and one rejected before D's open under `before_open` reads 0 at D's data date, as built.
  - **The breakout-day recipe** (0058 rule 7: `pos.sessions_since_entry = 0 and row.closeunadj < first_entry.pivot_raw`) matches under `at_close` only for an entry filled during a session, and an exit at `close` then fills at that same close. A `market`-at-`close` entry's breakout day is its own decision session, whose close the entry rule already read, so the author puts that check in the entry condition. 0044's add recipe (`≥ 1`) waits one full session after the fill session in both modes.
  - **`acct.week_return` under `at_close`.** The data date is inside the decision week, so the anchor (0091 rule 2, unchanged) is the previous decision's equity. It is unknown through the run's first calendar week, and at a week-opening decision it includes that session's return. 0091's first-week amendment and its holiday-Monday line hold only under `before_open`.
  - **Build:** the runtime dates entries, adds, exits and rejections by the session they happened in, not by the decision that first sees the fill, and dates a `market`-at-`close` fill at D's close (`lean_algorithm.py` does so for `moo` only); a decision skipped between the fill and the decision that first sees it must not shift the fill's session. The Spec text of the three fields (`document.py`) says "0 at the first decision after the fill", which is `before_open`'s reading, and changes to the fill-session count. No field is added, removed or redefined: the Spec text already counts from "the session the position opened in" and the session of the last full sale, and "0 at the first decision" is a gloss true under `before_open`, where every saved document runs.
  - Accepted by the Lead 2026-12-09 (ADR 0065 rule 8)
- **Amended:** 2026-12-09 (#816), Consequences, Runtime: the decision is at D's market close, not before it, because a daily bar is known only at the close; checked against the LEAN source (`AlgorithmManager`, `BacktestingBrokerage`, `EquityFillModel`) with a lean-quant-expert. Rules 1, 2 and 5 are unchanged. Filling at D's close on a decision that read D's close is the record's intent; it is optimistic against live, whose decision reads a stand-in before the cutoff (rule 7), and slippage covers the price gap but not a signal that changes in the last minutes, which #819 measures. Accepted by the Lead 2026-12-09 (ADR 0065 rule 8)
- **Refined by:** [0098](0098-live-decisions-at-the-close.md) (proposed, 2026-12-09, #819): rule 7 is decided: live decides at 15:47 on rows cut at 15:45 and sends market-on-close orders by 15:48:30.
- **Context doc:** [0015](0015-timing-price-basis-stops.md) (timing); [0080](0080-validate-refuses-what-the-runtime-cannot-run.md) rules 1–2 (what Check refuses); the document's `schedule` (`document.py`); `lean_algorithm.py` (the schedule and data date), `runtime.py` (orders, `_rescaled`); [0028](0028-resting-session-orders.md) (order sessions and fills). Issue #816.
- **Need:** the owner's direction on #816, 2026-12-09: "decisions shouldn't run 30 minutes before the open with orders at the open. Trades should happen at a set time in the day, normally the close: the market is already open, backtests can use the stored closes, and intraday data can approximate the close live. A different time needs intraday analysis to support it." It is on the M3 path, because it sets when paper trading decides and trades, and it comes before M2's rule builds that read the fill model.
- **Cost:** none stored. One schedule value with its Check and text, the backtest's close schedule and `market`-at-`close` fills, the session mapping for orders, focused tests, and the examples moved to the new schedule. Live trading at the close is a separate issue (rule 7).

## Decision

1. **`schedule.decide` gains `at_close`.** A document says when it decides:
   - `before_open` (today, 0015) decides before D's open, on data through D−1.
   - `at_close` decides at D's close, on data through D's close, so the data date is D itself.

   - The schedule is in the document and its hash, so a run's timing is always known from its document (principle 6). Runs made before this record are `before_open`.
   - `minutes` stays required for `before_open` (minutes before the open, 30 only, per 0080 rule 2). It is not given under `at_close`: backtests decide on the stored close, and live's decision time is the platform's (#819). Check refuses `minutes` under `at_close` (amending 0080 rule 2). Making it optional is a widening; existing documents are unchanged.
   - `at_close` is a daily decision at a new time, not the intraday decision that [0056](0056-v1-scope-intraday-timing-and-snaptrade.md) reserves, and [0011](0011-version-1-scope.md)'s daily cadence holds.
2. **Orders under `at_close`.** An order's session is read from the decision:
   - `market` at `close` is a market-on-close order at D's close. Check's runtime refusal list (`RUNTIME_ORDERS`, 0080 rule 1) allows it under `at_close` only; the order table already accepts it. It fills at D's stored close, with the run's costs and slippage on top (0007). Market fills aren't capped (0087 rule 1).
   - `market` at `open` is the next session's open, D+1.
   - `limit`, `stop` and `stop_limit` with session `day` rest through the next full session, D+1. They are judged on D+1's bar under 0028 rule 4 and expire at D+1's close. This keeps 0028's one-session lifetime and 0078 rule 1's, one session later.
   - `limit` at `open` or `close` stays refused (#765).
3. **Data dates.** Records written with "the data date" keep their wording, and under `at_close` the data date is the decision session. Several records name D−1 or a pre-open sequence. Under `at_close` they read as follows, and each gets a refined-by line:
   - 0042: a price is known on D, and there is one decision per data date.
   - 0050: the order reads D's close.
   - 0033: `mkt` and the regime are as of D.
   - 0058 rule 2: entry values are captured on D. Rule 7's 0 reading and its recipe are read as the amendment above says.
   - 0061 and 0084: the data date and the decision session are equal.
   - 0091: `week_return` includes the decision session's own return, so it reads 0 at a week-opening decision only under `before_open`; its first-week reading is as the amendment above says.
   - 0060 and 0022: weekly and monthly facts read periods completed through the data date. Under `at_close`, a Friday decision sees its own week as completed.
   - 0043: the raw conversion's "D−1" is the data date.
   - 0075 and 0093: sessions (`cooldown`, insight life, `set_mark`, `days_held`, `sessions_since_entry`) count the same, one per decision. An entry filled at D's close has its entry session at D, so it reads 1 at D+1's decision (amendment above).
   - 0087: next-bar fills of resting orders are judged on D+1's bar (rule 2).
4. **Corporate actions.** A split effective at D+1's open is applied as today: LEAN adjusts the position, and the runtime rescales book and resting-order prices (`_rescaled`, 0043). It reaches the decision at D+1's close. Nothing is skipped.
5. **Stops in the decision window.** In a backtest, an attached or resting stop is judged on D's bar before the decision at D's close. A stop that D's low reached has filled, and the decision sees the position as sold. An attached stop for an entry filled at D's close starts resting at D+1, so it can't fill in the entry's own session. The `attach_stop` field text (0082) says so under `at_close`.
6. **Both modes stay** (amended 2026-12-09). The owner answered on #816: `before_open` ("Trade at the open") and `at_close` ("Trade at the close") both stay, and no saved document is migrated. New work focuses on the close: the served examples and Studio's new-strategy template move to `at_close`.
7. **Live at the close is a separate issue.** Live decides shortly before the market-on-close cutoff, on an intraday stand-in for D's close: the row, the market row and the regime row. That needs:
   - the late-session measurement (#816 item 1), which sets the decision time T;
   - stand-in data, which is data-area work;
   - rules for early-close days, for a cancel still unconfirmed at the cutoff (0028 rule 6 holds: the sale isn't sent), and for the minutes with no stop between the confirmed cancel and the close.

   Until that issue is decided and built, a live deployment of an `at_close` document is refused, with the reason. Backtests and paper review in backtest run now.

## Why

The owner chose the close. A schedule value beside the existing one delivers it without migrating saved documents or redefining what they mean, and it keeps timing in the document, where a run can always tell which rule applied. Mapping each order's session from the decision keeps every order kind and fill rule, shifted to the sessions that follow a close decision. The live part needs a measurement and data work that the backtest doesn't, so it gets its own issue rather than holding the backtest.

Rejected:
- **Changing the platform's one schedule to the close for every document:** it redefines every saved document and every past run without a migration.
- **Skipping resting orders before a split:** the split isn't known at D in a backtest, and the existing rescale already handles it.
- **A run-record `timing` field:** the document's schedule already carries it.

## Consequences

- **Spec:**
  - `Schedule.decide` takes `at_close`, and `minutes` is required only for `before_open`, both with text (0082);
  - `runtime_diagnostics` makes `RUNTIME_ORDERS` and the `minutes` check depend on `schedule.decide`;
  - the order and schedule text states the session mapping;
  - examples move to `at_close`;
  - generated documents and the LEAN subset are regenerated.
- **Runtime** (`src/sigmarail_lab/v3`): the close schedule (`lean_algorithm.py` decides at each session's market close, `TimeRules.BeforeMarketClose(anchor, 0)`, so early closes are kept, after LEAN has loaded D's daily bar and judged resting orders and stops on it; the decision reads D's bar from the current slice, because `OnData` runs after scheduled events; `market` at `close` fills at D's stored close and is dated D, before D+1's decision, whatever order type LEAN converts it to (LEAN turns a market order sent while the exchange is closed into a market-on-open order, and fills a `MarketOnCloseOrder` sent then at the next session's close), and its attached stop is judged from D+1's bar; `DECISION_MINUTES_BEFORE_OPEN` applies only to `before_open`) with data date D, `market`-at-`close` fills at D's close, resting orders on D+1's bar, and stops judged on D's bar before the decision. Focused tests:
  - a market-on-close entry;
  - a buy stop resting through D+1;
  - an exit after a stop hit on D;
  - a split between D and D+1 with a resting order;
  - `week_return` under `at_close`.
- **Backend and MCP:** run views show the document's schedule.
- **Live:** the issue in rule 7 (#819).
- **Mode titles (amendment):** `Schedule.decide`'s Spec text lists each value with its title and meaning, so 0082's completeness test covers it and `v3_authoring()` serves the titles to Studio and MCP. The surfaces that show the schedule today change with it: the `Schedule` text (`document.py`), `authoring_guide.py` (its example and literal), Studio's `v3Document.ts` type and new-strategy template, and the Learn fixtures' "Decision time" term and `schedule.minutes` text (`walk.fixtures.ts`).
- **Records refined:** 0015, 0022, 0028, 0033, 0042, 0043, 0050, 0058, 0060, 0061, 0075, 0078, 0080 (rules 1 and 2), 0084, 0087, 0091 and 0093, each by a refined-by line. 0011 and 0056 need no change.
