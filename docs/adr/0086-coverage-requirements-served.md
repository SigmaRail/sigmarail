# 0086. Coverage requirements are Spec data, returned beside diagnostics and never blocking

- **Status:** Accepted (2026-12-08, #697), by the Lead (ADR 0065 rule 8)
- **Date:** 2026-12-08
- **Amended:** 2026-12-22 (#667), rule 4: [0137](0137-two-more-coverage-items.md) adds `exit_exists` and `candidate_order_set`, and `stop_acted_on` is reworded. It said "no Risk rule reads `pos.stop`", which counted a rule that reads the stop only to set it as acting on it, and missed a Portfolio `exit` that does act on it
- **Context doc:** [slot-authoring.md](../architecture/slot-authoring.md). Builds [0054](0054-slot-authoring-facts.md) rule 4's `coverage` kind and "Validate's result gains `requirements`", resumed under [0064](0064-defer-unneeded-scope.md) rule 1. Keeps [0027](0027-save-incomplete-run-valid.md) rule 3 and [0038](0038-v3-validate-in-mcp.md) rules 2–3. Issue #667
- **Need:** #673, the owner's priority (2026-12-08), finding 2: a newcomer assumes the runtime enforces stops and cooldowns, and "the teaching has to say so, at the point where it matters"
- **Cost:** no tables or data. One Spec module, a key in the authoring payload and in two existing results, and a test per item

## Decision

1. **Items are Spec data.** `sigmarail_spec.requirements` lists coverage items `{id, slot, text, records}` and a machine check over the document for each. `text` states what the document contains and what the runtime then does, as `records` decide it. `GetSigmaRailStrategyAuthoring` serves the list. A Spec test fails when an item cites no accepted record.
2. **Results come back with every check of a document.** Validate and Save both return `requirements: [{id, met, paths}]`, from one Spec function, `edits.requirements(document)`, as diagnostics are (0038 rule 2). `paths` names the rules or actions the item is about. Studio and SigmaRail MCP read the same field.
3. **They never gate.** Requirements are not diagnostics: they don't change `runnable`, don't block a run (0027 rule 3), and never name a method or insert a rule (0054 rule 4). The `run` kind stays what it is today, the diagnostics, and isn't repeated here.
4. **The items:**

   | id | Slot | Not met when | Records |
   |---|---|---|---|
   | `stop_acted_on` | Risk | a `set_stop` exists, no Execution entry carries `attach_stop`, and no rule that reads `pos.stop` holds an action that meets `exit_exists` (reworded 2026-12-22) | 0015, 0028 |
   | `cooldown_read` | Risk | a `cooldown` exists and no rule reads `sym.cooldown_active` | 0012 (the field), 0082 (the action's text) |
   | `holdings_sizing_read` | Portfolio | a rule returning `target_weight` or `target_quantity` reads no `pos` field, so it sizes holdings at every decision as well as candidates | 0013 rule 1, 0081 |
   | `exit_exists` | Risk | no rule holds an `exit`, an `exit_fraction`, a `target_weight` or `target_quantity` of literal 0, or an `order` with `attach_stop` (added 2026-12-22, 0137) | 0006, 0028, 0072 |
   | `candidate_order_set` | Portfolio | `portfolio.allocation.order_by` has no key that parses (added 2026-12-22, 0137) | 0013, 0044 |

   A new item is an addition to this table by amendment. Behaviours that hold for every document, such as `exit_fraction` rounding, `overflow: skip` and calendar-day pauses, are taught as 0081 `fixed` items or glossary entries (0083), not here.
5. **The examples are pinned.** A Spec test records each v3 example's results. A change to an item or an example that changes them fails until the pinned results are updated.

## Why

Diagnostics block a run, so a check for a stop nothing acts on would forbid a valid strategy: the author's choice that 0054 rule 4 and principle 3 protect. Coverage facts say what the document contains, at the rule, without choosing for the author. One Spec function keeps Studio and the MCP on one answer (principle 8).

## Consequences

- #667 builds rules 1–5 (Spec and backend, then the editor). #673's editor notes read `requirements`.
- 0054's index row shows rule 4's `coverage` kind resumed here.
