# 0042. A symbol with no bar on the data date takes no new target; a holding keeps its position

- **Status:** Proposed
- **Date:** 2026-12-01
- **Context doc:** none. Amends [0015](0015-timing-price-basis-stops.md) (timing: "stale data is never used") and [0013](0013-portfolio-allocation.md) (rules run for holdings). Builds on 0003, 0006, 0014 and 0033. Needed by PR #139 (issue #138).

## Decision

"No bar" means the runtime has no completed bar for the symbol on the decision's data date, whatever the capture holds. It covers gaps the pre-run coverage check (0003) didn't catch, such as a recycled ticker or a halt. The run continues, and the report lists each gap as a data-quality finding.

1. **A candidate with no bar takes no target.** A candidate that isn't held is dropped before its Portfolio rules run, so it spends no `once` rule. Allocation (0013) gives its place to priced candidates, and the allocation decisions record it as `skipped`. Its insight stays live, and the next decision considers it again.
2. **A holding with no bar keeps its position.** This is an exception to 0013, which runs rules for every holding.
   - Its Portfolio and Risk rules don't run that session, which has the effect of no match (0006). No `once` rule is spent and no order is placed for it.
   - `days_held` advances. `highest_price`, `lowest_price` and `last_price` don't.
   - A resting stop already at the broker stays. A `decision_time` stop can't fire without a close (0015).
   - Other symbols decide normally.
3. **Valuation of that holding.** This is the one exception to 0015's stale-data rule. Account totals, including 0033's `peak_equity` and `drawdown`, value the holding at its last raw close, as LEAN does. Each such session is flagged in the trace. No rule reads that symbol's row.
4. **No new data date, no decision.** A decision whose data date equals the previous decision's is skipped and recorded. An earlier data date is an error.
5. **Reporting.** The trace records each skip, held session without a bar, and stale valuation. The report counts them. The capture (0014) is unchanged: it holds inputs, not decisions.

## Why

A screener member can lack a LEAN bar: SATS in #138 was a recycled ticker. The runtime raised, and the whole run failed. Pricing a new candidate from an older bar would use stale data, so it is skipped. Skipping the whole session for one unpriced holding, as the harness on main does (`lean_algorithm.py`), was rejected: a halted holding would freeze every other position's stops and exits for as long as the halt lasts. The cost is that a stale price can delay or hide a drawdown, so it is flagged and counted.

## Consequences

- PR #139 implements rules 1 and 4 and the trace part of rule 5. Rule 2 needs a change to the harness's whole-session skip, and the report counts in rule 5 still need to be built.
- When accepted, the index marks 0015 and 0013 as amended by 0042.
- A coverage check that compares the capture with LEAN's map files before a run is data work under 0024, as is the recycled-ticker cause.
