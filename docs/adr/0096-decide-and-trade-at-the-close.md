# 0096. A strategy can decide and trade at the close

- **Status:** Proposed. It was rewritten after its checks: it now adds a schedule beside the existing one and removes nothing, so it needs no owner yes under ADR 0066. Waiting on the Lead's acceptance.
- **Date:** 2026-12-09
- **Context doc:** [0015](0015-timing-price-basis-stops.md) (timing); [0080](0080-validate-refuses-what-the-runtime-cannot-run.md) rules 1–2 (what Check refuses); the document's `schedule` (`document.py`); `lean_algorithm.py` (the schedule and data date), `runtime.py` (orders, `_rescaled`); [0028](0028-resting-session-orders.md) (order sessions and fills). Issue #816.
- **Need:** the owner's direction on #816, 2026-12-09: "decisions shouldn't run 30 minutes before the open with orders at the open. Trades should happen at a set time in the day, normally the close: the market is already open, backtests can use the stored closes, and intraday data can approximate the close live. A different time needs intraday analysis to support it." It is on the M3 path, because it sets when paper trading decides and trades, and it comes before M2's rule builds that read the fill model.
- **Cost:** none stored. One schedule value with its Check and text, the backtest's close schedule and `market`-at-`close` fills, the session mapping for orders, focused tests, and the examples moved to the new schedule. Live trading at the close is a separate issue (rule 7).

## Decision

1. **`schedule.decide` gains `at_close`.** A document says when it decides:
   - `before_open` (today, 0015) decides before D's open, on data through D−1.
   - `at_close` decides at D's close, on data through D's close, so the data date is D itself.

   The schedule is in the document and its hash, so a run's timing is always known from its document (principle 6). Runs made before this record are `before_open`.
2. **Orders under `at_close`.** An order's session is read from the decision:
   - `market` at `close` is a market-on-close order at D's close. Check allows it under `at_close` (amending 0080 rule 1). It fills at D's stored close, with the run's costs and slippage on top (0007). Market fills aren't capped (0087 rule 1).
   - `market` at `open` is the next session's open, D+1.
   - `limit`, `stop` and `stop_limit` with session `day` rest through the next full session, D+1. They are judged on D+1's bar under 0028 rule 4 and expire at D+1's close. This keeps 0028's one-session lifetime and 0078 rule 1's, one session later.
   - `limit` at `open` or `close` stays refused (#765).
3. **Data dates.** Records written with "the data date" keep their wording, and under `at_close` the data date is the decision session. Several records name D−1 or a pre-open sequence. Under `at_close` they read as follows, and each gets a refined-by line:
   - 0042: a price is known on D, and there is one decision per data date.
   - 0050: the order reads D's close.
   - 0033: `mkt` and the regime are as of D.
   - 0058 rule 2: entry values are captured on D.
   - 0061 and 0084: the data date and the decision session are equal.
   - 0091: `week_return` includes the decision session's own return, so it reads 0 at a week-opening decision only under `before_open`.
   - Sessions (`cooldown`, insight life, `set_mark`, `days_held`, `sessions_since_entry`) count the same, one per decision. An entry filled at D's close has its entry session at D.
4. **Corporate actions.** A split effective at D+1's open is applied as today: LEAN adjusts the position, and the runtime rescales book and resting-order prices (`_rescaled`, 0043). It reaches the decision at D+1's close. Nothing is skipped.
5. **Stops in the decision window.** In a backtest, an attached or resting stop is judged on D's bar before the decision at D's close. A stop that D's low reached has filled, and the decision sees the position as sold. An attached stop for an entry filled at D's close starts resting at D+1.
6. **Pre-open isn't removed here.** The owner's direction makes `at_close` the schedule for new work: the served examples and Studio's new-strategy template move to it. Removing `before_open` and migrating saved documents would redefine an existing part and needs the owner's explicit yes (0066). It is filed as its own question, not decided here.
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
  - `Schedule.decide` takes `at_close`, with text (0082);
  - Check allows `market` at `close` under `at_close`;
  - the order and schedule text states the session mapping;
  - examples move to `at_close`;
  - generated documents and the LEAN subset are regenerated.
- **Runtime** (`src/sigmarail_lab/v3`): the close schedule with data date D, `market`-at-`close` fills at D's close, resting orders on D+1's bar, and stops judged on D's bar before the decision. Focused tests:
  - a market-on-close entry;
  - a buy stop resting through D+1;
  - an exit after a stop hit on D;
  - a split between D and D+1 with a resting order;
  - `week_return` under `at_close`.
- **Backend and MCP:** run views show the document's schedule.
- **Live:** the issue in rule 7, plus the owner's question on removing `before_open`, filed under #816.
- **Records refined:** 0015, 0028, 0033, 0042, 0050, 0058, 0061, 0078, 0080, 0084 and 0091, each by a refined-by line.
