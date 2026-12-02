# 0045. Allocation can cap positions and weight per group, such as a sector

- **Status:** Proposed
- **Date:** 2026-12-01
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), section 4.6. Refines [0013](0013-portfolio-allocation.md). Builds on 0003, 0028 (resting entries count) and 0041 (held rows carry query fields). Build sequence on #142, step 2d.

## Decision

1. **`groups`, a new allocation field:** a list of limits, each `{by, max_positions, max_weight}`.
   - `by` is a string `row` field, for example `sector` or `industry`.
   - Both limits are expressions, so parameters can optimize them (0013). A limit that shouldn't bind is written large.
2. **It may be omitted, meaning no group limits.** This is the only optional allocation field. Existing documents, their content hashes and their Risk sign-offs stay valid.
3. **How allocation applies it,** after 0013's steps:
   - holdings count toward their group first, and a group limit never cuts a holding (rules do that);
   - a new candidate that would push its group past `max_positions`, or past `max_weight` at its target, is skipped and traced as `group_limit`, and the next candidate is considered;
   - resting entries count as if filled (0028 rule 5).
4. **Unknown groups** (0003): a candidate whose `by` value is unknown is skipped, because its limit can't be checked. A holding with an unknown group counts toward no group.
5. **Inputs:** `by` fields are read from the same rows as other fields: members, and held non-members (0041). The capture includes them (0014).
6. **"Top N per sector"** is `{by: sector, max_positions: N, max_weight: 1}` with the existing `order_by`.

## Why

Every #114 Risk sign-off noted that allocation can't cap a sector, so the Validator has to report concentration after the fact. Legacy strategies had `top_n_per_sector`. Rejected alternatives:
- Portfolio rules, which see one symbol at a time and can't count a group;
- `acct` per-group aggregates, which need map-valued fields and still leave the order of choice to rules;
- making `groups` required like the other fields, which would change every saved document's hash and void signed versions.

## Consequences

- Spec allocation model, edit operation `set_allocation` (`groups`), runtime `allocation.py`, generated schemas and Studio's allocation editor.
- Risk can state a sector limit that allocation enforces, not just one the Validator reports.
