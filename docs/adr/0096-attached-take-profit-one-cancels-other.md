# 0096. An entry can attach a take-profit beside its stop, one cancelling the other

- **Status:** Proposed
- **Date:** 2026-12-09
- **Context doc:** [0028](0028-resting-session-orders.md) rules 3, 4 and 6 (the attached stop, daily-bar fills, live orders); `rules/actions.py` (`OrderAction`), `lean_algorithm.py` (`_sync_protective_stops`). Builds on [0072](0072-execution-covers-every-side.md), [0078](0078-entry-stop-lifetime-and-price.md) and [0087](0087-limit-fills-capped-at-the-limit.md) (limit fills capped). Issues #767, #781 and the live side of #807, under #673 (#747, #769).
- **Need:** #33 M3: paper trading from the same document.
  - **#781 and #807 are live safety gaps.** While a full sell limit rests, the position has no stop (0028 rule 6 cancels it). A full market exit and an attached stop whose cancel the broker hasn't processed can both fill, selling the position twice.
  - **#767 and the Execution pass (#769 C3, gap rank 3):** a profit target can't rest beside the attached stop. Today it is a Risk rule that trims at the next open after the target trades, a session late and at the open.
- **Cost:** none stored. One optional order field with two parts and Spec text (0082), one `pos` fact, the backtest fill model's handling of the pair, the live order handling, focused tests, and the Execution profile.

## Decision

1. **`attach_target` on an entry.** A buy order may carry `attach_target`, with `price` (a raw price expression, as `attach_stop` is) and `fraction` (of the entry's filled quantity, above 0 and at most 1). Both are required; there is no default fraction.
   - It is valid only on a buy that also carries `attach_stop`. A target without a stop has nothing to cancel against, and Check refuses it (`target_without_stop`).
   - The price is evaluated at the decision, like `attach_stop`. To price a target in R, the author builds it from the same expressions as the order's `stop` and `attach_stop`: the entry price plus 3 × (entry price − stop price), for a breakout bought through its buy stop.
2. **Placed once the entry fills, and rests until it fills.** The target becomes a resting sell limit for floor(filled quantity × `fraction`) shares, at least 1 or it isn't placed. It works across sessions, as the attached stop does, until it fills, the position is closed, or the stop fills.
   - Its fills are limit fills, capped at the limit (0087).
   - A price at or below the market fills at the next bar's open (0028 rule 4).
3. **One cancels the other.**
   - When the target fills, the attached stop shrinks to the shares left. When the stop fills, the target is cancelled.
   - In a daily bar that reaches both, the stop is assumed to fill first (0028 rule 4), and the trace marks the assumed fill.
   - Any sale that closes the position cancels both.
   - A partial sale by Risk or Portfolio cuts the target to at most the shares held. It never sells more than is held.
4. **One target per position.** An add's `attach_target` isn't placed while a target rests; the trace records it as `target_already_resting`. An add doesn't change the resting target's price or count. Risk's `set_stop` moves only the stop. Moving or cancelling a target is not part of this record.
5. **`pos.target_price`:** the resting target's price, unknown when none rests. Rules read it, for example to skip a Risk trim that the target already covers.
6. **Live (#781, #807).** Live orders use the broker's one-cancels-other group, so a position is never unprotected and never sold twice:
   - **Target and stop:** an OCO pair for the target's shares (target limit and stop, same count), plus a plain stop for the rest.
   - **A full sell limit that rests during the session** (#781): it goes out as an OCO pair with the stop for the whole position. If the limit is unfilled at the close, the pair is cancelled and the stop re-placed, as 0028 rule 6 re-places it today.
   - **A full market exit** (#807): it is sent only after the broker confirms the attached stop's cancel. If the stop filled first, the sale is dropped and the trace records why.
   - **Where the live brokerage has no OCO group,** a deployment of a document that uses `attach_target` is refused at deploy time, with the reason. The other two cases keep today's behaviour, and the deploy check reports the gap. The build's first step is to confirm which applies to SigmaRail's live brokerage through LEAN.

## Why

A target resting at the broker fills when the price trades there, not at the next open after a close above it. That is what #769 C3 asks for. Attaching it to the entry, beside the stop that already rests there, keeps one place for the orders a position carries. It also keeps Execution's rule that orders come with targets (0072): no new slot reads `pos`, and no order is placed while holding without a target change. Requiring the stop keeps one-cancels-other meaningful. The live rules close #781 and #807 with the same mechanism. Holding the sale until the cancel is confirmed is the one fix that doesn't depend on OCO.

Rejected:
- **Letting Execution read `pos` and place sells while holding** (#766): a larger change to what triggers an order. It isn't needed for a fixed target.
- **Several target levels:** one level covers C3. A ladder can be added later.
- **A default `fraction` of 1:** the record states none.
- **Pricing from the entry's fill price:** it needs evaluation at fill time, which no order field has today. The decision's values give the same R for a stop entry that doesn't gap.

## Consequences

- **Spec:**
  - `OrderAction.attach_target` (`price`, `fraction`), with text (0082) and the Check codes `target_without_stop` and `target_on_sell`;
  - `pos.target_price`;
  - generated documents and the LEAN subset regenerated.
- **Backtest runtime:** the fill model handles the target as a resting sell limit with the stop-first rule, the cap and the shrinking stop. Focused tests:
  - a target filled, and the stop shrinking to the rest;
  - a stop filled first in a bar that reaches both;
  - a full Risk exit cancelling both;
  - a partial trim cutting the target;
  - an add with a target already resting.
- **Live runtime:** the OCO pairs, the confirmed cancel before a full market exit, and the deploy check.
- **The backtest side of #807** (a market exit and the stop both filling on a gap-down open) is a runtime defect under 0028 rule 4 and is fixed apart from this record.
- **Teaching:** the Execution profile adds the attached take-profit as a capability. #767 and #781 close when this is built.
