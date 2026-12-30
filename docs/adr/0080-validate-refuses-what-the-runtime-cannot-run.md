# 0080. Check and Validate refuse what the v3 runtime can't run

- **Status:** Accepted (2026-12-08, #674), by the Lead under ADR 0065 rule 8. No owner's yes is needed: no meaning is redefined (ADR 0066), the documents refused never ran, the runtime is unchanged, and no working strategy changes what it does.
- **Date:** 2026-12-08
- **Amended:** 2026-12-22 (#1360), Accepted (2026-12-22) by the Lead under [0065](0065-two-issue-threads-and-owner-approvals.md) rule 8: rule 5, look-back screens. An addition only, so no owner's yes is needed ([0066](0066-contract-changes-and-principles.md)): nothing is removed or redefined, a strategy it refuses already couldn't run, and every reader that answers such a query still does (rule 5, "Where"). Same Need: Check passed a Universe query that both looks back and reads a Ratings field, and the compiler then refused it. Cost: none stored; one Spec function, called by the check and the compiler, with tests.
- **Refined by:** [0096](0096-decide-and-trade-at-the-close.md) (2026-12-09, #816): rule 1's `RUNTIME_ORDERS` depends on `schedule.decide`: `market` at `close` is allowed under `at_close` only. Rule 2's `minutes` (30) is required under `before_open` and refused under `at_close` (0096 rule 1). Check refuses any `decide` value the runtime doesn't run, never mapping it to one of the two (0096 amendment).
- **Amendment proposed:** 2026-12-30 (#1682), rule 5, **Proposed, not accepted**; the text is under "Proposed amendment" below, and rule 5 stands as written until then.
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), sections 4.6 and 4.7. Refines 0028 (order types and sessions) and 0015 (decision timing), following 0072's pattern: block at Check, not mid-run. Issues #665 and #666, epic #673.
- **Need:** #33 M3, the all-slots MVP (#267). A newcomer must never see Check pass and then the run fail. Today an order the runtime doesn't place passes Validate and stops the run with `NotRunnable` (`src/sigmarail_lab/v3/runtime.py`, `_intent_type`). A schedule other than 30 minutes runs silently at 30 (`src/sigmarail_lab/v3/lean_algorithm.py`, `DECISION_MINUTES_BEFORE_OPEN`).
- **Cost:** none stored; one Spec check in `validate_document`, with tests

## Decision

1. **Orders.** The runtime places a market order at the open, and a limit, stop or stop_limit order for the day (0028 rule 4). An Execution `order` with any other type and session is refused, with diagnostic `unsupported_order`: market at the close, and limit at the open or close. The diagnostic is raised at `execution.rules[i].then[j].session` and carries the rule's id. Its message names what the runtime places.
2. **Schedule.** The runtime decides 30 minutes before the open. A `schedule.minutes` with any other value is refused, with diagnostic `unsupported_schedule` at `schedule.minutes`. Its message names 30.
3. **Blocking, not schema.** Like every diagnostic, both block run admission, and Save still keeps the document (0027 rules 2–3). 0028's order table and the `Schedule` schema are unchanged. Supporting another order or decision time later is a runtime change plus removing the case from this check.
4. **The runtime's `NotRunnable` stays** as an invariant check (0072 rule 5).
5. **Look-back screens** (amended 2026-12-22, #1360). A Universe query can't both look back over past sessions and read a field from Fundamentals, Ratings, Stage analysis or Ownership.
   - **What counts.** "Looks back" means the resolved query holds a history node (0039: `lag`, `window`, `count`, `since`, `value_at`) in a returned field, the condition or the sort. "Reads" covers the same three places, not only returned fields, and includes what a definition brings in.
   - **The diagnostic.** Code `unsupported_look_back`, once per field at each expression that reads it, on that expression's path (`universe.query.fields.<name>`, `universe.query.where`, `universe.query.order_by[i].expr`). Text: "Universe can't use {title} while it also looks back over past sessions. Remove the field, or remove what looks back: a condition, a computed column or the sort order."
   - **One source.** One Spec function over a query, `unsupported_look_back_reads` in `lang/query.py`, returns the refused reads (path and field). It decides a field's table from `screener_field_tables()`, the generated catalog the compiler already uses. `runtime_diagnostics` turns its result into diagnostics; the compiler's `_refuse_history_siblings` calls it in place of its own rule and still raises, as the invariant check (rule 4). Nobody keeps a list of refused fields.
   - **Where.** In `runtime_diagnostics`, beside `unsupported_order` and `unsupported_schedule`, not in `check_query`. The funnel (0054) and the condition counts (0114) call `check_query` on the whole query but compile only its condition lines, so they answer some of these queries today, and they keep doing so. The Expression dialog (0107 rule 5) checks one expression, so it can't see a look-back and a field in different expressions; Check reports the pair.
   - **Blocking, not schema,** as rule 3. Supporting the combination later is a compiler change plus removing this case from the one function.
   - **A saved strategy that already breaks the rule** opens and saves as before, and nothing in it is changed. Check shows the problem at each field, and a run isn't admitted until the author removes one side. No run is lost, because its query never compiled. Saving a screen with the combination is already refused, by the compiler; that doesn't change. How many saved strategies are affected has not been counted.
   - **Not part of this rule:** the limit of 200 returned fields. It is in the query's schema and applies to every query; Check already reports it as a `schema` problem.

## Not decided here

Supporting other order types, sessions or decision times is a separate decision. So is when the compiler will support a look-back beside those fields (rule 5): 0071 rule 2 is unchanged. It means history nodes to read sibling fields, and the compiler doesn't do so yet.

## Consequences

- Spec: `runtime_diagnostics` in `document.py`, with synthetic tests for each refused case. The v3 examples all use a market order at the open and 30 minutes, so they still pass.
- Check (`edits.diagnose`), Validate, Save and admission report the diagnostics unchanged, because they all call `validate_document`.

## Proposed amendment (2026-12-30, #1682): the spine's components don't count as other tables

- **Status:** Proposed, with [0071](0071-screener-source-reads-sibling-tables.md)'s amendment on the component tables.
- **Need:** once the spine is divided, a look-back on `close` reads a joined table. Rule 5 must not come to refuse it.
- **Cost:** none. The check, its code and its text don't change.

Rule 5 gains: the refused fields are those of Fundamentals, Ratings, Stage analysis and Ownership, and no others. A field in one of the spine's component tables is allowed beside a look-back and inside one, on its own or with fields of other components. The check refuses the same queries before and after the switch.
