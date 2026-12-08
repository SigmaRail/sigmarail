# 0081. What each slot does on its own is listed in the Spec's slot table, each item with its record

- **Status:** Accepted (2026-12-08, #676), by the Lead (ADR 0065 rule 8)
- **Date:** 2026-12-08
- **Context doc:** [slot-authoring.md](../architecture/slot-authoring.md) §2 (slot headers); `sigmarail_spec/rules/slots.py`. Builds on [0054](0054-slot-authoring-facts.md) rule 1 (slot questions as Spec data, resumed for #664), [0006](0006-slot-no-match.md), [0013](0013-portfolio-allocation.md), [0033](0033-market-regime-and-drawdown-pause.md), [0040](0040-named-setups.md), [0042](0042-unpriced-symbols.md). Corrects [strategy-expression-architecture.md §4.6](../architecture/strategy-expression-architecture.md#46-slots). Issues #656, #664.
- **Need:** #33 M3, the all-slots MVP (#267): a person must read, run and interpret it, the owner's teaching priority of 2026-12-08 (#673). Studio's slot headers state nine fixed behaviours with no record, and cite a historical design section for a tenth (`v3SlotFacts.ts`), and MCP never sees any of them (principle 8).
- **Cost:** none stored; one tuple per slot in `slots.py`, one authoring key, one Spec test

## Decision

1. **The slot table lists its fixed behaviours.** `SlotRules` gains `fixed`: a tuple of `{id, text, records}`, where `text` is one plain sentence and `records` the accepted records that decide it. `v3_authoring().slots` serves it beside `question` (0054 rule 1). A Spec test fails when an item has no record, so a behaviour the runtime adds without a record can't be taught as settled.
2. **This record is the record for the behaviours that have none today** (Studio's nine, merged into seven rows, and the `set_stop` re-run). They are stated as the runtime does them at `9515ba7`, and none changes:

   | Slot | Behaviour |
   |---|---|
   | Universe | A row any matching rule excludes is left out, even if another includes it. A query row left out reads `row.in_universe` false in later slots. |
   | Alpha | An insight lives `period_days` decisions, rounded half to even (2.5 gives 2), at least one, counting the one that made it; it carries over until then. When it ends, or the symbol leaves the universe, nothing is sold. |
   | Portfolio | A candidate whose sort value is unknown goes after every known one. |
   | Risk | `exit_fraction` f multiplies the Portfolio's new target weight by 1 − f. With no new weight, with a share target or without a price, it sells floor(shares × f) of the share target or the position. A full Portfolio exit stays full. Several fractions apply in rule order. |
   | Risk | When `set_stop` changes a stop, the Risk rules not yet matched run again on it; a rule matches at most once per decision. |
   | Risk | A pause applies from the decision that sets it: new entries are dropped and a raise is held at the current weight. |
   | Execution | A weight target becomes whole shares, rounded down: weight × equity ÷ the data date's close. |
   | Execution | A symbol with a pending order gets no new order. [0079](0079-pending-orders-as-rules.md), if accepted, replaces this item. |

3. **Stating is not endorsing.** Listing a behaviour records what runs; it does not decide that the runtime should keep choosing it. One that principle 4 should move to the author's rules gets its own record, as 0073, 0077 and 0079 did.
4. **§4.6 is corrected** to the slot table: Portfolio's effects are `target_weight`, `target_quantity` and `exit`; Risk has `pause_entries`; every slot reads `param`, `def`, `mkt` and `regime`; Risk fractions scale targets as in rule 2, not "override" them.

## Why

A teaching interface that states a behaviour must cite where it is decided, or it teaches drift. Writing one record that states today's behaviour is cheaper than seven, and #656 asked for exactly that. Changing any behaviour here would mix a redefinition into a teaching change.

## Consequences

- #656 becomes this record's build issue: `slots.py`, the authoring key, the test, Studio's header reading `fixed` and dropping `FIXED_BEHAVIOUR`. The runtime docstring's "override" (`runtime.py:14`) is corrected in the same build.
- **Not a redefinition (ADR 0066):** the only written design for fractions, §4.6, said Risk exits "override" Portfolio targets; the runtime scales them. §4.6 is historical (0066), and this record states what the runtime already does, so no owner yes is needed. The Lead told the owner on acceptance so they can object.
