# 0072. Validation checks that Execution always matches a buy and a sell; a rule places one order

- **Status:** Accepted. The owner said yes on 2026-12-08 (ADR 0066 rule 5).
- **Date:** 2026-12-08
- **Clarified:** 2026-12-23 (#635), rule 2: what "unknown" means
- **Context doc:** [slot-authoring.md §4](../architecture/slot-authoring.md#4-requirements-adr-0054-rule-4) (Execution row). Enforces 0006's Execution row before a run. Refines 0054 rule 4, which left this diagnostic to #262: Execution's `coverage` item becomes a `run` diagnostic. Builds on 0003, 0027 and 0050.
- **Need:** #33 M3, the all-slots MVP (#267) paper trading. Its Execution slot is a conditional buy stop at the pivot plus sell rules (0028, 0050). Today a document with that shape passes Validate, saves and is admitted, then fails the run with `NotRunnable` (`runtime.py:441`) on the first target its rules don't match. In paper trading, that failure would stop the deployment on the day of an exit.
- **Cost:** none stored; two Spec checks in `validate_document`, with tests and regenerated documents

## Decision

1. **Sides the document can produce.** A Portfolio `target_weight` or `target_quantity` can produce a buy and a sell, because a resize down is a sell (0050 rule 2). A literal 0 can produce only a sell. `exit` and Risk's `exit_fraction` produce sells. Risk's `set_stop` places no Execution order (0015).
2. **A rule covers a side** when its `when` is exactly true (0003) with `order.side` set to that side and every other field, param and def unknown, and the rule has no `once` (`rules/rule.py`), which can stop it firing again. Params count as unknown because an optimization changes them. So `true`, `order.side = "sell"`, and `any(order.side = "sell", …)` cover sells. `all(order.side = "buy", row.x > 1)` doesn't cover buys, because it can be false or unknown on a real target.

   Clarified (#635): "unknown" in rule 2 means Check can't tell whether the value is known. A condition that is true only because a value is missing, such as `not (x is known)` or "`x`, or true if unknown", doesn't cover a side.
3. **Diagnostic `uncovered_side`.** It is raised for each side from rule 1 that no Execution rule covers. Its message names the side and the actions that produce it. It also lists the rules that match only some targets of that side, and the fields that decide whether they match. It suggests a lower-priority rule that matches every target of that side. Like every diagnostic it blocks run admission and Save still accepts it (0027 rules 2–3). It is a diagnostic, not a 0054 `coverage` fact, because the runtime cannot place a target that no rule matches.
4. **Diagnostic `multiple_orders`.** It is raised for an Execution rule with more than one `order` action. The runtime uses only the first order produced (`runtime.py:442`), so the rest would be ignored without notice. Several matching rules stay valid: the first order in priority order is used, and the trace lists the others. A matched rule whose price is unknown produces no order (0042), so a lower-priority rule's order can be the one used.
5. **The runtime's `NotRunnable` stays** as an invariant check. Its message says that validation should have caught it, as 0050 rule 4 does for buy-only orders.

## Why

Following 0006, a target with no matching rule makes the run not runnable. Today that shows up mid-run, after the author has saved and the run has been admitted. The check is strict about conditions it can't decide: any rule that reads market data can be false or unknown on some session, and when it is, the run fails. A lenient check, one that passes when some rule mentions the side, is what slot-authoring.md §4 sketches. It would still let the MVP's buy-stop rule fail a run. Rejected: evaluating conditions against a capture, because a run's targets aren't known before the run, and a pass could still fail live.

## Consequences

- Spec: two checks beside `side_diagnostics` in `document.py`, synthetic tests for each case in rules 1–4, and regenerated documents. Validate (0038), Save and admission report them unchanged.
- **Owner's yes needed.** The check is stricter than 0006. It refuses a document that could fail, not only one that does. An existing document whose Execution rules all read data for one side gets `uncovered_side` and stops being admitted until it gains a rule that matches every target of that side. This applies even if no uncovered target has occurred in its runs. Rule 1 also asks every strategy with a `target_weight` for a sell rule. The fallback that needs no yes is a non-blocking `coverage` fact plus a clearer `NotRunnable` message. It leaves the mid-run failure in place.
- The build lists the saved documents affected before it merges. The examples' single `true` → `market` rule passes.
- On acceptance, the index marks 0054 as refined by 0072, and slot-authoring.md §4's Execution row and its order-side paragraph point here.
