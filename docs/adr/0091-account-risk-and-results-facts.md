# 0091. Rules read open risk, the account's recent return and the losing streak

- **Status:** Accepted (2026-12-08), by the Lead (ADR 0065 rule 8): additions only, scope-critic and spec-checker clean, reviewed by the Risk reviewer on #761.
- **Date:** 2026-12-08
- **Amended:** 2026-12-09 (#761), rule 2: `acct.week_return` is known from the run's first decision when that decision is its week's first decision (its data date falls before its decision week), because the anchor rule 2 names is then that decision's own equity. A run that starts mid-week still reads unknown until its next week. A clarification: the anchor is unchanged, and the old sentence contradicted it. Raised by the runtime build; accepted by the Lead 2026-12-09 (ADR 0065 rule 8)
- **Amended:** 2026-12-09 (#761 proof), rule 2: adds `acct.high_water_equity`, the highest `acct.equity` at any decision of the run, this one included. Unlike `acct.peak_equity` (0033), a pause ending doesn't reset it, so a limit measured from the account's high-water mark, `acct.equity ÷ acct.high_water_equity − 1`, can be written after a first pause. Unit `dollars`; known from the run's first decision; persisted live with the other anchoring equities (rule 5); an adopted live account starts it at its first live decision. Need: the Researcher's #761 proof finding. An addition only; accepted by the Lead 2026-12-09 (ADR 0065 rule 8)
- **Refined by:** [0096](0096-decide-and-trade-at-the-close.md) (2026-12-09, #816): the Terms' "data through the session before it" is `before_open`'s. Rule 2's `week_return` anchor, the equity at the last data date before the decision week, is unchanged. Under `at_close` the data date is the decision session, so a week-opening decision's return includes its own session, and the clause that the week's first decision reads 0 holds only under `before_open` (0096 rule 3). The 2026-12-09 first-week amendment and the holiday-Monday line hold only under `before_open`: under `at_close` the value is unknown through the run's first calendar week, and Tuesday after a holiday Monday reads its own return (0096 amendment, rule 3).
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), section 4.2 (namespaces). Adds state fields, as [0012](0012-strategy-state.md) requires; `pos.stop` and `pos.entry_price` are 0012's. Builds on [0033](0033-market-regime-and-drawdown-pause.md) (`acct.drawdown`) and [0015](0015-timing-price-basis-stops.md) (timing).
- **Need:** #33 M3, the all-slots MVP (#267), through the Risk rule design pass (#761, gap ranks 1 and 3). Five of the 22 decisions a growth trader's risk management makes can't be written today:
  - E1, cap total open risk;
  - E2, the daily or weekly loss limit;
  - E3, shrink size after losses;
  - E4, stop after a losing streak;
  - E6, re-enter only when the last exit wasn't a loss.

  Limit #758 is this record's open-risk part. A3, an add's bounded risk, still needs the first entry's quantity (#755, #756), which this record doesn't add.
- **Cost:** none stored in the warehouse. The state book keeps two equities (the previous data date's and the week's anchor), one streak counter and one result per symbol. They are persisted with the rest of live state (0012). Six field definitions with Spec text (0082), and one focused runtime test per field.

## Decision

**Terms.** A decision for session D uses data through the session before it (0015). That session is the decision's **data date**; D is its **decision session**. `acct.equity` is cash plus every position at its last close (`state.py`). At a decision, that is the data date's close, and `acct.drawdown` (0033) is measured on it.

1. **Open risk**, the capital still at risk to the stops, as fractions of `acct.equity`. It is read wherever `pos` and `acct` are read.
   - `pos.open_risk` = max(`pos.entry_price` − `pos.stop`, 0) × `pos.quantity` ÷ `acct.equity`. `pos.entry_price` is the average entry. A stop at or above the average entry counts as 0, so moving a stop to breakeven frees its risk. It is unknown when the position has no stop, or when the equity isn't positive (0003).
   - `acct.open_risk` = the sum of `pos.open_risk` over open positions. It is unknown if any open position's is unknown, so a gate on it fails closed. It is 0 when no position is open.

   Gaps through a stop aren't counted. The stop is the price the author chose, not a forecast.
2. **The account's recent return.** Each is `acct.equity` ÷ an earlier decision's `acct.equity` − 1, so it includes open and realized P&L and fees.
   - `acct.last_session_return`: against the previous decision's equity. It is the return of the last completed session.
   - `acct.week_return`: against the equity at the last data date before the calendar week (Monday to Sunday) of the **decision session**.
     - On a week's first decision it is 0, so a weekly limit clears when the new week starts, not one session later.
     - After a holiday Monday, Tuesday's decision has Friday as its data date and still reads 0.
   - Each is unknown until the run has the earlier equity it needs. For `last_session_return` that is the run's first decision. For `week_return` it is every decision before the run's first week-opening decision, one whose data date falls before its decision week. If the run's first decision is week-opening (a Monday, or a Tuesday after a holiday Monday), it reads 0 there and is known all week. A run that starts mid-week reads unknown until the next week's first decision.
3. **Closed trades and the losing streak.**
   - **A closed trade** is a position from the fill that opens it to the fill that leaves it flat, including every add and trim on the way. Its P&L is all its sales minus all its buys, minus every fee on its fills. It is a loss when that P&L is below 0.
   - **How this compares:** the boundaries are those of the report's trades by setup, which run flat to flat. The P&L is net of fees, where the by-setup figures are gross at average cost, so the two can disagree on a trade that barely broke even. It is not the report's `win_rate`, which counts each closing fill (0089). The field text says both.
   - `acct.loss_streak`: losses in a row among the most recent closed trades, across all symbols, ordered by the session each closed in. A trade with P&L at or above 0 resets it to 0. It is 0 before any trade closes. Trades that close in the same session count in symbol order, so a run is reproducible.
   - `sym.last_trade_return`: the symbol's most recent closed trade's P&L ÷ the sum of its buys. It is the result of a finished trade, unlike `pos.return`, which is the open position's last price against its average entry. It is unknown before the symbol's first close in the run (or, live, in the deployment), and it is readable wherever `sym` is (Portfolio and Risk).
4. **What these facts don't change.** `pause_entries` keeps calendar days and `cooldown` keeps sessions (0033; #760 stays open). Period gates are written as Portfolio conditions on the facts above, and they clear themselves when the period rolls over. Nothing here adds an action, and no runtime default reads the facts. Version 1's `trailing_loss_streak` helper (`runtime/_acct_stats.py`, which counts LEAN's closed trades) is legacy code and is unchanged.
5. **Live** (0012). The streak, the two anchoring equities and each symbol's last result are persisted after each decision and fill, and restored on restart. The broker can't supply them. A new deployment starts with no closed trades: the streak is 0 and the results are unknown. Deposits and withdrawals aren't separated from returns. A backtest has none, and a live record for funding changes must adjust rule 2 before one is allowed.

## Why

The Risk rule design pass found that the trader's account decisions turn on a few facts the platform already holds internally but doesn't serve: the stops times the shares, the equity a session or a week ago, and how the last closed trades ended. Served as facts, each decision is an ordinary rule that the author writes with their own thresholds (principles, "facts, not defaults"). The definitions follow the Risk reviewer's step 3 answers on #761.

Rejected alternatives:
- **Open risk from the data date's close (close − stop):** it counts open profit as risk. A position whose stop is at breakeven would still add heat, but the methods' heat cap frees a slot once a stop reaches breakeven (decision E1's example).
- **A recent win rate or average R over the last N trades:** N would be a platform default, and the expression language has no window over trades. The streak covers the triggers the methods give for E3 and E4. A window waits for a decision the streak can't express.
- **A winning streak:** no decision needs it. "Restore size after a win" is `acct.loss_streak = 0`.
- **Return over the last 5 sessions instead of the calendar week:** the methods' weekly limit restarts on Monday. A rolling window never clears on a fixed day.
- **Open risk in dollars:** every cap the methods give is a share of equity, and `pos.weight` and `acct.cash_pct` are fractions too.
- **Trades as LEAN counts them (each closing fill):** a trim followed by a stop-out would count as a win and a loss. The trader's streak counts trades, flat to flat.

## Consequences

- **Spec:** six fields in the field catalogs: `pos.open_risk`, `acct.open_risk`, `acct.last_session_return`, `acct.week_return`, `acct.loss_streak` and `sym.last_trade_return`. Each has a title, a unit (`fraction` or `count`) and a meaning (0082). Generated schemas and the LEAN subset are regenerated.
- **Runtime:** the state book computes them at each decision as defined. Each field gets one focused test on a synthetic run. The week anchor is tested across a week boundary and a holiday Monday.
- **Teaching:** the Risk profile (0090) adds open risk and the account results to Inputs. Limit #758 closes when this is built. Portfolio's write-up (#748) shows the E1 and E2 gates as recipes, for example `acct.open_risk + param.risk_pct <= param.max_heat` on an entry. A stop set exactly at the entry closes as a small loss after fees and adds to `acct.loss_streak`; teaching shows a cost buffer above the entry (`pos.entry_price × (1 + buffer)`), and no scratch band is added.
- **Unchanged:** `acct.drawdown`, `pause_entries`, `cooldown`, the report's metrics (0089).
