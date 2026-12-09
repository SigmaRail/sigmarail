# 0080. Check and Validate refuse what the v3 runtime can't run

- **Status:** Accepted (2026-12-08, #674), by the Lead under ADR 0065 rule 8. No owner's yes is needed: no meaning is redefined (ADR 0066), the documents refused never ran, the runtime is unchanged, and no working strategy changes what it does.
- **Date:** 2026-12-08
- **Refined by:** [0096](0096-decide-and-trade-at-the-close.md) (2026-12-09, #816): rule 1's `RUNTIME_ORDERS` depends on `schedule.decide`: `market` at `close` is allowed under `at_close` only. Rule 2's `minutes` (30) is required under `before_open` and refused under `at_close` (0096 rule 1). Check refuses any `decide` value the runtime doesn't run, never mapping it to one of the two (0096 amendment).
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), sections 4.6 and 4.7. Refines 0028 (order types and sessions) and 0015 (decision timing), following 0072's pattern: block at Check, not mid-run. Issues #665 and #666, epic #673.
- **Need:** #33 M3, the all-slots MVP (#267). A newcomer must never see Check pass and then the run fail. Today an order the runtime doesn't place passes Validate and stops the run with `NotRunnable` (`src/sigmarail_lab/v3/runtime.py`, `_intent_type`). A schedule other than 30 minutes runs silently at 30 (`src/sigmarail_lab/v3/lean_algorithm.py`, `DECISION_MINUTES_BEFORE_OPEN`).
- **Cost:** none stored; one Spec check in `validate_document`, with tests

## Decision

1. **Orders.** The runtime places a market order at the open, and a limit, stop or stop_limit order for the day (0028 rule 4). An Execution `order` with any other type and session is refused, with diagnostic `unsupported_order`: market at the close, and limit at the open or close. The diagnostic is raised at `execution.rules[i].then[j].session` and carries the rule's id. Its message names what the runtime places.
2. **Schedule.** The runtime decides 30 minutes before the open. A `schedule.minutes` with any other value is refused, with diagnostic `unsupported_schedule` at `schedule.minutes`. Its message names 30.
3. **Blocking, not schema.** Like every diagnostic, both block run admission, and Save still keeps the document (0027 rules 2–3). 0028's order table and the `Schedule` schema are unchanged. Supporting another order or decision time later is a runtime change plus removing the case from this check.
4. **The runtime's `NotRunnable` stays** as an invariant check (0072 rule 5).

## Not decided here

Supporting other order types, sessions or decision times is a separate decision.

## Consequences

- Spec: `runtime_diagnostics` in `document.py`, with synthetic tests for each refused case. The v3 examples all use a market order at the open and 30 minutes, so they still pass.
- Check (`edits.diagnose`), Validate, Save and admission report the diagnostics unchanged, because they all call `validate_document`.
