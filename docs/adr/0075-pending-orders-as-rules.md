# 0075. Execution rules decide what happens to a pending order

- **Status:** Proposed
- **Date:** 2026-12-08
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), sections 4.6 and 4.7. Redefines the runtime's pending-order skip (`runtime.py:400`). Builds on 0012 (`order` state), 0028 (resting orders), 0042 (facts, not runtime skips), 0050 and 0072. Issue #630.
- **Need:** #33 M3, the all-slots MVP (#267) in paper trading. Its Execution row has "stops and exits as resting orders", and its Risk row sells a third at +2R. Today a symbol with a pending order is skipped before any Execution rule runs. So an author can't cancel or replace a pending order. A resting profit-target limit also shrinks the protective stop at decision time, so the shares it covers are unprotected until it fills.
- **Cost:** none stored; three `order` fields, two Execution actions, runtime changes, and a one-time migration of saved documents

## Decision

1. **Execution runs for every target, pending or not.** Rules read `order.is_pending` and `order.pending_quantity` (0012) and three new fields: `order.pending_type` (`market`, `limit`, `stop`, `stop_limit`) and `order.pending_stop` and `order.pending_limit` (raw). Each is unknown when no order is pending. The protective stop is position state, not a pending order (0028 rule 3).
2. **Three outcomes, each written by the author:**

   | Action | Effect when an order is pending | With none pending |
   |---|---|---|
   | `keep_order` | leave it; place nothing | nothing |
   | `cancel_order` | cancel it; place nothing | nothing |
   | `order` (0028) | replace it: cancel, then place the new order sized against held shares | place it |

   All are traced. 0072's coverage counts `keep_order` and `cancel_order` as matching, like `order`.
3. **What the runtime forces.**
   - One working order per symbol, besides the protective stop. A replacement is placed only after the cancel is confirmed. If the old order fills first, the new one is not placed, and the trace says `replace_filled`. The next decision decides again.
   - Long only: sells never exceed held shares. A resting sell order and the protective stop over the same shares are one-cancels-other. Both rest for their full quantity, and a fill of one reduces or cancels the other. In one bar, 0028 rule 4 decides which filled. The stop is no longer shrunk at decision time.
4. **Migration (needs the owner's yes).** When this is built, a one-time migration adds a first Execution rule, `order.is_pending` → `keep_order`, to every saved version 3 document and Spec example. It also adds the rule to the methods. Each then states today's skip, and the runtime keeps no default.

## Why

Skipping a symbol with a pending order is a runtime choice, not a physical limit (principle 4). The same skip moved to rules in 0042. With day orders (0028, 0074), an order is pending at a decision only when the market hasn't traded it: a halted symbol's market order (0042), or a live order the broker hasn't closed yet. Then the author may want to wait, cancel, or re-price it. OCO follows from long-only positions: a sell limit and a stop can't both sell the same shares. Rejected: keeping the skip and adding facts, which leaves cancel and replace unwritable.

## Consequences

- Spec: the fields, the two actions in Execution only, the coverage update to 0072's check, and regenerated documents and LEAN subset. Runtime: remove the skip, cancel then replace, and OCO with the protective stop. Synthetic tests: halted market order kept, cancelled and replaced; a profit limit and a stop in one bar; a replace that fills first.
- Section 4.7's Portfolio pattern ("buy when no order is pending") is unchanged.
- **Owner's yes needed** (ADR 0066): this redefines the runtime's pending skip as an author rule, the kind of change contracts.md cites with 0042. The fallback without it adds only the facts of rule 1 and keeps the skip.
