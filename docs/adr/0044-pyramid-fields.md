# 0044. Positions record their entries, so adds can be written as rules

- **Status:** Accepted (2026-12-01, #157), by the Lead under the owner's standing rule
- **Date:** 2026-12-01
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), section 4.5. Adds `pos` fields, as 0012 requires; 0012's fields, `r` included, are unchanged. Refines 0013 for increases to holdings. Builds on 0015 and 0040. Build sequence on #142, step 2c.

## Decision

1. **New `pos` fields.** An entry is one order that increases the position. Partial fills of that order count once, at the order's average fill price.

   | Field | Meaning |
   |---|---|
   | `entry_count` | number of entries |
   | `first_entry_price`, `last_entry_price` | raw price of the first and latest entry (0015) |
   | `sessions_since_entry` | sessions since the latest entry |
   | `last_entry_setup` | `cand.setup` of the latest entry (0040); `pos.entry_setup` stays the first |

   - Trims don't change these fields, and a full close clears them (0012 resets).
   - A split rescales the two prices by the split factor, like `entry_price` (0015).
   - Live deployments persist and reconcile the fields with the rest of `pos` (0012).
   - A position with no recorded entries, because it was opened before these fields or adopted from the broker, starts with `entry_count` 1, both prices = `entry_price`, `sessions_since_entry` = `days_held`, and `last_entry_setup` = `entry_setup`. An entry with no insight behind it has an unknown setup.
2. **`entry_price` stays the average cost.** `return` and `weight` are unchanged.
3. **R stays as defined in 0012, on average cost.** An author who wants R on the first entry writes it:
   - `(pos.last_price − pos.first_entry_price) ÷ (pos.first_entry_price − pos.initial_stop)`, as a `def`;
   - 0028's `attach_stop` sets `initial_stop` at the first entry.
4. **An add is a holding's target increase, inside the author's limits.**
   - 0013 keeps holdings first, and their increases come with them, before new candidates. Several increases are ordered by the document's `order_by`, then `ticker`.
   - Each increase is capped by `max_weight` and by the room left under `max_exposure` and `cash_buffer`. The trace records any reduction. Today only `max_weight` applies (`allocation.py`), a gap in 0013 that this record closes.
   - New candidates then share what is left, as before. An increase doesn't count against `max_positions`.
   - Whether to add at all, or only when it fits whole, is the author's rule. It can read `acct.invested_weight`, `acct.cash_pct` and `acct.slots_free`.
   - There is no tranche object, so 0012's "no tranches" stays true.
5. **Recipe for pyramiding:**
   - an Alpha rule with setup `add` fires when `pos.is_open`, `pos.entry_count < param.max_entries`, `pos.sessions_since_entry ≥ 1`, and `row.closeunadj ≥ pos.last_entry_price × (1 + param.add_step)`;
   - a Portfolio rule for `cand.setup = "add"` sets `target_weight = min(param.max_weight, pos.weight + param.add_weight)`.

## Why

Legacy pyramid phases added at a step above the last entry, held for a day first. Version 3 can raise a target, but no field records the last entry. 0012's `r` uses the average cost, so every add moves it. The record gives authors the inputs to choose their R instead of choosing it for them (the owner's rule: facts from the platform, choices in rules). Adds that skip the exposure and cash limits would breach limits the author set. Keeping 0013's holdings-first order leaves the choice between adding and buying new names to the author's rules. Rejected: tranche objects per entry, which turn one position into several for state, reconciliation and reporting.

## Consequences

- Spec state fields, runtime `state.py` (fill and split), the order-to-insight link that `last_entry_setup` needs, and `allocation.py` for increases. Generated schemas and the authoring tool also change.
- When accepted, the index marks 0013 as refined by 0044: the limits apply to increases to holdings.
- Re-runs of strategies that add can differ where an add exceeded `max_exposure` or `cash_buffer`. Strategies without adds are unchanged.
