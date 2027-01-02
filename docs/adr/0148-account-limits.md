# 0148. A person may state account limits when starting a paper deployment; they stop buys, and never choose trades

- **Status:** Proposed
- **Date:** 2026-12-25
- **Context doc:** [principles.md](../architecture/principles.md) (1, 3, 4, 6, 8), [product-spec.md](../architecture/product-spec.md) (answer 7)
- **Need:** the owner's request of 2026-12-25, quoted in this record's pull request. It isn't needed for a first paper run (#33 M3); the owner decides when it is built.
- **Cost:** three questions in Studio's start form, a small file beside the deployment's code, and two more values in its saved state, the peak and any stop. No ClickHouse table, populate time or market data.

## What the owner is asked to change

- **Answer 7:** "There is no global override layer" (also [0056](0056-v1-scope-intraday-timing-and-snaptrade.md) rule 5). These limits are a narrow exception: they can stop a buy, for one deployment, because its owner said so.
- **Principles 1 and 4:** behaviour comes only from the document, and the runtime decides only what is physically forced. Add to principle 4: "It also obeys the account limits a person states on a deployment, and a person's instruction to stop buying. Both can only stop buys."
- **Principle 8:** setting or changing a limit, and resuming, are done in Studio by a person, not through SigmaRail MCP. They join starting and selling in [0146](0146-connected-app-permissions.md) rule 6.

## Decision

1. **Three limits.** The person states a value or "no limit" for each when starting the deployment. There is no default ([0007](0007-explicit-run-settings.md)).

   | Limit | Measured at the decision | When it would be passed |
   |---|---|---|
   | Largest position | shares held, plus open and proposed buys of that ticker, at the last close ÷ `acct.equity` | that buy is skipped whole, never made smaller |
   | Orders in one decision | every buy and sale the decision proposes; protective stops aren't counted | none of its buys is sent, and buying stops |
   | Fall from the peak | the fall in `acct.equity` from its highest value at any decision since the start or the last resume; the first decision sets the first peak | none of its buys is sent, and buying stops |

2. **"Buying stops" means only that.** No new buy is sent, and a resting buy is cancelled if the broker still allows it. Sales, trims and protective stops carry on. Nothing is sold because of a limit; a person who wants out uses stop-and-sell ([0100](0100-paper-deployment-hosting.md)).
3. **Buying can also be stopped by hand**, at any time, with the same effect. As with stopping a deployment today, any member may do it, in Studio or through SigmaRail MCP. Only someone who may start the deployment sets limits or resumes.
4. **Buying stays stopped until a person resumes it, with a reason.** The stop is saved before any order of that decision is sent, and it survives a restart. Each resume names the stop it clears, so an old one can't clear a newer stop. Resuming starts a new peak from the next decision's equity.
5. **A skipped buy never reaches the strategy's order book.** It is traced and skipped like an order without a price ([0042](0042-unpriced-symbols.md) rule 3), with the limit, its value and the measured value. It doesn't read as `rejected`, which keeps its one meaning: too little buying power. The strategy may propose the buy again at its next decision, but a rule that fires only once has already fired.
6. **Unknown means no buying.** If the limits, the equity, the saved peak or a proposed buy's price can't be read, or a deployment that has decided before has lost its saved state, that decision's buys are skipped and an alert says why.
7. **A limit can be changed while the deployment runs**, from its next decision. The change is kept with who, when and why. It never resets the peak and never clears a stop. A new deployment starts its own peak.
8. **The check runs in the deployment's container**, after every order of the decision is sized and before any is recorded or sent, in a module no strategy document can reach. The container can't call the backend ([0099](0099-live-session-inputs.md) rule 1), so the runner writes the limits, and any stop or resume, to a file in the deployment's folder. The container reads it at each decision and at its check every minute. Studio and SigmaRail MCP both serve the limits, the latest measurements and any stop.

**Paper accounts only.** Real money needs its own record, which must first say how deposits and withdrawals are kept out of the peak.

## Why

A strategy's own drawdown rule ([0033](0033-market-regime-and-drawdown-pause.md)) can't protect against a fault in that strategy, and Risk's signed limits ([0036](0036-risk-sign-off.md)) stop nothing. In the Knight Capital case one account had a $2 million limit that no control enforced ([SEC order](https://www.sec.gov/files/litigation/admin/2013/34-70694.pdf)).

We compared trading engines, brokers, futures-account products and [industry guidance](https://www.finra.org/rules-guidance/notices/15-09). Many separate "may only reduce" from "stopped". They disagree on selling everything at a limit; we don't, because that chooses trades. Some drawdown models forget after acting, and users report the strategy buying straight back. Rule 4 prevents that.

Rejected:
- **Limits in the strategy document:** a fault or an edit there would remove the protection.
- **Total invested:** it would block a fully invested strategy's replacement buys.
- **One-session loss:** with one decision a day, the fall from the peak covers it.
- **Approving orders before they are sent:** a separate decision, not useful until an alert reaches the person in time.

## Consequences

- Deployments already running keep their code, so limits begin with the next start.
- The decision timeline ([0101](0101-decision-timeline.md)) gains "stopped by an account limit" as a named difference, in the pull request that builds this.
- The decision step marks each order submitted as it builds it today; the build separates sizing from marking.
- Tests cover each limit, a restart while stopped, lost state, an unreadable file, an old resume, a split and a partial fill.
