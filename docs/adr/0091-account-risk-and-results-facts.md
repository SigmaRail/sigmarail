# 0091. Rules read open risk, the account's recent return and closed-trade streaks

- **Status:** Proposed
- **Date:** 2026-12-08
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), section 4.2 (namespaces). Adds state fields, as [0012](0012-strategy-state.md) requires. Builds on [0033](0033-market-regime-and-drawdown-pause.md) (decision equity, `acct.drawdown`), [0044](0044-pyramid-fields.md) (`pos` entries and `initial_stop`) and [0015](0015-timing-price-basis-stops.md) (data date and decision session).
- **Need:** #33 M3, the all-slots MVP (#267), through the Risk rule design pass (#761, gap ranks 1 and 3). Six of the 22 decisions a growth trader's risk management makes can't be written today. They are cap total open risk (E1), the daily or weekly loss limit (E2), shrinking size after losses (E3), stopping after a losing streak (E4), re-entering only after a stop-out was not a loss (E6), and keeping an add's risk bounded (A3, open risk only). Limit #758 is this record's open-risk part.
- **Cost:** none stored in the warehouse. The state book keeps two equities (the previous data date's and the week's anchor), two streak counters and one result per symbol. They are persisted with the rest of live state (0012). Seven field definitions with Spec text (0082), and one focused runtime test per field.

## Decision

1. **Open risk.** Two facts, as fractions of decision equity (0033), read wherever `pos` and `acct` are read:
   - `pos.open_risk` = max(`pos.last_price` − `pos.stop`, 0) × `pos.quantity` ÷ `acct.equity`. It is what the position loses from the data date's close if its stop fills at its price. A stop at or above the close counts as 0. It is unknown when the position has no stop, or when the equity isn't positive (0003).
   - `acct.open_risk` = the sum of `pos.open_risk` over open positions. It is unknown if any open position's is unknown, and 0 when no position is open.

   Gaps through a stop aren't counted. The stop is the price the author chose, not a forecast.
2. **The account's recent return.** Each is decision equity ÷ an earlier decision equity − 1, where decision equity is positions at the data date's close plus cash (0033). Both include open and realized P&L and fees.
   - `acct.last_session_return`: against the equity at the previous data date. It is the last completed session's return.
   - `acct.week_return`: against the equity at the last data date before the calendar week (Monday to Sunday) of the **decision session**. On the first decision of a week it is 0, so a weekly limit clears when the new week starts, not one session later.
   - Each is unknown until the run has the earlier equity it needs. That is the run's first decision for `last_session_return`, and every decision of the first week for `week_return`.
3. **Closed trades and streaks.** A closed trade is a position from the fill that opens it to the fill that leaves it flat, including every add and trim on the way. Its P&L is all its sales minus all its buys, minus every fee on its fills. It is a loss when the P&L is below 0, and a win otherwise.
   - This is the setup-trade definition SigmaRail already uses, flat to flat. It is **not** the report's `win_rate`, which counts each closing fill (0089). The field text says so.
   - `acct.loss_streak`: losses in a row among the most recent closed trades, across all symbols, ordered by the session each one closed. A win resets it to 0.
   - `acct.win_streak`: the same for wins. A loss resets it to 0.
   - Both are 0 before any trade closes. Trades that close in the same session count in symbol order, so a run is reproducible.
   - `sym.last_trade_return`: the symbol's most recent closed trade's P&L ÷ the sum of its buys. It is unknown before the symbol's first close in the run (or, live, in the deployment), and readable wherever `sym` is.
4. **What these facts don't change.** `pause_entries` keeps calendar days and `cooldown` keeps sessions (0033; #760 stays open). Period gates are written as Portfolio conditions on the facts above, and they clear themselves when the period rolls over. Nothing here adds an action, and no runtime default reads the facts.
5. **Live** (0012). Streaks, the anchoring equities and each symbol's last result are persisted after each decision and fill, and restored on restart. The broker can't supply them. A new deployment starts with no closed trades (streaks 0, results unknown). Deposits and withdrawals aren't separated from returns: a backtest has none, and a live record for funding changes must adjust rule 2 before one is allowed.

## Why

The Risk rule design pass found that the trader's account decisions turn on a few facts the platform already has internally but doesn't serve: the stops times the shares, the equity a session or a week ago, and how the last closed trades ended. Served as facts, each decision is an ordinary rule that the author writes, with their own thresholds (principles, "facts, not defaults").

Rejected alternatives:
- **A recent win rate or average R over the last N trades:** N would be a platform default, and the expression language has no window over trades. Streaks cover the triggers the methods give for E3 and E4. A window waits for a decision that streaks can't express.
- **Return over the last 5 sessions instead of the calendar week:** the methods' weekly limit restarts on Monday. A rolling window never clears on a fixed day.
- **Open risk from the entry price (entry − stop):** the trader's heat is what can still be lost. Once a stop is raised above the entry, entry-based risk is negative and hides the exposure that remains.
- **Open risk in dollars:** every cap the methods give is a share of equity, and `pos.weight` and `acct.cash_pct` are fractions too.
- **Trades as LEAN counts them (each closing fill):** a trim followed by a stop-out would count as a win and a loss. The trader's streak counts trades, flat to flat.

## Consequences

- **Spec:** seven fields in the field catalogs: `pos.open_risk`, `acct.open_risk`, `acct.last_session_return`, `acct.week_return`, `acct.loss_streak`, `acct.win_streak` and `sym.last_trade_return`. Each has text, a unit and a kind (0082). Generated schemas and the LEAN subset are regenerated.
- **Runtime:** the state book computes them at each decision as defined, with one focused test per field on a synthetic run. The week anchor needs a test across a week boundary and a holiday Monday.
- **Teaching:** the Risk profile (0090) adds open risk and the account results to Inputs. Limit #758 closes when this is built. Portfolio's write-up (#748) shows the E1 and E2 gates as recipes, for example `acct.open_risk + param.risk_pct <= param.max_heat` on an entry.
- **Unchanged:** `acct.drawdown`, `pause_entries`, `cooldown`, the report's metrics (0089).
