# 0045. Allocation can cap positions and weight per group, such as a sector

- **Status:** Proposed
- **Date:** 2026-12-01
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), section 4.6. Refines [0013](0013-portfolio-allocation.md), including its "every field is required" for this one field. Builds on 0003, 0028 (resting entries count) and 0041 (held rows carry query fields). Build sequence on #142, step 2d.

## Decision

1. **`groups`, a new allocation field:** a non-empty list of limits, each `{by, max_positions, max_weight}`.
   - `by` names a string field that must be one of the Universe query's `fields`, for example `sector`. Otherwise it is a diagnostic (0027). So the capture holds it for members and held non-members (0014, 0041).
   - The limits are expressions over the same namespaces as 0013's limits (literals and `param`). A limit that shouldn't bind is written large.
2. **Absent means no group limits.** This is the only optional allocation field, an exception to 0013's "every field is required". An empty list is invalid: omit the field instead, so a document has one canonical form. Existing documents, their content hashes and their Risk sign-offs (0036) stay valid.
3. **How allocation applies it,** in 0013's order of candidates:
   - holdings count toward their group first, and a group limit never cuts a holding (rules do that);
   - a new candidate is checked at its target after the per-name `max_weight` cap;
   - if it would push its group past `max_positions` or `max_weight`, that candidate alone is skipped, with status `skipped` and reason `group_limit`; later candidates are still considered, whatever `overflow` says;
   - the remaining candidates then go through `max_positions`, `max_exposure` and `overflow` as before, and `scale` only lowers weights, so group limits still hold;
   - resting entries count as if filled (0028 rule 5).
4. **Unknown groups** (0003): a candidate whose `by` value is unknown is skipped (reason `group_unknown`), because its limit can't be checked. A holding with an unknown group counts toward no group.
5. **Editing:** `set_allocation` with field `groups` replaces the whole list, and `null` removes it (0026 rule 5).
6. **"Top N per sector"** is `{by: sector, max_positions: N, max_weight: 1}` with the existing `order_by`.

## Why

Every #114 Risk sign-off noted that allocation can't cap a sector, so the Validator has to report concentration after the fact. Legacy strategies had `top_n_per_sector`. Rejected alternatives:
- Portfolio rules, which see one symbol at a time;
- `acct` per-group aggregates, which need map-valued fields;
- a required `groups`, which would change every saved document's hash and void signed versions.

## Consequences

- Spec allocation model and `edits.py`: blank documents, items and merge treat `groups` as optional. Runtime `allocation.py` and its decision reasons, generated schemas, and Studio's allocation editor also change.
- Risk can state a sector limit that allocation enforces, not just one the Validator reports.
