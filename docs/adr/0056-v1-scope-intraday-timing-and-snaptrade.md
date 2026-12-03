# 0056. Version 1 adds intraday timing of daily decisions, per-strategy execution mode and SnapTrade accounts

- **Status:** Proposed
- **Date:** 2026-12-03
- **Context doc:** [product-spec.md](../architecture/product-spec.md), owner answers 1, 2, 3, 6 and 7. Supersedes [0011](0011-version-1-scope.md) on acceptance. Issue #266.

## Decision

Version 1 of the strategy engine supports:

1. **US equities, long positions only**, with decisions made once a day after the close on data through that close (0015). This is unchanged from 0011.
2. **Intraday timing of those decisions.** An entry or exit that a daily decision placed may be timed within the session on 5-minute bars, for example on breakout volume or the opening range. What is decided stays daily; only when an order goes out moves inside the session. Its contract (fields, triggers, backtest fills and data) is its own record, as 0011's consequences require. Until that record lands, validation rejects intraday timing as it does today.
3. **Execution mode, chosen per strategy:** automatic orders at a broker, or a daily plan (watchlist, entries, stops, sizes) that a person places by hand. Its contract is its own record.
4. **Brokers.** Automatic strategies can use any brokerage LEAN supports. SnapTrade links a user's existing brokerage accounts and supplies their positions. Placing trades through SnapTrade is not decided here.
5. **Accounts and exposure.** A deployment runs against one account. Each strategy controls its own exposure with its own rules. There is no account-level allocator and no global override.
6. **Runs:** backtest, optimization, paper trading and live trading. A strategy's success criteria come from its Risk sign-off (0036). Promotion from paper to live follows those targets. Validator decisions gate paper trading (0037).

Validation still rejects, until each has its own record:
- intraday decisions (setups found during the session);
- short positions, futures, options and other markets;
- multi-leg and pairs strategies.

## Why

The owner's answers of 2026-12-03 (#266) go past 0011 in three places:
- entries timed on 5-minute bars;
- some strategies run as hand-placed daily plans;
- SnapTrade-linked accounts.

They also confirm what stays out, such as an account-level allocator. 0011 rejected all intraday work, and it said live "does not wait for a separate paper-trading phase". The owner's answer 3 puts paper before live, measured against Risk's targets.

## Consequences

- Records follow for intraday timing, execution mode, SnapTrade (where its data lives and how it is exposed, as 0019 requires for broker data) and the paper-to-live gate. Nothing is enabled before its record.
- 0028's note that intraday tactics wait for an intraday record now points to item 2's record.
- 0011 becomes `Superseded by 0056` when this is accepted.
