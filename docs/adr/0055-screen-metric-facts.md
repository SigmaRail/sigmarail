# 0055. Rules read a declared screen's daily components as of the data date

- **Status:** Proposed
- **Date:** 2026-12-02
- **Context doc:** [strategy-expression-architecture.md §4.2 namespaces and §4.4 Queries](../architecture/strategy-expression-architecture.md#42-expression-language). Builds on 0003, 0014, 0015, 0026, 0027, 0033, 0045, 0051 and 0052. Issue #260.

## Decision

1. **Screens are declared in the document.** Optional top-level `screens: {<name>: <mask>}`. Each mask is a version 3 query's `from`, `where`, `order_by` and `limit` (0051 rule 1), and it may use the document's `params` and `defs`. `<name>` follows the rule id pattern. The reserved name `universe` is the document's own Universe query mask and can't be declared. The document stays self-contained: no saved screen is referenced by id, because a saved screen can change after a run.
2. **Facts for rules.** For each declared screen, and for `universe`, every slot's rules can read `scr.<name>_<component>`. The components are 0052 rule 1's: `members`, `entries`, `exits`, `ew_return`, `ew_unpriced`, `rs_rating_p10` … `_p90`, `rs_rating_known` and `classification_pit_members`. For example, `scr.leaders_members` or `scr.universe_rs_rating_p50`. `<name>` is the declared name and the suffixes are 0052's names (0021).
   - **As of the data date** (0015): the values are those of session D−1, the same date the screener rows are read on. A component that is unknown on that date (0003), or a date with no screener session, makes the field unknown.
   - **No look-ahead.** Only 0052's stored components can be read. Forward returns, bucketed values (0053) and on-demand aggregates can't.
3. **Breadth and other measures are expressions.** For example, `scr.leaders_members ÷ scr.liquid_members` is the share of a liquid population that passes a leadership screen. Gates and sizing are rules, as in 0033: a Portfolio rule opens nothing unless that share is above `param.min_breadth`.
4. **Same values as the stored facts, captured by the run.** The run's capture computes each mask's components for its decision dates with the statements that build `screen_membership` and `screen_metrics_daily` (0051 rule 4, 0052). It stores the values it read (0014). It doesn't wait for a backfill, and a re-run reproduces them. Live runs compute each session's values after the nightly populate.
5. **Validation.** A `scr` ref to an undeclared name, an unknown component, a mask that fails the query checks, or a declared name of `universe` is a diagnostic (0027). Editing uses `set` operations on `screens.<name>` (0026 rule 5), and Studio's merge treats each screen as one item.

## Why

The owner wants rules to read stored screen metrics, point-in-time with no look-ahead, for example to gate new entries on how many stocks pass a screen. The `mkt` namespace (0033) gives one fixed market row. Screens let authors define the population and the measure themselves, which follows the guideline that platforms supply facts and author rules choose. Declaring the mask in the document keeps a run reproducible from its own copy (0026, 0014). Computing the values in the capture with the stored transform's statements gives the same numbers as the charts without making a run depend on a backfill's progress. Rejected alternatives:
- referencing saved screens by id, which makes a run depend on a record that can change after it;
- a fixed list of breadth fields, which chooses the population for the author.

## Consequences

- Spec gains `screens`, the `scr` namespace with fields generated per declared name, its checks, editing operations and generated documents. The outline check (0027 rule 1) accepts `screens` as optional. Existing documents and their hashes don't change.
- The capture computes the declared masks' components. The runtime reads them like `mkt` fields.
- Each declared mask becomes a registered hash when a revision that declares it is saved or run (0051 rule 5), so Studio can chart it.
- History of a screen's components in rules (for example, members rising over 10 sessions) is not in this record.
