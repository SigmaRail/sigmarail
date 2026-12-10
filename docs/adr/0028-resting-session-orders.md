# 0028. Resting session orders: buy stops at a pivot and limit targets

- **Status:** Accepted (2026-11-30, #90)
- **Date:** 2026-11-30
- **Amended:** 2026-12-09 (#807, #781), rule 6, live: a sale that would close the position is sent only after the broker confirms the attached stop's cancel. If the broker reports that the stop filled instead, the sale isn't sent and the trace records `stop_filled_first`. This closes the live double sale of #807, where a market exit and a stop whose cancel was still pending both filled at the open. It doesn't close #781's gap (no stop while a full sell limit rests); a one-cancels-other pair for that, and an attached take-profit (#767), are LATER until the live brokerage's OCO support is confirmed. A clarification of how rule 6 cancels; accepted by the Lead 2026-12-09 (ADR 0065 rule 8)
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
