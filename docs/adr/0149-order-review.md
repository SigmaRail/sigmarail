# 0149. Each paper decision shows its orders with their checks and fills; a person may ask to approve buys first

- **Status:** Proposed
- **Date:** 2026-12-25
- **Context doc:** [principles.md](../architecture/principles.md) (1, 6, 8), [system-architecture.md](../architecture/system-architecture.md)
- **Need:** #33 M3, paper trading "monitored in Studio" ([#346](https://github.com/SigmaRail/sigmarail/issues/346)); the owner's request of 2026-12-25, quoted in this record's pull request.
- **Cost:** no new table or market data; a few fields in the session record.

## Decision

1. **One list per decision.** For each order the decision proposed: buy or sell, shares, value, the position's weight before and after, the rule behind it (0084), and its result. The result is **sent**, **blocked** with the account limit and both numbers ([0148](0148-account-limits.md)), or **refused** by the runtime or the broker with the reason.
2. **The same row shows what happened next.** Shares filled, average price, the session's official opening price and the difference in dollars and percent, beside the slippage the approval run assumed. An order that didn't fill says so. The drift summary over many orders stays [#968](https://github.com/SigmaRail/sigmarail/issues/968)'s.
3. **Approval is a setting stated at the start.** The person chooses "send as decided" or "wait for my approval". There is no default.
4. **What waits is every buy in the decision, together.** Sales and protective stops are never held, so an unanswered request can't leave a position unprotected.
5. **Approve all the buys or send none.** One order can't be edited, dropped or forced past a limit. To change one, change the rule or the limit. Otherwise the account would follow a strategy nobody wrote or tested.
6. **No answer means not sent.** Approval closes at a fixed time before the opening-order cutoff. Unanswered buys expire, are recorded as **not approved**, and are never sent late. The strategy's rules read them as `rejected`.
7. **Limits are checked twice when buys wait:** when the list is made and again when it is approved.
8. **Reading is for both users and agents; approving is a person's, in Studio.** SigmaRail MCP serves the list and a link to approve it in Studio.

## Why

Institutional order systems put this step between target weights and the market: each order passes, warns or is rejected, and opens to show the rule it broke. It answers "what is it about to do, and why?", which today takes reading a session record.

Those systems also allow a logged override. We leave it out: an override makes the account differ from the tested strategy, one order at a time, and hides which rule was wrong. There is no "warn" result for the same reason; a limit either blocks or it doesn't.

Approval costs evidence. A session whose buys weren't approved differs from the backtest because of the person, so the decision timeline (0101) names it. "Send as decided" is the setting that tests a strategy.

## Consequences

- Rules 1 and 2 are useful alone and are built first. Rules 3 to 7 are a separate issue, after 0148.
- Waiting needs an alert the person sees before the cutoff. Without one, "wait for my approval" isn't offered.
- Live decisions at the close (0098) leave minutes, not half an hour, so approval isn't offered there.
