# 0137. Two more coverage items: nothing exits, and no candidate order is set

- **Status:** Accepted (2026-12-22)
- **Date:** 2026-12-22
- **Context doc:** [slot-authoring.md §4](../architecture/slot-authoring.md#4-requirements-adr-0054-rule-4). Adds two rows to [0086](0086-coverage-requirements-served.md) rule 4's table and rewords its `stop_acted_on` row; its other rules are unchanged. The rewording needs no owner decision, because the item was never built or served before this change. Issue [#667](https://github.com/SigmaRail/sigmarail/issues/667)
- **Need:** #33 M3, optimization and paper trading: an author should see a missing exit before a strategy is paper traded. [#673](https://github.com/SigmaRail/sigmarail/issues/673), the owner's teaching priority: the teaching says what the runtime doesn't do "at the point where it matters". A document with no exit, or with an empty candidate order, passes every check and runs
- **Cost:** no tables or data. Two checks in the module 0086 already asks for, with tests

## Decision

1. **Two items join 0086's table.**

   | id | Slot | Met when | Records |
   |---|---|---|---|
   | `exit_exists` | Risk | a rule holds an `exit`, an `exit_fraction`, a `target_weight` or `target_quantity` of literal 0, or an `order` with `attach_stop` | 0006, 0028, 0072 |
   | `candidate_order_set` | Portfolio | `portfolio.allocation.order_by` has at least one key | 0013, 0044 |

2. **The checks read what is written, not what will happen.**
   - `set_stop` alone doesn't meet `exit_exists`: it places no order (0015). A Risk rule that sells below the stop meets it through its `exit_fraction`.
   - Any other target doesn't meet it, including a def, a param or a computed value that comes out at 0. Such a target can trim or close a holding (0072 rule 1), but the document alone doesn't show that it will. The served text says so.
   - An exit whose condition can never be true, or whose fraction is 0, still meets it. The check doesn't judge conditions or amounts sold, and a met item makes no claim that the exit will fire.
   - A strategy meant to buy and hold shows `exit_exists` as not met. That is a fact about it, not a fault. No setting records the intent.
   - An `order_by` holding only `row.ticker` meets `candidate_order_set`: the author wrote that order.
3. **The served text**, shown when an item isn't met:
   - `exit_exists`: "This strategy has no written exit: no rule has an exit, a partial exit, a target written as the number 0 or a stop attached to a buy. Any other Portfolio target can still trim a holding or close it. The strategy places no order for a holding that no rule changes. For buy and hold, nothing needs to change. To add an exit, use a Portfolio rule that exits, a Risk rule that sells, or an attached stop in Execution."
   - `candidate_order_set`: "No candidate order is set. When the limits leave too little room for every buy, adds to holdings are considered first, then new candidates, each A to Z by ticker. To rank them by something else, set Candidate order under Allocation in Portfolio; adds to holdings still come first."
4. **`paths`** are the actions that meet `exit_exists`, or `risk` when none does, and always `portfolio.allocation.order_by` for `candidate_order_set`.
5. **Incomplete documents.** Both items are reported on any document that passes the outline check, so a blank strategy shows both as not met. A null `order_by` is not met, and keeps its `missing_value` diagnostic. A broken outline returns no requirements. An action or `order_by` that doesn't parse counts as absent, and its own diagnostic explains it.
6. **Only the document counts.** A sell rule or an order that an example or the guided start writes into the document meets the item like any author's rule. The runtime adds neither.

## Why

A holding that no rule changes gets no order (0006), so without an exit a position can stay open to the end of the run. With no order keys, only the ticker tie-break is left (0013). Both are valid choices, so a diagnostic would block a valid strategy (0086, principle 3). Rejected: counting every target as an exit, because it can trim, which would hide the notice on a plain buy-and-hold strategy; and proving that an exit can fire, which depends on market data.

## Consequences

- **Spec:** both checks ship in `sigmarail_spec.requirements` with #667's first three. `build.py` output doesn't change; `packages/sigmarail-spec/tests/fixtures/editing/authoring.json` is regenerated with `tools/editing_fixtures.py`, because the authoring payload changes. The source lock and the LEAN subset cover neither that module nor `edits.py`, so neither changes.
- **Tests:** each way to meet an item; `set_stop` alone; a non-zero target; an empty, null and ticker-only order; a blank document; `runnable` unchanged. Pinned examples: `spy-buy-and-hold` doesn't meet `exit_exists`; every other v3 example result for these two items is met.
- **Backend and SigmaRail MCP:** `requirements` is added to each place that builds a result: Studio's validate endpoint, the MCP's validate query, and the save and edit result, including the GraphQL code that copies its keys one by one. Four descriptions change: Validate, Save and Edit say that they return it, that it never blocks and that the texts are in `GetSigmaRailStrategyAuthoring`; authoring says that it serves the texts. So the GraphQL schema and the webapp's types are regenerated.
- **Studio:** shows items that aren't met beside the slot, apart from the diagnostics, in the served text. It may hold them back until Portfolio has a rule; the served result stays the same.
- 0086 gains an "Amended" line and the two rows; slot-authoring.md §4 points to them. Its "exit for a setup" check asks a different question, per setup, and stays unbuilt. The ADR index and the strategy editing row of contracts.md, which cites 0086, list this record.
