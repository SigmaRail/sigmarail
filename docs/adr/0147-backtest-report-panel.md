# 0147. A finished backtest is shown as a read-only panel in the chat, drawn from one server read of the whole run

- **Status:** Proposed. Nothing here is built until the owner accepts it.
- **Date:** 2026-12-25
- **Context doc:** [chat-panels.md](../architecture/chat-panels.md), panel 2. Builds on [0144](0144-strategy-change-panel.md) and [0089](0089-report-metrics.md). Refines [0061](0061-run-facts-and-tab-readers.md) rules 4 and 5 for one new view. Applies [0014](0014-run-input-capture.md), [0029](0029-application-boundaries.md), [0036](0036-risk-sign-off.md) and [0146](0146-connected-app-permissions.md).
- **Need:** owner request, 2026-12-25, quoted on its pull request: Claude draws charts by copying numbers by hand, so slips go unseen. It is not on the path to [#33](https://github.com/SigmaRail/sigmarail/issues/33) M3, and 0144's exception covers its own panel only, so accepting this record is the owner's exception to [0066](0066-contract-changes-and-principles.md) rule 4 for this panel.
- **Cost:** no table, no stored rows, no populate time. One new view of an existing query, additions to the compare query, one MCP tool, one panel and its tests, and checks by hand on each chat app.

## Decision

1. **`ShowSigmaRailBacktestReport(runId, compareRunId?)` opens the panel.** It is read-only, works for any strategy, and has no save. Like every tool here it also takes the workspace, which is chosen automatically when there is only one. It uses the report's own ownership check, so another workspace's run gets the same "not found" as a run that doesn't exist.
2. **The lines come from one read of the whole run:** a `series` view of `runFacts`, holding for each session the strategy's equity, SPY's total return, both drawdowns and exposure. All five derive from what the run already saved; nothing new is stored. `runFacts` pages by 260 sessions and gives SPY's raw closes, which leave out dividends, so its present views can't draw this. The panel calculates no metric.
3. **Long runs.** Up to 1,000 sessions, every session is sent. Above that the server shortens the series, keeps the first and last sessions, the highs and lows and the deepest drawdown of each line, and the panel says so. This replaces 0061 rule 5's calendar buckets for this view, because a bucket's last value can hide a low.
4. **One base for the return.** The strategy's line starts at 100 from the run's starting equity, and SPY's from the first session's close, as the report's own returns do. The last points then equal the reported returns.
5. **Order:** period, evidence status and every warning; returns, drawdowns and Sharpe; the strategy against SPY; drawdown; slippage and commission in dollars with their rates; trades by setup. The last two open under "More". Warnings never do.
6. **Before any result** the panel says what share of the rows was not point-in-time, whether the accounts were reconciled, and whether the run can be repeated exactly. "Not evaluated" is shown as not checked, never as passed.
7. **A missing value reads as unknown with its reason, never 0.** A run without a session record shows its report and says why it has no lines.
8. **Regime** shading uses only the regime the run itself recorded. A run that recorded none has no shading, and the panel says so. Results by market regime wait for 0118, which is still proposed.
9. **Compare uses shared sessions only.** The server works out both runs' returns and drawdowns over those sessions and lists the differences in period, costs, benchmark and strategy version. Sharpe is compared only when both runs cover the same sessions. Today's compare query has none of this. With no shared session, the panel says so and compares nothing.
10. **The same main numbers and warnings are the text answer,** complete without the panel (0144 rule 5). The panel then reads the series itself through the existing `GetSigmaRailRunFacts` tool, so a long series doesn't fill the conversation.
11. **Studio's drawing parts are reused, not its panels.** Studio's charts fetch their own data from its older service, so none runs in a chat panel as it stands. The return chart's drawing part (Recharts, in the shared component library) and the drawdown drawing are split from the fetching and used by both. 0144 rule 6 applies: no rules in the panel, only named tools, nothing loaded from another site.

## Why

A person deciding on a strategy needs the figures the server holds, beside the reasons to doubt them. Rejected: charts drawn by hand from copied numbers, for decisions; a link to Studio only; and a general chart of any query, which can't enforce rules 6 to 9. Later, in their own records: screen results, then a stock chart.

## Consequences

- **Done when:** run `6b2e3fd4-6420-571e-acca-b9c153addee4` ends at $1,128,873.89 (+12.89%), with SPY +15.43% and a deepest drawdown of 7.8%, equal to the report; a run of 466 sessions draws every session and one of 2,769 draws its whole span; another workspace's run is refused; it reads well on the Mac and on an iPhone in Claude Duet.
- **Studio disagrees with the report today.** It starts the strategy's line at the first session's close ($997,558.56), so it shows +13.16% for that run where the report says +12.89%. Studio must move to rule 4's base before "matches Studio" can be a test. That is a separate fix.
- **Two sources for drawdown.** The report's figure is the engine's, rounded to three decimals; the line comes from session closes (7.85% on 2024-12-18 for that run). The panel prints the report's figure.
- `benchmark_return` and `relative_return` are described as "in percent" and hold fractions (0.1543). The descriptions are corrected in the same work, with the ones 0089 already lists ([#682](https://github.com/SigmaRail/sigmarail/issues/682)).
- SPY's total return isn't saved as a series. The run saves SPY's raw closes, dividends and splits, and the server derives it. For a run saved without them it reads today's prices and warns.
- **Not verified:** a chart inside a chat panel; any panel in the phone app's normal chat or in Duet on a phone (Duet was tried from the Mac app only); the 1,000-session limit.
