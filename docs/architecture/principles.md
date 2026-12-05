# SigmaRail design principles

- **Status:** Accepted ([ADR 0066](../adr/0066-contract-changes-and-principles.md))
- **Owner:** the owner. Only the owner changes this page.

Every design record, issue and pull request that touches a contract is checked against these principles. A design that seems to need breaking one stops, and goes to the owner as one question. What each contract surface is, and how it may change, is in [contracts.md](contracts.md).

## Principles

1. **Behaviour comes only from the document.** Nothing strategy-specific lives in Python or the UI.
   *Example:* the MVP's Portfolio, Risk and Execution modules are version 3 edit operations in the method catalog (#278), not runtime branches.
2. **Rules are built from expressions defined in the Spec.** One expression language serves filters, computed fields, sorting, limits, rule conditions and action values. Expressions, metrics and rules run and are tested on their own, outside slots and LEAN. A new rule never needs a new widget, Python branch or node type unless the language can't express it; then the Spec changes first.
   *Example:* [0039](../adr/0039-history-functions.md) history nodes, so a crossover is a query expression, not a hard-coded signal.
3. **The author's rules choose behaviour; the platform supplies facts as fields.**
   *Example:* [0045](../adr/0045-group-limits.md): holdings over a group cap and unknown groups are left to rules, which read `grp` facts.
4. **The runtime decides only what is physically forced.**
   *Example:* [0042](../adr/0042-unpriced-symbols.md): the runtime refuses an order it can't size without a price; whether to skip, hold, exit or pause is the rule's choice.
5. **Five fixed slots, each with one SigmaRail implementation.** Universe, Alpha, Portfolio, Risk and Execution. Slot adapters create and consume LEAN's insights, targets and orders. Each node, metric implementation or action is a class that defines its schema, validation and execution, and only host-approved classes run. Documents never choose a LEAN class. An empty slot blocks a run; a default exists only when written in the document ([0006](../adr/0006-slot-no-match.md), [0009](../adr/0009-strategy-document-v3.md)).
6. **One definition from backtest to live.** The same document runs in backtest, optimization, paper and live. Query and strategy ASTs are kept end to end, and the query chooses which fields come back ([0014](../adr/0014-run-input-capture.md), [0026](../adr/0026-shared-strategy-editing.md)).
7. **SQL first, with transparent formulas.** Metrics are SQL views or transforms; Python only where SQL can't ([0002](../adr/0002-sql-first-metrics.md), [0018](../adr/0018-sql-lowering-location.md)).
8. **One service, one MCP, one UI, the same operations.** Every capability is a GraphQL operation on the backend that Studio and SigmaRail MCP both call ([0029](../adr/0029-application-boundaries.md)). A capability an agent can't reach through the MCP isn't done.

## Where these came from

They merge the Architect's three guidelines (ADR 0048 rule 2, `architect.md`) with the eleven requirements of [#33](https://github.com/SigmaRail/sigmarail/issues/33) and section 2 of [strategy-expression-architecture.md](strategy-expression-architecture.md).

| Source | Principle |
|---|---|
| Guideline: rules are defined in the Spec and built from expressions | 2 |
| Guideline: the author's rules choose behaviour; the platform supplies facts | 3 |
| Guideline: the runtime decides only what is physically forced | 4 |
| #33 requirements 1, 2, 3, 4 | 1, 2 |
| #33 requirements 5, 6, 7, 8 | 5 |
| #33 requirement 9 | 7 |
| #33 requirement 10 | 8 |
| #33 requirement 11 | 6 |

The team model, scope checks ([0063](../adr/0063-scope-gate.md)) and evidence gates ([0036](../adr/0036-risk-sign-off.md), [0037](../adr/0037-validator-gate.md)) are not design principles; they stay in their own records.
