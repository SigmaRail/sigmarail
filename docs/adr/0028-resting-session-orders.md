# 0028. Resting session orders: buy stops at a pivot and limit targets

- **Status:** Accepted (2026-11-30, #90)
- **Date:** 2026-11-30
- **Refined by:** [0150](0150-always-on-paper-container.md) (2026-12-27, #1543, the owner): rule 4, on paper: the fill rules are applied to live one-minute bars, not the day's bar.
- **Amended:** 2026-12-09 (#807, #781), rule 6, live: a sale that would close the position is sent only after the broker confirms the attached stop's cancel. If the broker reports that the stop filled instead, the sale isn't sent and the trace records `stop_filled_first`. This closes the live double sale of #807, where a market exit and a stop whose cancel was still pending both filled at the open. It doesn't close #781's gap (no stop while a full sell limit rests); a one-cancels-other pair for that, and an attached take-profit (#767), are LATER until the live brokerage's OCO support is confirmed. A clarification of how rule 6 cancels; accepted by the Lead 2026-12-09 (ADR 0065 rule 8)
- **Amended:** 2026-12-10 (#883, the #896 review of live stop protection), rule 6, live, accepted by the Lead 2026-12-10 (ADR 0065 rule 8). It extends the 2026-12-09 (#807) amendment from closing sales to every sale.
  - **The invariant, after each reconcile.** For each ticker whose position's entry attached a stop (`attach_stop`, rule 3), at the price `set_stop` last moved it to, `stop quantity = held − working sales`, with `0 ≤ working sales ≤ held`.
    - *Clarified 2026-12-10 (#918, #919), accepted by the Lead 2026-12-10 (ADR 0065 rule 8).* The earlier wording, "a stop from the rules (`attach_stop` or `set_stop`)", meant an attached stop that `set_stop` moves. A stop set only by `set_stop` on a position whose entry attached none rests no broker order, live as in backtests: it is 0015's stop checked at the decision, which the author's Risk rule enforces, and rule 3 rests a stop only for an attached one.
    - `held` is the broker's shares.
    - `working sales` are sale orders sent and not yet finished, including those the broker hasn't acknowledged yet.
    - A position fully covered by working sales has no stop.
    - Stops start on the session the rules give. An entry filled at D's close gets its stop from D+1 (0096 rule 5, 0098).
  - **Every sale waits for the stop to change, not only a closing sale.**
    - **A trim**, a sale smaller than the position, first asks the broker to replace the resting stop's quantity with `held − working sales − trim`.
    - **A closing sale** first cancels the stop, as before.
    - The sale is held, not sent, until the broker confirms. "Confirms" means the broker's open orders show the new quantity, or show the stop gone. A LEAN update event alone isn't confirmation.
    - At sending, the sale's quantity is recomputed from the broker's `held`: the smaller of the decided quantity and `held − other working sales`. Nothing is sent when that is zero.
    - So sells never cover more than `held`. The only time shares have neither a stop nor a working sale is the moment between a confirmed cancel and the closing sale being sent, which follows at once.
  - **One stop change at a time.** Each ticker has one stop change in flight. Alpaca refuses a replace on an order that is already being replaced. A target is computed when its change is sent. The quantity is changed by replace (Alpaca `PATCH /v2/orders/{id}`), never by cancel-and-place, so the old stop rests until the new one is confirmed.
  - **What happens on the broker's answer:**
    - **The stop fills, wholly or partly, while a change is pending.** The held sale is recomputed from the new `held`, and is not sent if nothing is left. A replace rejected because the stop filled counts the same way. The trace records `stop_filled_first`.
    - **The change is rejected for another reason.** The sale isn't sent, the stop stays at its old size, an alert names the ticker, and the next decision decides again.
    - **The change isn't confirmed by the session's deadline** (09:25 ET before the open, 0099; 15:48:30 at the close, 0098 rule 5). The sale isn't sent, the trace records `cancel_unconfirmed`, and the next decision decides again. If the change confirms later, the reconcile restores the invariant (0099's "re-placed if the cancel confirms later").
  - **A split rounds the held sale to nothing** (amended 2026-12-10, #896, accepted by the Lead 2026-12-10, ADR 0065 rule 8).
    - A split rescales a held sale's size, rounded down toward zero, as the broker rounds shares and pays the fraction as cash in lieu.
    - If a reverse split rounds the held sale to 0 while shares are still held, the sale is resolved with nothing sent, and the trace records `split_to_none`. It isn't `stop_filled_first`, because no stop filled, nor a case of nothing held, because shares are. The next decision decides again, from the shares then held.
    - The stop change sent for that sale is neither re-sent nor resized to zero, and never stays in flight for ever: it is answered as above, or read from the broker after five minutes. The reconcile then sets the stop to `held − working sales`.
  - **A change with no answer** (amended 2026-12-10, #896 finding A, accepted by the Lead 2026-12-10, ADR 0065 rule 8).
    - A stop change stays in flight until the broker answers it. It is never re-sent blind, because a second change makes the next answer ambiguous: it could be credited to the wrong change.
    - **Five minutes with no answer.** The runner reads that stop order directly from the broker. This needs the brokerage to report orders as Alpaca holds them (#900 item 5).
      - If the stop has filled, wholly or partly, that comes first: `stop_filled_first`, as above.
      - Otherwise, if the broker shows the change, it counts as confirmed.
      - Otherwise it counts as refused, as "rejected for another reason" above. The held sale is dropped, not held again, an alert names the ticker, and the reconcile goes on from what the broker shows.
    - **"Refused" ends the wait, not the broker's answer.** A `replaced` or rejection event that arrives later is matched to its order by client order id, and the replacing order by its new id (#900 item 4). It changes nothing by itself. The reconcile reads the broker's open orders again and sets the stop from them, so a refusal that was wrong is corrected at the next minute.
    - **The session's deadline comes first.** If the deadline (09:25 ET before the open, 15:48:30 at the close) comes before the five minutes, it applies: the sale isn't sent, the trace records `cancel_unconfirmed`, and the sale is dropped. A confirmation after the deadline never sends it. The five-minute read then only settles the stop's state.
    - **Until the brokerage can read the order,** a change with no answer after five minutes raises an alert naming the ticker at every minute's reconcile. No new stop change is sent for that ticker until an answer arrives. Alerts and the deadline still apply.
    - **After a restart,** a saved change counts as answered only if the broker's open orders show it. Otherwise it is still in flight, and its five minutes run from the restart. The session's deadline still comes first.
  - **The reconcile.**
    - It runs on every order event, every minute while the deployment runs, and at each decision, whether or not the session is skipped. Its truth is the broker's open orders and positions.
    - It never changes a stop for a ticker with a change or a held sale in flight. Otherwise, for a position with an attached stop, it places a missing stop, or replaces a wrong-sized one, at the rules' current stop price. That covers a sale that fills, partly fills, expires or is rejected, and a stop the broker rejected, cancelled or expired, for example after Alpaca's 90-day limit on good-till-cancelled orders.
    - A restored stop whose price the market has already passed is refused by the broker. The position is then sold at market, because the rules' stop has been hit, and the trace records `stop_restored_triggered`.
    - A ticker whose stop can't be placed is reported in an alert each time, and never dropped silently.
  - **Restarts.** Every sale and stop carries a client order id that is saved before it is sent. A restart matches them against the broker's open orders, so nothing sent before a crash goes untracked. Only held sales and changes in flight are persisted. Everything else is rebuilt from the broker and the book.
  - **Shares the strategy doesn't know** follow 0012: a mismatch between the broker's positions and the strategy's state halts the deployment with an alert. The reconcile places and cancels no stop for them.
  - Backtests are unchanged: their daily-bar fills have no broker confirmation to wait for.
- **Amended:** 2026-12-09 (#769), rule 4, the attached stop in the entry bar: the order is unknown only when the entry is a buy `stop` or `stop_limit` filled during the session. A buy `limit` filled during the session is certain to come first, because the price falls through the limit before it can reach a stop below it (an attached stop at or above the limit is marketable once the entry fills), so the stop fills as a known fill, not an assumed one. The fill price doesn't change; only the label, and with it the report's count of assumed fills and the P&L they account for. Need: the #769 proof, where 8 of run X2's fills were wrongly counted as assumed, which overstates the report's assumed-fill P&L. The build changes `attached_stop_in_entry_bar` (`fills.py`) to know the entry's order type, with its docstring and a test. A correction of a label, narrowing "assumed" to rule 4's own test of an unknown order; accepted by the Lead 2026-12-09 (ADR 0065 rule 8)
- **Refined by:** [0099](0099-live-session-inputs.md) (amended 2026-12-10, #883): live `before_open`, a closing sale held for the confirmed cancel is sent by 09:25 ET; if the cancel isn't confirmed by then, no sale, the trace records `cancel_unconfirmed`, and the stop is re-placed if the cancel confirms later.
- **Refined by:** [0096](0096-decide-and-trade-at-the-close.md) (2026-12-09, #816): rule 2's timing is `before_open`'s. Under `at_close`, `limit`, `stop` and `stop_limit` with session `day` are decided at D's close and rest through D+1, are judged on D+1's bar under rule 4 and expire at D+1's close, keeping the one-session lifetime; `market` at `close` fills at D's close (0096 rule 2). Rule 3's attached stop, for an entry filled at D's close, starts resting at D+1, and a resting stop is judged on D's bar before the decision (rule 5). Rule 6 (live) is #819.
- **Refined by:** [0098](0098-live-decisions-at-the-close.md) (2026-12-09, #819): rule 6, live `at_close`: market-on-close orders go at 15:48:30 and orders for later sessions after the close; a closing sale near the cutoff follows 0098 rule 5.
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), section 4.6 (Execution). Extends 0015; keeps 0011's daily decisions.

## Decision

1. **Order types and sessions.** The Execution `order` action gains order types `stop` and `stop_limit`, a session `day`, and a `stop` price. Prices are expressions in the `raw` basis (0015). Time in force stays `day`: an unfilled order expires at D's close, and the next decision places it again or not. There are no good-till-canceled orders.

   | `order_type` | Sessions | Side | Prices |
   |---|---|---|---|
   | `market` | `open`, `close` | buy, sell | none |
   | `limit` | `open`, `close`, `day` | buy, sell | `limit` |
   | `stop` | `day` | buy | `stop` |
   | `stop_limit` | `day` | buy | `stop`, `limit` ≥ `stop` |

   Sell stops stay with Risk's `set_stop` and 0015's `resting` rule.
2. **Timing is unchanged.** Orders are decided before D's open on data through D−1 and rest for session D. Their quantity is fixed at decision time, sized at the `stop` price for stop orders and at the `limit` price for limit orders.
3. **A protective stop can be attached to an entry.** An entry may carry `attach_stop`, a raw price. It becomes the position's `initial_stop` and a resting sell stop once the entry fills. Risk can change it from D+1.
4. **Backtest fills on daily bars** follow these rules, implemented by a SigmaRail fill model rather than LEAN's default:
   - **Buy `stop`:** fills when high ≥ `stop`, at max(open, `stop`).
   - **Buy `stop_limit`:** does not fill when open > `limit`. Otherwise it fills as a `stop`.
   - **`limit` with session `day`:** a buy fills when low ≤ `limit`, at min(open, `limit`). A sell fills when high ≥ `limit`, at max(open, `limit`).
   - **Attached stop in the entry bar:** when the entry fills at the open, or the bar closes below the stop, the stop fills. When a buy `limit` entry fills during the session and the bar's low reaches the stop, the entry came first, so the stop fills as a known fill. When a buy `stop` or `stop_limit` entry fills during the session and the bar's low reaches the stop but its close does not, the order is unknown, and the stop is assumed to fill (amended 2026-12-09).
   - **Sell stop and sell limit in one bar:** the order is unknown, and the stop is assumed to fill first.

   Stated costs and slippage (0007) apply on top of these prices. The trace flags every assumed fill. The backtest report shows how many there were and the P&L they account for.
5. **Allocation counts resting entries.** When 0013's allocation step runs, a resting entry counts against `max_positions`, `max_weight` and `max_exposure` as if it fills.
6. **Live.** Orders go to the broker before the open and are canceled after the close. A partial fill keeps the filled quantity. The rest of the order expires, and `order.last_status` records `partial`.

## Why

IBD, Minervini, TraderLion, Alex and ADR-based momentum traders all buy through a pivot during the session and take profit at a price. Waiting for a close above the pivot and buying at the next open is a different trade. It enters later at a higher price, with a different stop distance and risk. Resting orders keep decisions daily, as 0011 requires, without intraday data. The rules for daily-bar fills, including the pessimistic same-bar rule, keep backtests from looking better than live trading.

## Consequences

- `rules/effects.py` and `rules/actions.py` gain the new types, the session, `stop` and `attach_stop`, and validation of the table above.
- A SigmaRail fill model gets synthetic-bar tests for every case above. This includes a gap through the stop, a gap above the limit and same-bar conflicts.
- `run.trace` records each resting order with its trigger, fill price or expiry.
- Intraday tactics remain out of scope until an intraday record exists. These include first-hour or opening-range highs and intraday volume confirmation. A check for them never runs only in live trading. Breakout-day volume and a close back below the pivot are checked by recipe rules at the next decision, which exit at D+1's open.
- If assumed fills are a large share of a strategy's results, a later record may resolve just the flagged days with minute bars.
