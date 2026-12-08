# 0079. Execution rules decide what happens to a pending order

- **Status:** Proposed
- **Date:** 2026-12-08
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), sections 4.6 and 4.7. Redefines the runtime's pending-order skip (`runtime.py:399–402`). Builds on 0012 (`order` state), 0028 (resting orders), 0042 (facts, not runtime skips), 0050 and 0072. Issue #630.
- **Need:** #33 M3, the all-slots MVP (#267) in paper trading. Its Execution row has "stops and exits as resting orders", and its paper run will meet orders the market hasn't traded by the next decision. Today a symbol with a pending order is skipped before any Execution rule runs, so an author can't keep, cancel or replace it by rule.
- **Cost:** none stored; three `order` fields, two Execution actions, a change to 0072's two checks, cancel-then-replace in the runtime and LEAN adapter, and a one-time migration of every saved version 3 document, example and method

## Decision

1. **Execution runs for every target, pending or not.** Rules read `order.is_pending` and `order.pending_quantity` (0012) and three new fields: `order.pending_type` (`market`, `limit`, `stop`, `stop_limit`) and `order.pending_stop` and `order.pending_limit` (raw). Each is unknown when no order is pending. The protective stop is position state (0015's `resting` stop, and 0028 rule 3's `attach_stop`), not a pending order.
2. **Three outcomes, each written by the author:**

   | Action | Effect when an order is pending | With none pending |
   |---|---|---|
   | `keep_order` | leave it; place nothing | nothing |
   | `cancel_order` | cancel it; place nothing | nothing |
   | `order` (0028) | replace it: cancel, then place the new order sized against held shares | place it |

   All are traced. This extends ADR 0072's two checks to the new actions and does not reopen 0072: a rule has at most one of the three, so `multiple_orders` counts all three, and coverage counts `keep_order` and `cancel_order` as matching, like `order`.
   - **Side and size.** `order.side` stays target shares minus held shares (0050 rule 2); a pending order is not netted. A replacement is sized against held shares, as if nothing were pending, and 0050 rule 3's `side_changed` applies unchanged.
   - **Allocation.** Allocation runs before Execution (0042 rule 3). A pending entry counts against the limits as a resting entry does (0028 rule 5) at the decision it is pending; a `cancel_order` takes it out from the next decision.
3. **What the runtime forces.**
   - One working order per symbol, besides the protective stop. A replacement is placed only after the cancel is confirmed. If the old order fills first, the new one is not placed, and the trace says `replace_filled`. The next decision decides again.
4. **Migration (needs the owner's yes).** When this is built, a one-time migration adds a first Execution rule, `order.is_pending` → `keep_order`, to every saved version 3 document and Spec example. It also adds the rule to the methods. Each then states today's skip, and the runtime keeps no default.

## Why

Skipping a symbol with a pending order is a runtime choice, not a physical limit (principle 4). The same skip moved to rules in 0042. With day orders (0028, 0078), an order is pending at a decision only when the market hasn't traded it: a halted symbol's market order (0042), or a live order the broker hasn't closed yet. Then the author may want to wait, cancel, or re-price it. Rejected: keeping the skip and adding facts, which leaves cancel and replace unwritable. Out of scope: a resting sell limit shrinks the protective stop at decision time (`_sync_protective_stops`), which leaves those shares unprotected; that is a separate issue against 0028 rule 4, which assumes both rest in one bar.

## Consequences

- Spec: the fields, the two actions in Execution only, the coverage update to 0072's check, and regenerated documents and LEAN subset. Runtime: remove the skip, and cancel then replace. Synthetic tests: a halted market order kept, cancelled and replaced; a replace whose old order fills first.
- Section 4.7's Portfolio pattern ("buy when no order is pending") is unchanged.
- **Owner's yes needed** (ADR 0066): this redefines the runtime's pending skip as an author rule, the kind of change contracts.md cites with 0042, and migrates saved documents. The fallback without it adds only the facts of rule 1 and keeps the skip.
- Scope critic: LATER. Pending orders are rare under day orders (0078), and #267 needs no cancel or replace yet. Accept when a strategy needs it, or with the owner's yes.
