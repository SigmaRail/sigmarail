# 0089. A run's total return, max drawdown and win rate are LEAN's statistics, stated exactly

- **Status:** Accepted (2026-12-08), by the Lead (ADR 0065 rule 8)
- **Date:** 2026-12-08
- **Context doc:** `src/sigmarail_lab/models/strategy_runs.py` (`StrategyRunRecord`, `_parse_float_rate`), `src/sigmarail/features/backtest_report.py` (`RATE_DEFINITIONS`), and LEAN's `PortfolioStatistics`, `StatisticsBuilder` and `SecurityPortfolioModel` in the SigmaRail fork. Related: [0012](0012-strategy-state.md) and [0033](0033-market-regime-and-drawdown-pause.md) (`acct.drawdown`), [0046](0046-cost-expressions.md) (costs on fills) and [0061](0061-run-facts-and-tab-readers.md) (the report reader).
- **Need:** #33 M3, the all-slots MVP (#267), and the owner's teaching priority of 2026-12-08 (#673). The example walk's results steps (PR #687) link to `total_return`, `max_drawdown` and `win_rate`, but no record defines them, so the glossary can't serve them (0083: an entry waits for its record). The Learn review (#715) found the walk's text wrong on two of the three: it called win rate a share of winning trades, and drawdown negative.
- **Cost:** none stored. Text fixes in `RATE_DEFINITIONS`; no computation changes.

## Decision

A run's three headline rates are LEAN's own portfolio statistics. They are read into `strategy_runs` as unit fractions (`_parse_float_rate` turns LEAN's "8.3%" into 0.083) and served unchanged in the report's `metrics`. SigmaRail doesn't recompute them. Each one means exactly this:

1. **`total_return` is net, over the whole run.** It is LEAN's `Net Profit`: the last daily equity value ÷ starting cash − 1. If that statistic is absent, the runtime's `Return` is used; the `Total Return` key the reader tries first doesn't exist in LEAN. Equity is cash plus holdings at their close, so the figure is after commissions, fees and slippage (0046). It includes cash dividends, which LEAN credits to cash because the run trades raw prices (`v3/lean_algorithm.py`; `v3/state.py` `dividend()`). For example, 0.12 means +12%.
2. **`max_drawdown` is the largest fall over the whole run, as a positive fraction.** It is LEAN's `Drawdown`: the largest fall of the daily equity curve from its previous high, as a share of that high, over every day of the run. It is rounded to three decimals (0.083 is an 8.3% fall) and is 0 for a run with fewer than two days. It is stored positive; a display may add a minus sign. It never resets.
   - It is not `acct.drawdown`, the rule field (0012, 0033). That field is measured only at decisions, from a peak that restarts when an entry pause ends. So a rule can see a smaller fall than the run's `max_drawdown`.
3. **`win_rate` counts closing fills after fees, not trades.** It is LEAN's portfolio `Win Rate`. Every fill that reduces a position is one record, and its profit is the fill's price gain on the shares it closed minus 2 × that fill's fee. The rate is the share of records with profit above $0; a record at exactly $0 counts as a loss. It is rounded to a whole percent. So a position sold in three fills counts three times, slippage is in the fill prices, and open positions don't count.
4. **The report's other win rates are always named with their population:** `closed_record_win_rate` (LEAN's closed trades, before fees) and the by-setup `win_rate` (SigmaRail's trades, before fees). Neither is called "win rate" alone. `RATE_DEFINITIONS` carries their exact text.
5. **Changing any of the three is a redefinition** (0066): a different source, a gross figure or a per-trade headline win rate needs a new record and the owner's yes.

## Why

The numbers are already computed and stored. Only their meaning was undecided, and it was taught wrong. Recording LEAN's definitions as they stand keeps every past run comparable, and lets the glossary, the report and agents say the same thing. Recomputing them now would be a redesign with no record behind it, and would split old runs from new ones.

## Consequences

- `RATE_DEFINITIONS` must agree with rules 1–3. Today it says "in percent" for `metrics.total_return`, `metrics.annual_return` and `metrics.win_rate`, but the values are fractions. `metrics.max_drawdown` doesn't say it is positive or that it never resets. These strings are fixed in the same goal that adds the glossary entries.
- The glossary (#682) gains `total_return`, `max_drawdown` and `win_rate`, citing this record.
