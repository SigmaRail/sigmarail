# 0045. Allocation can cap positions and weight per group, such as a sector

- **Status:** Accepted (2026-12-01, #158), by the Lead under the owner's standing rule
- **Date:** 2026-12-01
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), section 4.6. Refines [0013](0013-portfolio-allocation.md), including its "every field is required" for this one field. Builds on 0003, 0028 (resting entries count), 0041 (held rows carry query fields) and the proposed 0044 (increases to holdings), which must be accepted first. Build sequence on #142, step 2d.

## Decision

1. **`groups`, a new allocation field:** a non-empty list of limits, each `{by, max_positions, max_weight, overflow}`.
   - `by` names a string field that must be one of the Universe query's `fields`, for example `sector`, and each `by` appears once. Otherwise it is a diagnostic (0027). So the capture holds it for members and held non-members (0014, 0041).
   - `overflow` is the author's choice for a candidate that exceeds the group's `max_weight`: `skip` it, or `clip` it to the room left.
   - The limits are expressions over the same namespaces as 0013's limits (literals and `param`). A limit that shouldn't bind is written large.
2. **Absent means no group limits.** This is the only optional allocation field, an exception to 0013's "every field is required". An empty list is invalid: omit the field instead, so a document has one canonical form. Existing documents, their content hashes and their Risk sign-offs (0036) stay valid.
3. **What allocation enforces:** the author's limits, applied to targets.
   - Increases to holdings come first (0044). They count toward group weight only, since they add no position, and are capped by the room left in the group.
   - Then new candidates, in 0013's order, at their target after the per-name `max_weight` cap. A candidate that would breach its group's `max_positions` is skipped. One that would breach `max_weight` follows the limit's `overflow`. Either way the reason is `group_limit`, and later candidates are still considered.
   - The rest then go through `max_positions`, `max_exposure` and the document's `overflow` as before. `scale` only lowers weights.
   - Resting entries count as if filled (0028 rule 5).
   - Allocation doesn't reduce holdings, as in 0013.
   - A symbol whose `by` value is unknown (0003) is outside every group: no group limit constrains it.
4. **Facts for rules.** For each limit, Portfolio and Risk rules can read `grp.<by>_positions` and `grp.<by>_weight`: holdings and their current weights in the symbol's group before this decision's targets. They are unknown when `by` is unknown. Other slots can't read `grp`. `<by>` keeps its source name (0021), and the suffixes are coined. Authors choose the rest with rules:
   - trim a holding when its group is over a limit: `grp.sector_weight > param.sector_cap` → `exit_fraction`;
   - keep out candidates whose group is unknown: add `is_known(row.sector)` to the entry rule.
5. **Editing:** `set_allocation` with field `groups` replaces the whole list, and `null` removes it (0026 rule 5).
6. **"Top N per sector"** is `{by: sector, max_positions: N, max_weight: 1}` with the existing `order_by`.

## Why

Every #114 Risk sign-off noted that allocation can't cap a sector, so the Validator has to report concentration after the fact. Following the owner's rule, the record states the author's limit and exposes the facts. What happens to holdings over a limit, or to unknown groups, is left to the author's rules. Legacy strategies had `top_n_per_sector`. Rejected alternatives:
- Portfolio rules alone, which see one symbol at a time and can't hold a place in allocation;
- `acct` per-group aggregates, which need map-valued fields;
- a required `groups`, which would change every saved document's hash and void signed versions.

## Consequences

- Spec allocation model and `edits.py`: blank documents, items and merge treat `groups` as optional. The `grp` fields come from a field catalog derived from the document, like `row`'s. Runtime `allocation.py`, its decision reasons, generated schemas and Studio's allocation editor also change.
- When accepted, the index marks 0013 as refined by 0045.
- Risk can state a sector limit that allocation enforces, not just one the Validator reports.
