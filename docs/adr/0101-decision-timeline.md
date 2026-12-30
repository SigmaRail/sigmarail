# 0101. One decision timeline, from the Spec, lines up backtest, paper and live by decision session and names every difference

- **Status:** Accepted (2026-12-11), by the Lead (ADR 0065 rule 8)
- **Date:** 2026-12-11
- **Refined by:** [0150](0150-always-on-paper-container.md) (2026-12-27, #1543, the owner): rule 3: paper fills on live one-minute prices join the named differences.
- **Context doc:** [contracts.md](../architecture/contracts.md), "Timing, price basis, stops and order types" and "GraphQL operations and SigmaRail MCP tools". Builds on [0015](0015-timing-price-basis-stops.md), [0028](0028-resting-session-orders.md), [0061](0061-run-facts-and-tab-readers.md), [0096](0096-decide-and-trade-at-the-close.md), [0098](0098-live-decisions-at-the-close.md), [0099](0099-live-session-inputs.md) and [0100](0100-paper-deployment-hosting.md). Issues #925 (structural change 2) and #927.
- **Need:** #33 M3, paper trading of the all-slots MVP (#267). #925's Done when: from the screens alone, a person can answer "when does this strategy decide, and when do its orders fill, in a backtest and on paper?" The owner's decision of 2026-12-11 (#927) asks for a backtest-vs-paper parity test that fails on any difference "apart from differences an accepted record names". Today those differences are spread across six records and no list of them exists.
- **Cost:** one Spec module and its generated document, and one field on the strategy-authoring read. No stored data.

## Decision

1. **The Spec describes one session, per timing and stage.**
   - `sigmarail_spec` gains `decision_timeline(decide)`. For `before_open` and `at_close` it returns the steps of one decision session D in order:
     - the data the decision reads and when that data is cut;
     - the decision, with the slots in order (Universe, Alpha, Portfolio, Risk, Execution);
     - when orders are sent;
     - when each order type fills;
     - where stops are checked.
   - Each step has one entry per stage: `backtest`, `paper` and `live`. Each entry states its time or price basis and cites the records it comes from.
   - It is generated with the Spec's documents (`build.py`) and checked like them.
2. **It only restates accepted records.** Every time, price and rule comes from a record that this timeline cites. For example:
   - 09:00 ET and 09:25 ET come from 0099;
   - 15:45, 15:47 and 15:48:30 ET, market-on-close and the stand-in come from 0098;
   - the next-bar fills and a stop judged before the decision come from 0028 rule 4 and 0096 rules 2 and 5;
   - a resting broker stop only for an attached stop, and a `set_stop`-only stop checked at the decision, come from 0015 and 0028 rules 3 and 6 (#920).

   The timeline adds no timing of its own. A change to any of these records changes the timeline in the same pull request.
3. **Stages line up by decision session, and every difference is named.**
   - Where a stage's entry differs from the backtest's, the entry says how, and cites the record that allows the difference.
   - The list is built from the cited records, and is complete for them. Today it holds:
     - **Inputs:** under `at_close`, the backtest decides on D's stored close as its stand-in for 15:45, and paper reads the `stand_in_source` at 15:45 (0098 rule 3). Fields with `live_source: none` are refused at deploy (0098 rule 3).
     - **Skipped sessions:** paper skips a session whose capture is late, missing or doesn't match its hash (0099 rule 3), or whose stand-ins are late (0098 rule 6). A backtest never skips for these reasons.
     - **Sales and stops:** paper holds a sale until the broker confirms its stop change. The outcomes are `stop_filled_first`, `cancel_unconfirmed`, `split_to_none` and `stop_restored_triggered`, plus the reconcile, which restores stops (0028 rule 6; 0099 rule 7; 0098 rule 5). A backtest has no broker confirmation.
     - **Fills:** paper's market-on-close fills are simulated and aren't evidence of close fills (0098 rule 7). Orders for later sessions are sent after the close (0098 rule 4).
   - The backtest-vs-paper parity test (#927) accepts a difference only if the timeline names it. Any other difference fails the test. A record that adds a difference adds it to the timeline in the same pull request.
4. **The measured gap is stated with the stand-in.**
   - Under `at_close`, the stand-in step carries the #816 measurement, labelled as such: a median gap to the close of 24 bp (p90 76 bp), and 15.8% disagreement on a breakout rule, measured on SIP bars (0098 rule 2).
   - For a paper or live run, the run's own measured drift (0098 rule 7) is shown beside it once the run has one.
5. **Live (real money) is drawn but not available.**
   - No record covers live trading. Its column shows "not available yet", and no times or fills, until a record enables it.
6. **One source for Studio and agents.** The strategy-authoring read (`GetSigmaRailStrategyAuthoring` and its GraphQL field) returns the timeline for each `decide` value, so Studio and the MCP read the same steps (0029, principle 8). There is no new MCP tool. Studio draws it where #925 asks: Settings, the top of a run's report, and Deploy before Start.

## Why

#919 showed how far the stages can drift. Paper rested broker stops that the backtest never did, and only a review of teaching text found it. The timing rules are already decided, but in six records, so no screen, test or reader has the whole picture.

One generated description makes three things read the same list:
- the screens a person reads;
- the tool an agent reads;
- the test that guards the code.

A difference the records allow is then shown to the person and accepted by the test. Anything else is a defect.

Rejected:
- **Timeline text written in Studio:** it would be a second statement of the timing rules, and it would drift from them. That is how the glossary's stop text came to differ from the paper code.
- **A parity test with its own list of allowed differences:** two lists, which could disagree.
- **Drawing the timeline from a run's facts alone:** that shows what one run did, not what the strategy will do before it runs. Run facts (0061) still give the actual sessions.

## Consequences

- **Spec area:** `decision_timeline`, its generated document, and a test that every cited record exists and every step has all three stages. A change to `SOURCES` refreshes the lock.
- **Backend and MCP areas:** the field on the strategy-authoring read, and its operation text.
- **UI area:** the timeline in Settings, beside the existing timing fields (a UI change only: no document field changes), at the top of a run's report and on Deploy before Start (#925). The existing `StrategyDecisionTimeline` component is reused if it fits.
- **#927:** the parity test reads the named differences from `decision_timeline`.
- **contracts.md:** the "Timing, price basis, stops and order types" row adds 0101.
- **An addition only** (0066): no document, run or hash changes.
