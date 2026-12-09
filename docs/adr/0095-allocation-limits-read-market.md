# 0095. Allocation limits can read the market and the regime

- **Status:** Accepted (2026-12-09), by the Lead (ADR 0065 rule 8): additions only. Scope-critic and spec-checker were clean once `acct` in limits and a `min_weight` setting were split out as LATER (see Why).
- **Date:** 2026-12-09
- **Context doc:** [contracts.md](../architecture/contracts.md), Portfolio allocation; `allocation.py`, `runtime.py` (`allocate`, `allocation_limit`). Supersedes the proposed [0076](0076-allocation-limits-read-market.md) with its rules corrected against the code. Refines [0013](0013-portfolio-allocation.md) ("all limits are expressions") and [0045](0045-group-limits.md) rule 1, which allow only literals and `param` today. Builds on [0033](0033-market-regime-and-drawdown-pause.md) (`mkt`, `regime`). Issues #644, #773.
- **Need:** #33 M3, the all-slots MVP (#267). `max_exposure` and `max_positions` can't follow the regime, because the 0033 pause is all or nothing. The quant review (#644), the Portfolio pass (#773 D1, gap rank 2) and the Risk pass (#761 E5) all point at it.
- **Cost:** none stored. The namespaces Check allows for the four limits and `check_groups` (`document.py`), generated documents, an example, the runtime's limit evaluation in `allocate` and `allocation_limit`, focused tests, and Studio's allocation editor.

## Decision

1. **Limits may read `mkt` and `regime`.** `max_positions`, `max_weight`, `max_exposure`, `cash_buffer` and each group limit's `max_positions` and `max_weight` (0045) are number expressions over literals, `param`, `mkt`, and `regime` when the document declares a regime (0033), as rules may. `row`, `cand`, `pos`, `sym` and `grp` stay out, because a limit is one number per decision. `acct` stays out until its own record (see Why).
2. **Same values as the rules.** A limit reads the decision's market row and regime state, the values every rule reads in that decision. `max_positions` is evaluated before Alpha (for `acct.slots_free`) and again in allocation. Both use the same values, so they agree. The trace's `limits` keeps the evaluated numbers, as today.
3. **An unknown limit stops the run.** If a limit evaluates to unknown (0003), for example on a data date with no market row, the run stops with the date and the limit's path. `allocate` already does this. `allocation_limit` (`runtime.py`) must name the limit too. A stand-in would be the platform's choice. An author who wants a fallback writes it with `coalesce(mkt.<field>, param.<value>)` or `if(is_known(…), …, …)`.
4. **Whole numbers stay whole.** `max_positions` and a group's `max_positions` must still evaluate to a whole number, or the run stops as today. An author scaling them by the regime writes `floor(…)`.
5. **Holdings aren't reduced** (0013). A limit that falls below current holdings doesn't trim them. An author who wants exposure cut writes a Portfolio or Risk rule that reads `acct.invested_weight` and `regime`, for example with `exit_fraction`.

Example, with a declared regime: `"max_exposure": min(param.max_exposure, max(param.min_exposure, regime.score))`.

## Why

Each limit is already an expression, so the change widens its namespaces and adds no node, field or default (principles 2–3). It gives the author a stepped or scaled exposure where 0033 gives only a pause.

Split out as LATER by the scope-critic:
- **`acct` in limits** (#773 D2, #761 E3). Risk per trade can already follow `acct.drawdown` in the sizing expression. Only the exposure ceiling can't, and the facts a ceiling would step on (`acct.high_water_equity`, wins since a turn) aren't built yet. It returns as its own record when a build needs a drawdown-stepped ceiling. That record must keep `acct.slots_free` out, because it is computed from `max_positions`.
- **A minimum weight after allocation** (#773 A6). It catches a token position left by `overflow: scale`, room or a group limit. It ranks third in #773, and a minimum in the sizing expression covers the unscaled cases.

Rejected:
- **Scaling each `target_weight` by `regime.score` in a Portfolio rule:** it works for sizing, but can't move `max_positions` or `max_exposure`.
- **A default fallback for an unknown limit,** such as the `param` value: the document doesn't state it.

## Consequences

- **No saved document changes meaning.** Limits that read only `param` evaluate as before. This adds to the allocation surface (0066 rule 4).
- **Spec:** Check allows `mkt`, and `regime` when the document declares one, in the four limits and `check_groups`. Generated documents and an example are updated.
- **Runtime:** `allocate` and `allocation_limit` receive the decision's `param`, `mkt` and `regime` values, and `allocation_limit` names an unknown limit. Focused tests:
  - a regime-scaled `max_exposure`;
  - a `floor`ed regime-scaled `max_positions`;
  - an unknown limit stopping the run with its path.
- **Studio:** the allocation editor offers `mkt` and `regime` fields. MCP's `set_allocation` is unchanged.
- **Index:** 0076 is superseded by 0095. 0013 and 0045 are refined by 0095.
