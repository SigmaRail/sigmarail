# 0034. Size positions from factors written as rules, with a cross-sectional rank

- **Status:** Accepted (2026-12-01, #116)
- **Date:** 2026-12-01
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), sections 4.2, 4.4 and 4.6; [example-strategies.md](../architecture/reference/example-strategies.md) section 6

## Decision

1. **`rank` node.** It gives the percentile, from 0 to 1, of a number expression among the Universe query's rows on the decision date. Only rows that pass `where` count; `order_by` and `limit` don't change it.
   - Fields: `of` (the number); `direction`, where `desc` gives the highest value 1; and an optional `within`, a row field that ranks inside each group (for example `sector`).
   - Ties share their average rank, and one row alone ranks 1.
   - A row whose `of` is unknown has an unknown rank and is left out of everyone else's denominator (ADR 0003).
   - `rank` is allowed in query `fields` and `order_by`, not in `where`, and is lowered to a SQL window function (ADRs 0002 and 0018). Rules read the result as an ordinary `row` field.
2. **Conviction is Alpha's job.** An Alpha rule sets the insight's `confidence`, from 0 to 1, as an expression over factors. An example is a weighted sum of ranks of relative strength, trend and volume surge, clamped with `min`/`max`. Rank-only conviction is the case where confidence is one rank.
3. **Size is Portfolio's job, as a rule, not a hidden model.** The sizing pattern is
   `target_weight = min(param.max_weight, param.risk_pct ÷ stop_distance × cand.confidence × scale)`.
   - `stop_distance` is the planned stop as a fraction of price, for example `param.atr_mult × row.atr_14_pct`, or a fixed `param.stop_pct`.
   - `scale` is `1`, or a market term such as `max(param.min_scale, regime.score)` (ADR 0033).
   - The allocation step's caps still apply (ADR 0013).
4. **Ranks can also drive exits.** For example, a Portfolio rule can exit a holding whose rank falls below `param.hold_rank`.
5. **It is a recipe.** Strategies write these as visible rules with declared parameters, and optimization can vary them (design section 4.10). No sizing ladder is generated, and no new action is added.

## Why

On 2026-12-01 the owner chose sizing "based on a number of factors, not just rank or fixed", expressed as rules in the slots. The legacy strategies being ported:
- sized each position as `min(max_weight, risk_pct × confidence ÷ stop_pct)`, where confidence was the candidate's normalized rank of a score;
- sold holdings that fell out of the top `max_positions`;
- did both inside generated ladders that no one could read.

Version 3 already expresses every term except cross-sectional ranking (example-strategies.md §6). Computing the rank in the query keeps it point-in-time and SQL-first, and puts it in the run capture (ADR 0014), so the runtime needs no change.

## Consequences

- The Spec gains the `rank` node, its SQL lowering, type checks, examples and generated documents, and the sizing recipe in example-strategies.md. The §6 gap on cross-sectional ranks closes.
- The four legacy ports (#114) use this recipe. Each states its factors and parameters, and lists how it differs from the legacy sizing.
- History functions (`lag`, rolling windows) are still out of scope.
