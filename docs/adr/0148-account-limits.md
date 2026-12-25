# 0148. A person states account limits on a deployment; they block orders or stop buying, and never choose trades

- **Status:** Proposed
- **Date:** 2026-12-25
- **Context doc:** [principles.md](../architecture/principles.md) (1, 3, 4, 6), [system-architecture.md](../architecture/system-architecture.md)
- **Need:** #33 M3, "paper trading automatically from the same document" ([#883](https://github.com/SigmaRail/sigmarail/issues/883)); the owner's request of 2026-12-25, quoted in this record's pull request.
- **Cost:** one append-only PostgreSQL table with a few rows per deployment; no ClickHouse table, populate time or market data.

## Decision

**Needs the owner's yes.** Principle 4 lets the runtime decide only what is physically forced, and principle 1 takes behaviour only from the document. An account limit is neither: it is the account holder's instruction, and it must hold when the document is the thing at fault. Accepting this record adds one sentence to principle 4: "It also obeys the account limits a person states on a deployment, which can only block orders or stop buying."

1. **Five limits, all stated by a person.** Starting a deployment states a value or "no limit" for each. There is no default (0007), and the start screen says which are unlimited. Equity is `acct.equity` at the decision (0091): cash plus every position at its last close.

   | Limit | Measured | When it is passed |
   |---|---|---|
   | Largest position | the holding, plus open and proposed buys, ÷ equity | that buy is blocked |
   | Total invested | all holdings, plus open and proposed buys, ÷ equity | that buy is blocked |
   | Orders in a session | buys and sales the decision proposes; protective stops aren't counted | none of that decision's buys is sent, and buying stops |
   | One-session loss | the fall in equity since the previous decision, open positions and fees included | buying stops |
   | Fall from the peak | the fall from the highest equity at any decision since the start or the last resume | buying stops |

2. **A blocked buy is blocked whole.** It is never made smaller, because sizing is the author's. Buys are checked in the order the decision made them. A blocked buy is recorded like an order the runtime can't size (0042 rule 3), with the limit, its value and the measured value. The strategy's rules read it as `rejected`.
3. **"Buying stops" means only that.** New buys are blocked and resting buy orders are cancelled. Sales, trims and protective stops carry on, and nothing is sold because of a limit. A person who wants out uses stop-and-sell (0100).
4. **A stop lasts until a person resumes it.** It is saved before anything else is sent, and it survives a restart. Resuming needs a reason. After a fall from the peak, resuming measures the peak again from that day's equity.
5. **Unknown means no buying.** If the limits, the equity, the stored peak or a proposed buy's price can't be read, that session's buys are blocked and an alert says why. The next decision checks again.
6. **Changing a limit.** Tightening applies at the next decision. Loosening applies one session later than that. Neither resets what has been measured. Every change, stop and resume is a new row with who, when and why.
7. **One check, on the only path to the broker.** It runs in the deployment's container between the decision and sending, in its own module that no strategy document can reach or switch off. The backend serves the limits, the latest measurements and any stop, to Studio and SigmaRail MCP. An agent may read them. As with starting a deployment, setting, loosening and resuming are done in Studio by a person.
8. **Try them on the approval run first.** The start screen applies the stated limits to the approval run's recorded sessions and names the first date each would have acted. Backtests themselves ignore account limits. The decision timeline (0101) names a limit as the reason when paper differs from the backtest.
9. **Risk's signed limits (0036)** are shown beside the five. They aren't copied in.

**Paper accounts only.** The loss limits treat every change in equity as gain or loss. Real money needs its own record (0100 rule 5), and that record must say how deposits and withdrawals are removed first.

## Why

A strategy's own drawdown rule (0033) can't protect against a fault in that strategy, and Risk's signed limits block nothing. In the Knight Capital case one account had a $2 million limit that no control enforced ([SEC order](https://www.sec.gov/files/litigation/admin/2013/34-70694.pdf)).

We compared trading engines, brokers, futures-account products and [industry guidance](https://www.finra.org/rules-guidance/notices/15-09). Most separate "may only reduce" from "halted", and check size before sending and loss afterwards. The products disagree on selling everything at a limit. We don't, because it sells at the worst moment and chooses trades. Some reset the measured loss when the limit is edited; rule 6 prevents that. Some engines' built-in drawdown models forget after acting, and users report the strategy buying straight back; rule 4 prevents that.

Judging loss at each decision, not each minute, is enough while decisions are made once a day before the open: the only buys that can follow are that decision's own.

Rejected:
- **Limits in the strategy document:** a fault or an edit there would remove the protection.
- **A separate process holding the broker's keys:** stronger, but it means a second order path beside LEAN's. Reconsider for real money.
- **A limit on order size:** the largest position already covers it.

## Consequences

- Starting a paper deployment asks five more questions.
- The state a restart restores gains the peak, the previous equity and any stop.
- Tests cover each limit, a restart while stopped, unreadable limits, a split, a partial fill and a buy decided twice.
