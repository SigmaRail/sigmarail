# 0076. Allocation limits can read the market and the regime

- **Status:** Superseded by [0095](0095-allocation-limits-read-market-and-account.md) (2026-12-09), which carries these rules and adds `acct` and `min_weight`.
- **Date:** 2026-12-08
- **Context doc:** [contracts.md](../architecture/contracts.md), Portfolio allocation. Refines 0013 ("all limits are expressions") and 0045 rule 1, which limit them to literals and `param`. Builds on 0033 (`mkt`, `regime`). Issue #644.
- **Need:** #33 M3, the all-slots MVP (#267): its Risk slot has a "regime or drawdown pause (0033)", which is all or nothing. The quant review (#644) found that exposure can't follow the regime, for example lowering `max_exposure` in a correction, because limits are evaluated with `param` only (`runtime.py:345`, `:517`; `document.py:547`, `:390`).
- **Cost:** none stored; the Spec's limit checks (four limits and `check_groups`), generated documents, an example, the runtime's limit evaluation in `allocate` and `allocation_limit`, Studio's allocation field picker, and one new way for a run to stop (rule 3)

## Decision

1. **Limits may read `mkt` and `regime`.** `max_positions`, `max_weight`, `max_exposure`, `cash_buffer` and each group limit's `max_positions` and `max_weight` (0045) are number expressions over literals, `param`, `mkt`, and `regime` when the document declares a regime (0033), as rules may. Other namespaces stay out: `row`, `cand`, `pos` and `grp` are per symbol, and `acct` is left for a record that needs it.
2. **Same values as the rules.** A limit reads the decision's market row and regime state, the values every rule reads in that decision. `max_positions` is evaluated once per decision, so `acct.slots_free` and allocation agree. The trace's `limits` keeps the evaluated numbers, as today.
3. **An unknown limit stops the run.** If a limit evaluates to unknown (0003), for example when the data date has no market row, the run stops with the date and the limit's path. Today only `allocate` names the limit (`allocation.py:187`); `allocation_limit` (`runtime.py:517–520`) must do the same. There is no number to enforce, and any stand-in would be the platform's choice. An author who wants a fallback writes it: `coalesce(mkt.<field>, param.<value>)`, or `if(is_known(…), …, …)`.
4. **Holdings aren't reduced.** A limit that falls below current holdings doesn't trim them (0013). An author who wants exposure cut writes a Portfolio or Risk rule that reads `acct.invested_weight` and `regime`, for example `exit_fraction`.

Example: `"max_exposure": min(param.max_exposure, max(param.min_exposure, regime.score))`.

## Why

Each limit is already an expression, so the change widens the namespaces and adds no node, field or default (principles 2–3). It gives the author a stepped or scaled exposure where 0033 gives only a pause. Rejected alternatives:
- a Portfolio rule that scales each `target_weight` by `regime.score`, which works for sizing but can't move `max_positions` or `max_exposure`;
- a default fallback for an unknown limit, such as the `param` value, which the document doesn't state.

## Consequences

- No saved document changes meaning: limits that read only `param` evaluate as before. This adds to the allocation surface and needs no owner yes (0066 rule 4).
- Spec: `check_expr` namespaces for the four limits and `check_groups`, generated documents, and an example. Runtime: `allocate` and `allocation_limit` receive the decision's `param`, `mkt` and `regime` values. Studio: the allocation editor offers `mkt` and `regime` fields. MCP: `set_allocation` is unchanged.
- Index: 0013 and 0045 are refined by 0076.
