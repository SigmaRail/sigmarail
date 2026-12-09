# 0043. `as_raw` converts an adjusted price to the data date's traded price

- **Status:** Accepted (2026-12-01, #156), by the Lead under the owner's standing rule
- **Date:** 2026-12-01
- **Refined by:** [0096](0096-decide-and-trade-at-the-close.md) (2026-12-09, #816): the consequence's "D−1" is the data date. Under `at_close` a split effective at D+1's open comes after the decision on D's data, and the same rescale (`_rescaled`) applies to resting-order prices (0096 rules 3–4).
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), section 4.2. Builds on 0015 (price basis), 0020 (`closeunadj`), 0028 (raw order prices) and 0039 (history nodes take no `raw` input). Build sequence on #142, step 2a.

## Decision

1. **One node, `as_raw`,** with one field, `of`: a number in the `split_adjusted` or `total_return` basis. Its result is in the `raw` basis: the price `of` expresses, in the traded share terms of the decision's data date.
2. **The conversion uses the same row's own ratio.** For `split_adjusted`, `of × closeunadj ÷ close`. For `total_return`, `of × closeunadj ÷ closeadj`. All values are read from the ticker's row for the data date. Both ratios come from one warehouse vintage, so a split or dividend adjusted in later does not change the result.
3. **Where it is allowed:** the Universe query's `fields`, `where` and `order_by`, and `defs` the query uses, with an `sql` backend only. Rules read the result as a `row` field. An `of` that is already `raw` or scale-free is a validation error. If any input is unknown, the result is unknown (0003).
4. **This is the only route between bases.** Arithmetic still refuses to mix bases (0015).
5. **Example, a buy stop at a pivot (0028):** the query field `pivot_raw = as_raw(value_at(setup, high, 10))`. The Execution rule then places `stop` at `row.pivot_raw`.

## Why

0028 prices orders in `raw`, while 0039's history nodes refuse `raw` inputs, because a split inside the window would distort them. A price derived from history, such as a pivot, a prior high or a channel, therefore can't become an order price. The basis checker rejects `closeunadj ÷ close`, which mixes bases, so authors can't write the conversion themselves. A named node keeps the conversion in one tested place. Rejected alternatives:
- loosening the basis rules for ratios, which would let real basis mistakes through;
- storing raw rolling fields, which needs one transform per window, the problem 0039 removed.

## Consequences

- Spec node, SQL lowering in SigmaRail core (0018), generated schemas and the authoring tool.
- A split that takes effect at the open of session D, after the decision on D−1's data, needs the same rescale for the order price as 0015 applies to stops. The 0028 build handles it.
- Stored windows such as `high_5d` are described two ways in `fields.json`, as #114 noted: as the highest split-adjusted high (`daily_metrics`) and as the highest `closeadj` (`screener_price_tech_daily`). Their basis must be settled before a pivot from them is converted. `screener.py` tags them `split_adjusted`.
