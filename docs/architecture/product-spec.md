# SigmaRail product spec

**Status:** Accepted (2026-12-03, #268). It records the owner's answers in the Lead chat of 2026-12-03, issue #266. Where it uses an accepted record, the record is cited. Scope changes to ADR 0011 are proposed in [ADR 0056](../adr/0056-v1-scope-intraday-timing-and-snaptrade.md).

## 1. Purpose

SigmaRail exists for the owner's personal trading returns. It is not a commercial product. Every session builds toward the target in section 7.

## 2. Users

The owner and a few trusted people. Each has their own brokerage accounts. Screens and strategies can be shared within the group.

## 3. The loop

One loop, from an idea to money at risk. Each step names the record that governs it.

1. **Idea → screen.** A screen is a version 3 query, stored as a mask over date × ticker × features, with daily metrics ([0051](../adr/0051-stored-screen-membership.md)–[0053](../adr/0053-bucket-aggregation.md)).
2. **Screen → strategy.** A version 3 document with five slots: Universe, Alpha, Portfolio, Risk and Execution ([0009](../adr/0009-strategy-document-v3.md)). People and agents edit the same document ([0026](../adr/0026-shared-strategy-editing.md)), and Studio explains each slot ([0054](../adr/0054-slot-authoring-facts.md)).
3. **Strategy → backtest.** Run inputs are captured ([0014](../adr/0014-run-input-capture.md)). Costs are stated ([0046](../adr/0046-cost-expressions.md)).
4. **Backtest → paper.** Paper trading needs a finished backtest of that exact version with its costs stated, and the Validator's standing `accept` on it or the owner's override of a rejection ([0037](../adr/0037-validator-gate.md)). It needs no Risk sign-off, so the backtest may be exploratory ([0149](../adr/0149-paper-without-sign-off.md)).
5. **Paper → live.** Real money also needs Risk's sign-off: the Risk role sets the strategy's success criteria and signs off before the run that counts as evidence ([0036](../adr/0036-risk-sign-off.md), 0149 rule 2). Promotion from paper to live follows those targets (answer 3). The gate's contract is its own record. Until then, today's live checks apply: a qualifying backtest (0011) and 0037.
6. **Daily operation.** The routines in section 5.

## 4. The owner's answers

| # | Topic | Answer |
|---|---|---|
| 1 | Execution | Both, chosen per strategy. Some strategies trade automatically at the broker. Others produce a daily plan (watchlist, entries, stops, sizes) that the owner places by hand. |
| 2 | Timeframe | Daily setups, decided after the close. Entries and exits are timed intraday on 5-minute bars, for example breakout volume or the opening range. The Alpaca 5-minute backfill is on this path. |
| 3 | Success criteria | Set per strategy by the Risk role (0036) before its runs count as evidence. Promotion from paper to live follows those targets. |
| 4 | Other tools | SigmaRail replaces TradingView, Chartmill, IBD and other third-party screeners over time. It becomes the one place for screens, charts, market health and strategies, so Studio's charting and screening must reach their standard of usability. |
| 5 | Daily use | The three routines in section 5 are all core. |
| 6 | Brokers | Automated strategies can use any LEAN-supported brokerage. SnapTrade is newly supported: it links the owner's existing brokerage accounts for positions, and potentially for placing trades. |
| 7 | Exposure control | Each strategy controls its own exposure through its Portfolio and Risk rules over market facts: regime (0033), breadth and screen metrics (0055). There is no global override layer and no account-level allocator. |
| 8 | Users | The owner plus a few trusted people, each with their own accounts. Screens and strategies can be shared within the group. Not a commercial product. |
| 9 | First real target | One strategy paper trading automatically, monitored in Studio (#33 M3). This comes before the market-health dashboard, the evening plan and replacing third-party screens. |
| 10 | First strategy | An MVP proof of concept across all five slots (#267). Portfolio, Risk and Execution get modular, reusable rule sets that implement proven, sourced rules. The first paper-traded strategy exercises every slot with them. |

The owner's words on answer 10: "we need a Minimum Viable Product that can be used as a proof of concept on all the slots. I don't think we have this well defined in any of the strategies so far because we have been focus almost solely on the Universe / Alpha screener. I need you to invest more time in the remaining slots and rules both in the modularization but also in the implementation of proven rules."

## 5. Daily routines

All three are core (answer 5).

1. **Evening review and plan, after the close.** Market health; what each strategy wants to do tomorrow; the watchlist with pivots and stops; approve or adjust.
2. **Live monitoring, in market hours.** Breakouts triggering, open positions, stops, and alerts on the phone.
3. **Research sessions.** Ideas → screens → strategies → backtests.

## 6. Brokers and execution

- Each strategy chooses how it executes: automatically at the broker, or as a daily plan placed by hand (answer 1).
- Automatic strategies can use any brokerage LEAN supports (answer 6).
- SnapTrade links existing brokerage accounts. It is used for positions, and potentially for placing trades (answer 6).
- Exposure is controlled within each strategy. There is no account-level allocator (answer 7).

## 7. First target

The all-slots MVP strategy (#267) paper trading automatically and monitored in Studio. This is #33's M3. Work on Portfolio, Risk and Execution rule modules comes first (answer 10). The market-health dashboard, the evening plan and replacing third-party screens follow (answer 9).

## 8. Not decided here

The contracts these answers need are separate records:
- the v1 scope change ([ADR 0056](../adr/0056-v1-scope-intraday-timing-and-snaptrade.md));
- intraday entry and exit timing;
- the per-strategy execution mode;
- the SnapTrade integration;
- the paper-to-live gate.

Points the answers leave open are listed for the Lead on #266.
