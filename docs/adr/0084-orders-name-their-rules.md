# 0084. Each order and closed trade names the rules behind it and the sessions it was decided and filled

- **Status:** Accepted (2026-12-08, #676), by the Lead (ADR 0065 rule 8)
- **Date:** 2026-12-08
- **Refined by:** [0096](0096-decide-and-trade-at-the-close.md) (2026-12-09, #816): under `at_close` an order's `data_date` and `submitted_for` are the same session (0096 rule 3).
- **Context doc:** [slot-authoring.md](../architecture/slot-authoring.md) §2 (pipeline line). Adds to the run record of [0061](0061-run-facts-and-tab-readers.md) rule 1, as that rule added stops and state values. Builds on [0014](0014-run-input-capture.md), [0015](0015-timing-price-basis-stops.md) (data date and decision session), [0028](0028-resting-session-orders.md) rule 3 (protective stop), [0040](0040-named-setups.md), [0075](0075-insight-age.md). Issue #668.
- **Need:** #33 M3, "Studio shows the trace" (0064 keeps 0061 rules 1 and 4 for it), and the owner's teaching priority of 2026-12-08 (#673): Trades' **Why?** (#669) must answer "why did it buy X" and "which rule caused this loss". Today an order names only its Execution rule (`tag v3:<rule>`) and a closed trade has no exit rule (`backtest_report.py:746-748`).
- **Cost:** no new table; about 200 bytes per order in the run's session record (six short keys), so 1,000 orders add about 0.2 MB, small beside each session's trace and inside the record's size cap (`limits.py`). One runtime change: the keys are written where the intent is built

## Decision

1. **The runtime records the rules on the order when it decides it.** Each order record in the session record gains:

   | Key | Value |
   |---|---|
   | `execution_rule` | the Execution rule that placed it (today only inside `tag`) |
   | `target_rule` | the Portfolio rule whose `target_weight`, `target_quantity` or `exit` set the target; null when Portfolio left it unchanged |
   | `risk_rules` | the Risk rules whose `exit_fraction` changed the target, in the order applied; empty when none |
   | `insight_rule`, `insight_session` | the Alpha rule and decision session that set the live insight, for a buy; null otherwise |
   | `data_date` | the data date the decision read (0015); `submitted_for` stays the decision session |

   A protective stop's order record (0028 rule 3) carries `stop_rule`, the rule whose `set_stop` or `attach_stop` set its price.
2. **Closed trades name their entry and exit.** Each closed trade in the report gains:
   - from the order that opened it: `target_rule`, `insight_rule` and `insight_session`;
   - from the order that closed it: `exit_kind` and `exit_rule`. `exit_kind` is `risk_exit` when `risk_rules` is not empty (`exit_rule` is the last of them), else `portfolio_exit` (`exit_rule` is its `target_rule`), or `protective_stop` (`exit_rule` is its `stop_rule`);
   - the decision session and fill session of both its entry and its exit.
3. **Recorded, not joined.** The runtime knows these when it builds the intent, so it writes them; nothing is inferred by matching traces on symbol and session, which can't tell two rules on one symbol apart. Runs recorded before this read null and say `not_recorded`, like `setup_source` (0040).
4. **Served by the existing readers.** The backtest report, `GetSigmaRailBacktestOrderEvents` and `runFacts` (0061 rule 4) return the keys; 0061 rule 2's `run_order`, when built, has them as columns.
5. **No behaviour changes.** No order, fill, sizing or trace value changes; only keys are added.

## Why

A result a person can't trace to a rule teaches nothing. Joining the trace after the run, as #668 first suggested, misattributes when several rules touch one symbol in a decision and can't see a protective stop's fill, which has no decision. Recording at the intent is exact and costs a few keys. The order key is `risk_rules`, a list, not #668's `risk_rule`, because 0081 rule 2 applies several fractions in order; a trade's `exit_rule` stays one rule.

## Consequences

- Build issue: #668 (runtime keys, report, MCP and `runFacts` pass-through), with a synthetic test of an entry, a Risk exit, a protective stop fill and a Portfolio exit. #669 builds the **Why?** panel on it.
- Additions only to the run record and reader outputs (ADR 0066); `tag` and `submitted_for` keep their meaning.
