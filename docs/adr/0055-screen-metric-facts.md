# 0055. Rules read a declared screen's daily components as of the data date

- **Status:** Accepted (2026-12-02, #263), by the Lead (ADR 0048); deferred by 0064
- **Date:** 2026-12-02
- **Context doc:** [strategy-expression-architecture.md §4.2 and §4.4](../architecture/strategy-expression-architecture.md#42-expression-language). Builds on 0003, 0015, 0021, 0026, 0027, 0033, 0039 and 0045. Lifts 0052 rule 3's "no rule reads them" for 0052's stored components. Extends 0051 rule 7 and 0014 with screen components in the capture. Issue #260.

## Decision

1. **Screens are declared in the document.** `screens` is an optional top-level object, `{<name>: <mask>}`.
   - **Mask:** a version 3 query's `from`, `where`, `order_by` and `limit` (0051 rule 1), with no `fields`. It is checked like the Universe query's parts. It may use the document's `params` and `defs`.
   - **Names:** `<name>` follows the rule id pattern. `universe` is reserved: it names the document's own Universe query mask, members after `limit` (0051 rule 3), and can't be declared.
   - **Canonical form:** an empty `screens` is invalid; omit it instead (as 0045 does for `groups`). Existing documents and their hashes don't change.
   - **Self-contained:** no saved screen is referenced by id, because a saved screen can change after a run.
2. **Facts for rules.** Every slot's rules can read `scr.<name>_<component>` for each declared screen and for `universe`.
   - **Components:** 0052 rule 1's `members`, `entries`, `exits`, `ew_return`, `ew_unpriced`, `rs_rating_p10` … `_p90`, `rs_rating_known` and `classification_pit_members`.
   - **Names:** the catalog generates one field per declared name and component, and refs resolve against that list, not by splitting the name. The suffixes are coined, as 0045 notes for `grp`. Every `scr` field is a number with basis `none` (0015): none is a price level.
   - **Labels:** generated field descriptions name 0052's conventions, for example "equal-weight, held from the prior session".
   - **Not in `regime`:** `regime.weights` still names `mkt` fields only (0033).
3. **As of the data date, with no look-ahead.** A rule reads the component row dated the decision's data date (0015), the date `mkt` and the screener are read on. Every input to that row, including `ew_return` over the two sessions ending there, is known before the decision. A missing row or an unknown component makes the field unknown (0003). Forward returns, bucketed values (0053) and on-demand aggregates (0052 rule 5) can't be read.
4. **Breadth and gates are expressions and rules.** `scr.leaders_members ÷ scr.liquid_members` is the share of a liquid population that passes a leadership screen. A Portfolio rule that opens nothing below `param.min_breadth` is the gate, as in 0033.
5. **The run computes and captures them.** The capture runs each mask's range statement (0051 rule 4) over the run's decision dates, then 0052's rollup. Its reads start early enough for the mask's history warm-up (0039) and one prior session. It always computes in full, and it never reads `screen_membership` or waits for a backfill.
   - At capture time the values equal the stored facts. Restatements may change the stored rows later, and a re-run uses its capture (0014).
   - A live run computes each decision's values from the warehouse after that night's populate.
   - The capture logs each mask's compute time. There is no cap; one can follow if those timings call for it.
   - Optimization candidates share a capture only when their resolved masks are identical, as for queries (0014).
6. **Registration** follows 0051 rule 5, with the param values each revision saves or runs. Optimization candidates don't register. A run started from a candidate does.
7. **Validation and editing.** These are diagnostics (0027):
   - a `scr` ref to an undeclared name or component, which includes a screen removed while a rule still reads it;
   - a mask that fails the query checks;
   - a screen declared as `universe`;
   - two declared names that generate the same field, for example `x` (`x_classification_pit_members`) and `x_classification_pit` (`…_members`);
   - a `scr.universe_*` ref when the Universe query is null.

   A new `set_screen` operation (name, mask or null) edits one screen, as `set_regime` does (0026 rule 5). The merge item is `screens.<name>` (0026 rule 4).

## Why

The owner wants rules to read stored screen metrics, point-in-time with no look-ahead. One example is gating new entries on how many stocks pass a screen. `mkt` (0033) gives one fixed market row. Declared screens let authors choose the population and the measure: the platform supplies the facts and the author's rules choose. Declaring the mask keeps a run reproducible from its own copy (0026, 0014). Computing with the stored transform's statements gives the charts' numbers without making a run depend on a backfill. Two alternatives were rejected:
- **Saved screens by id:** a run would depend on a record that can change.
- **A fixed list of breadth fields:** it would choose the population for the author.

## Consequences

- **Spec:** `screens` in the outline (`OPTIONAL_TOP_LEVEL`) and in `diagnose`, `items` and `from_items`; `set_screen`; `scr` in `COMMON_NAMESPACES`, with fields generated per declared name; checks and generated documents. Changes to `SOURCES` paths refresh the lock.
- **Capture and runtime:** the capture gains a screens section, and the runtime a `scr` lookup with its own reads-screens check. These are new code, not a copy of `mkt`.
- **Out of scope:** history of a screen's components in rules, for example members rising over 10 sessions. That is #264, a later record. Sector-level components, such as members in the row's own sector, aren't readable either; this is noted on #264.
