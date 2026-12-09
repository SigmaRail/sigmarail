# 0050. Execution rules read the order's side

- **Status:** Accepted (2026-12-02, #234)
- **Date:** 2026-12-02
- **Refined by:** [0096](0096-decide-and-trade-at-the-close.md) (2026-12-09, #816): under `at_close` a `target_weight` is compared at the data date's close, which is D's close (0096 rule 3).
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), section 4.6 (Execution). Adds a field to 0012's `order` namespace and refines 0028's side column and rule 2. Needed by #169.

## Decision

1. **Fact.** A new field `order.side`, a string `buy` or `sell`, is the side of the order an Execution rule is deciding. It is known for every target that reaches Execution, before any rule runs. In Portfolio and Risk, which run before targets exist, it reads as unknown (0003).
2. **How the side is set.** Version 1 is long only (0011), so the side is the sign of target shares minus held shares:

   | Target | Side |
   |---|---|
   | entry from flat | `buy` |
   | resize up (`target_weight` or `target_quantity` above the holding) | `buy` |
   | resize down, `exit_fraction`, or a target of 0 (`exit`, `target_weight` 0), including long to flat | `sell` |

   A `target_weight` is compared in shares at the data date's close (`pos.last_price` for a holding). Equal shares are not a target, so Execution doesn't run (4.6).
3. **Sizing follows the side.** 0028 rule 2 then sizes the order at the chosen `stop` or `limit` price. If that gives zero shares or the other side, the order can't be placed as decided, so none is placed. The decision record traces it as `side_changed`, and the report counts these apart from 0042's `unsized` data-quality findings.
4. **Buy-only types on a sell are an error, never a fallback.** 0028's table holds: `stop` and `stop_limit` are buy only.
   - **Validation.** An Execution rule whose action is `stop` or `stop_limit` must have `order.side = "buy"` as its whole `when` or as a term of its top-level `and`. Otherwise validation gives a diagnostic naming the rule ID, which blocks run admission (0027). Saving still accepts it.
   - **Runtime.** If a sell still reaches such a rule, which the check above should prevent, the run fails with an error naming the rule ID, symbol and date. It is never placed as a market or any other order.

## Why

0028 makes `stop` and `stop_limit` buy only, but Execution rules read only `order`, `row` and `acct`, and none of 0012's `order` fields gives the side. A strategy that enters with a buy stop applies the same rule to its exits, and the run fails at the first exit (#169). Placing that sell as a market order would be a hidden runtime choice. The owner's rule is that the platform states facts and author rules choose behaviour. With the side as a fact, authors write a buy rule and a sell rule.

## Consequences

- Spec: `FieldSpec("order", "side", "string")` in `document.py`, a new rule-level check of `when` against the action, section 4.6's field list, and regenerated documents and LEAN subset. Runtime: compute the side per target, trace and count `side_changed`, raise the stated error; a runtime change needs a lock refresh.
- Existing strategies: behaviour is unchanged for rules that use only `market` and `limit`, since no existing rule reads the new field; the examples use one `market` rule for every target. The Spec doesn't accept `stop` yet, so no saved document uses it, none breaks and none needs a new version.
- A strategy with a buy-only rule needs a rule that matches sells, or each sell is unmatched and the run is not runnable (0006). Recipe for a pivot entry: `order.side = "buy"` → `stop` at the pivot, `day`; `order.side = "sell"` → `market` at `open`. #169's Minervini lean-smoke variant uses it.
