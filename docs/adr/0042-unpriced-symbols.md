# 0042. A symbol with no bar on the data date takes no new target; a holding keeps its position

- **Status:** Proposed
- **Date:** 2026-12-01
- **Context doc:** none; amends the timing rule of [0015](0015-timing-price-basis-stops.md) ("stale data is never used"). Builds on 0013 and 0014. Implemented by PR #139 (issue #138).

## Decision

1. **A candidate with no bar takes no target.** A candidate that isn't held and has no raw close on the decision's data date is dropped before its Portfolio rules run. It spends no `once` rule. Allocation (0013) gives its place to priced candidates and lists it as `skipped`. Its insight stays live, so the next decision considers it again.
2. **A holding with no bar keeps its position.** Its quantity, stop and state stay as they are, and its Portfolio and Risk rules don't run that session. Other symbols decide normally. Account totals (`acct`) value it at its last raw close, as LEAN does, and the trace flags that value as stale. No order can fill for it without a bar.
3. **No new data date, no decision.** A decision whose data date is the same as the previous decision's is skipped and recorded. An earlier data date is an error.
4. **Everything is traced.** Each skip, held-without-bar session and stale valuation appears in the run trace and is counted in the report.

## Why

A screener member can lack a LEAN bar on a day: the ticker was recycled (SATS in #138), halted or delisted. The runtime raised and the whole run failed. Pricing such a candidate from an older bar would use stale data (0015), so it is skipped. Skipping the whole session for one unpriced holding was rejected: a halted holding would then stop every other position's stops and exits for as long as the halt lasts.

## Consequences

- PR #139 implements rules 1, 3 and 4. Its harness skips the whole session when a holding has no bar, which differs from rule 2. Rule 2 needs a follow-up change.
- Holdings that stay unpriced (delistings) are left to corporate-action handling. No time limit is set here.
- The cause of #138, recycled tickers, remains data work under 0024.
