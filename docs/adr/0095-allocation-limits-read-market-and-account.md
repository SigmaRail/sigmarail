# 0095. Allocation limits can read the market, the regime and the account, and allocation can set a minimum weight

- **Status:** Proposed
- **Date:** 2026-12-09
- **Context doc:** [contracts.md](../architecture/contracts.md), Portfolio allocation; `allocation.py`, `runtime.py` (`allocate`, `allocation_limit`). Supersedes the proposed [0076](0076-allocation-limits-read-market.md), whose rules 1–4 it carries with `acct` added. Refines [0013](0013-portfolio-allocation.md) ("all limits are expressions") and [0045](0045-group-limits.md) rule 1, which allow only literals and `param` today. Builds on [0033](0033-market-regime-and-drawdown-pause.md) (`mkt`, `regime`), [0091](0091-account-risk-and-results-facts.md) (account facts) and [0073](0073-max-weight-overflow.md) (overflow). Issues #644, #761, #773.
- **Need:** #33 M3, the all-slots MVP (#267), through the Portfolio and Risk rule design passes:
  - **#773 D1, and #644's quant review:** `max_exposure` and `max_positions` can't follow the regime. The 0033 pause is all or nothing.
  - **#773 D2 and #761 E3:** the exposure ceiling can't follow the account, for example lower after a drawdown from the high-water mark, or higher after wins.
  - **#773 A6:** a candidate that `overflow: scale`, room or a group limit shrinks can come out as a token position. A minimum checked in the sizing expression runs before allocation, so it can't catch this.
- **Cost:** none stored. Spec limit checks (four limits, `check_groups`, one optional setting), generated documents, an example, the runtime's limit evaluation in `allocate` and `allocation_limit`, one allocation step, focused tests, and Studio's allocation editor.

## Decision

1. **Limits may read `mkt`, `regime` and `acct`.** `max_positions`, `max_weight`, `max_exposure`, `cash_buffer` and each group limit's `max_positions` and `max_weight` (0045) are number expressions over literals, `param`, `mkt`, `regime` (when the document declares one, 0033) and `acct`.
   - `row`, `cand`, `pos`, `sym` and `grp` stay out: they are per symbol, and a limit is one number per decision.
   - `acct.slots_free` stays out, because it is computed from `max_positions`. Check refuses it in any limit.
2. **Same values as the rules.** A limit reads the values the decision's rules read: the market row, the regime state, and the account as it stood at the start of the decision, before this decision's orders. Limits are evaluated once per decision, before allocation, so `acct.slots_free` and allocation agree. The trace's `limits` keeps the evaluated numbers, as today.
3. **An unknown limit stops the run** (0076 rule 3). If a limit evaluates to unknown (0003), the run stops with the date and the limit's path, for example on a data date with no market row, or a `week_return` before its anchor (0091). A stand-in would be the platform's choice. An author who wants a fallback writes it with `coalesce(…)` or `if(is_known(…), …, …)`.
4. **Holdings aren't reduced** (0013). A limit that falls below current holdings doesn't trim them. An author who wants exposure cut writes a rule that reads `acct.invested_weight`, for example with `exit_fraction`.
5. **`min_weight`, optional.** After the allocation steps, an entry or an increase whose final weight is below `min_weight` is skipped. A skipped entry isn't opened. A skipped increase leaves the holding at its current weight.
   - The decision is recorded as `skipped` with the reason `below_min_weight`, and the trace shows the weight it would have had.
   - The room it frees isn't re-offered to other candidates at this decision; it stays cash. Re-running the allocation would be the platform choosing a second pass the author didn't write.
   - It never trims a holding and never applies to `exit`.
   - It is a number expression over the same namespaces as the other limits. Leaving it out means no minimum, so every existing document keeps its meaning.

Examples:
- `"max_exposure": min(param.max_exposure, max(param.min_exposure, regime.score))`
- `"max_exposure": if(acct.equity / acct.high_water_equity - 1 < -param.dd_step, param.reduced_exposure, param.max_exposure)`
- `"min_weight": 0.02`

## Why

Each limit is already an expression, so widening its namespaces adds no node and no default (principles 2–3). The author gets a stepped or scaled exposure where 0033 gives only a pause. Adding `acct` here rather than in a second record keeps one rule for what a limit reads. A minimum after the allocation is the one check that can see the final weight. It is a setting rather than a rule because no rule runs after allocation.

Rejected:
- **Scaling each `target_weight` by `regime.score` in a Portfolio rule:** it works for sizing, but can't move `max_positions` or `max_exposure`.
- **A default fallback for an unknown limit,** such as the `param` value: the document doesn't state it.
- **Re-offering the room a `min_weight` skip frees:** it is a second allocation pass. It can be added later if a decision needs it.
- **Reading `acct` after this decision's orders:** those orders haven't filled, so the values would be forecasts.

## Consequences

- **No saved document changes meaning.** Limits that read only `param` evaluate as before, and `min_weight` is optional. This adds to the allocation surface (0066 rule 4).
- **Spec:**
  - the namespaces `check_expr` allows for the four limits and `check_groups`, with `acct.slots_free` refused;
  - `Allocation.min_weight`, with its text (0082);
  - the `below_min_weight` reason;
  - generated documents and an example.
- **Runtime:** `allocate` and `allocation_limit` receive the decision's `param`, `mkt`, `regime` and `acct` values. `allocation_limit` names the limit when it is unknown, as `allocate` does. The `min_weight` step runs last. Focused tests:
  - a regime-scaled `max_exposure`;
  - an `acct`-based `max_exposure`;
  - an unknown limit stopping the run;
  - `acct.slots_free` refused;
  - a scaled candidate skipped below `min_weight`, with its room left as cash;
  - an increase skipped below `min_weight`, with its holding unchanged.
- **Studio:** the allocation editor offers `mkt`, `regime` and `acct` fields and `min_weight`. MCP: `set_allocation` takes `min_weight`.
- **Index:** 0076 is superseded by 0095. 0013 and 0045 are refined by 0095.
