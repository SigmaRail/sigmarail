# 0044. Positions record their entries, so adds can be written as rules

- **Status:** Proposed
- **Date:** 2026-12-01
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), section 4.5. Refines [0012](0012-strategy-state.md) (`pos` fields, the `r` definition and "no tranches"). Builds on 0013 and 0040. Build sequence on #142, step 2c.

## Decision

1. **New `pos` fields.** An entry is a fill that increases the position, including the first.

   | Field | Meaning |
   |---|---|
   | `entry_count` | number of entries |
   | `first_entry_price`, `last_entry_price` | raw fill price of the first and latest entry (0015) |
   | `sessions_since_entry` | sessions since the latest entry |
   | `last_entry_setup` | `cand.setup` of the latest entry (0040); `pos.entry_setup` stays the first |

   Trims don't change them. A full close clears them (0012 resets). Live deployments persist them (0012).
2. **`entry_price` stays the average cost.** `return` and `weight` are unchanged.
3. **`r` is measured from the first entry:** `(last_price − first_entry_price) ÷ (first_entry_price − initial_stop)`. With one entry this equals 0012's definition. With adds, R no longer drifts as the average cost rises.
4. **An add is an ordinary target increase.** A Portfolio `target_weight` above a holding's current weight buys the difference. Allocation (0013) applies its caps to the increase as it does to a new candidate. There is no tranche object, and the position stays one aggregate. 0012's "no tranches" remains true for exits.
5. **Recipe for pyramiding:**
   - an Alpha rule with setup `add` fires when `pos.is_open`, `pos.entry_count < param.max_entries`, `pos.sessions_since_entry ≥ 1`, and `row.closeunadj ≥ pos.last_entry_price × (1 + param.add_step)`;
   - a Portfolio rule for `cand.setup = "add"` sets `target_weight = min(param.max_weight, pos.weight + param.add_weight)`.

## Why

Legacy pyramid phases added at a step above the last entry, held for a day first. Version 3 can raise a target, but no field records the last entry. 0012's `r` uses the average cost, so every add moves R and with it any stop or scale-out written in R. Measuring from the first entry keeps R on the original risk unit, as traders do. Rejected: tranche objects per entry, which turn one position into several and complicate state, reconciliation and reporting.

## Consequences

- Spec state fields, runtime `state.py` and the 0012 reconciliation fields. Generated schemas and the authoring tool list them.
- A re-run of a strategy that adds to positions can differ wherever it reads `pos.r`. Strategies without adds are unchanged.
