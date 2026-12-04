# 0056. Version 1 adds intraday timing of daily decisions, per-strategy execution mode and SnapTrade accounts

- **Status:** Proposed
- **Date:** 2026-12-03
- **Context doc:** [product-spec.md](../architecture/product-spec.md), owner answers 1, 2, 3, 6 and 7. Supersedes [0011](0011-version-1-scope.md) on acceptance. Issue #266.

## Decision

Version 1 of the strategy engine supports:

1. **US equities, long positions only**, with one decision per session made before the open on data through the prior close (0015). This is carried over from 0011 unchanged. The owner's answers didn't address it.
2. **Intraday timing of those decisions.** An entry or exit that a daily decision placed may be timed within the session on 5-minute bars, for example on breakout volume or the opening range. What is decided stays daily; only when an order goes out moves inside the session. Its contract (fields, triggers, backtest fills and data) is its own record, as 0011's consequences require. Until that record lands, validation rejects intraday timing as it does today.
3. **Execution mode, chosen per strategy:** automatic orders at a broker, or a daily plan (watchlist, entries, stops, sizes) that a person places by hand. Its contract is its own record.
4. **Brokers.** Automatic strategies can use any brokerage LEAN supports. SnapTrade links a user's existing brokerage accounts and supplies their positions. Placing trades through SnapTrade is not decided here.
5. **Accounts and exposure.** A deployment runs against one account, carried over from 0011. Each strategy controls its own exposure with its own rules. There is no account-level allocator and no global override (owner answer 7).
6. **Runs:** backtest, optimization, paper trading and live trading. A strategy's success criteria come from its Risk sign-off (0036), and the owner intends promotion from paper to live to follow those targets (answer 3). The paper-to-live gate's contract is its own record. Until it lands, today's live checks stay in force: a qualifying backtest (0011) and 0037's checks.

Validation still rejects these, carried over from 0011, until each has its own record:
- intraday decisions (setups found during the session);
- short positions, futures, options and other markets;
- multi-leg and pairs strategies.

## Why

The owner's answers of 2026-12-03 (#266) go past 0011 in three places:
- entries timed on 5-minute bars;
- some strategies run as hand-placed daily plans;
- SnapTrade-linked accounts.

Answer 7 also rules out an account-level allocator. 0011 rejected all intraday work. It also said live "does not wait for a separate paper-trading phase", whereas answer 3 has promotion from paper to live follow Risk's targets. That gate is left to its own record.

## Consequences

- Records follow for intraday timing, execution mode, SnapTrade (where its data lives and how it is exposed, as 0019 requires for broker data) and the paper-to-live gate. Nothing is enabled before its record.
- 0028's note that intraday tactics wait for an intraday record now refers to the intraday timing record item 2 calls for.
- 0011 becomes `Superseded by 0056` when this is accepted.
