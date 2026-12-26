# 0147. Result panels: backtest report and trade explainer

- **Status:** Proposed. Nothing here is built until the owner accepts it.
- **Date:** 2026-12-25
- **Context doc:** [chat-panels.md](../architecture/chat-panels.md), panel 2. Builds on [0144](0144-strategy-change-panel.md) and [0089](0089-report-metrics.md). Refines [0061](0061-run-facts-and-tab-readers.md) rules 4 and 5 for two new views, and lifts for the `series` view the 260-session limit [0064](0064-defer-unneeded-scope.md) keeps. The trade explainer is the reader 0061 rule 1's amendment of 2026-12-09 waited for before recording market, regime and parameter values; rule 14 also refines 0061 rules 1 and 2 by saving the whole screen row of an ordered ticker, where 0061 copies only the fields a condition names and leaves the row in the run package. Applies [0014](0014-run-input-capture.md), [0029](0029-application-boundaries.md), [0036](0036-risk-sign-off.md) and [0146](0146-connected-app-permissions.md).
- **Need:** two owner requests, 2026-12-25, quoted on the pull request. Claude draws charts by copying numbers by hand, so slips go unseen; and a run names the rule behind a trade without every value the rule read. Neither is on the path to [#33](https://github.com/SigmaRail/sigmarail/issues/33) M3, and 0144's exception covers its own panel only, so accepting this record is the owner's exception to [0066](0066-contract-changes-and-principles.md) rule 4 for both panels and for rule 14's additions to the session record, including the whole screen row. Nothing existing is removed or redefined.
- **Cost:** no table and no populate time. Two new views of an existing query, additions to the compare query, two MCP tools, two panels and their tests, and checks by hand on each chat app. Rule 14 also changes the runtime's session record, with runtime and LEAN tests, and adds about 0.5% to a run's size (measured below).

## Decision

1. **`ShowSigmaRailBacktestReport(runId, compareRunId?)` opens the panel.** It is read-only, works for any strategy, and has no save. Like the other run tools it also takes the workspace, which is chosen automatically when there is only one. It uses the report's own ownership check, so another workspace's run gets the same "not found" as a run that doesn't exist.
2. **The lines come from one read of the whole run:** a `series` view of `runFacts`, holding for each session the strategy's equity, the benchmark's total return, both drawdowns and exposure. The benchmark is the one the run was set to use, usually SPY. All five are worked out from the run's session record and nothing new is stored. Today `runFacts` gives pages of 260 sessions with the benchmark's raw closes, dividends and splits, so a client would have to join the pages and work out the total return and drawdowns itself. The panel calculates no metric.
3. **Long runs.** Up to 1,000 sessions, every session is sent. Above that the server shortens the series, keeps the first and last sessions, the highs and lows and the deepest drawdown of each line, and the panel says so. 0061 rule 5's calendar buckets, which 0064 defers, don't apply to this view, because a bucket's last value can hide a low.
4. **One base for the return.** The strategy's line starts at 100 from the run's starting equity, and the benchmark's from the first session's close, as the report's own returns do. The last points then equal the reported returns, to the report's rounding.
5. **Order:** period, evidence status and every warning; returns, drawdowns and Sharpe; the strategy against the benchmark; drawdown; slippage, commission and fees in dollars, with the rates for slippage and commission; trades by setup. The last two open under "More". Warnings never do.
6. **Before any result** the panel says what share of the Universe rows had a classification that was not point-in-time (the only point-in-time share a run records), whether the accounts were reconciled, and whether the run can be repeated exactly. "Not evaluated" is shown as not checked, never as passed.
7. **A missing value reads as unknown with its reason, never 0.** A run without a session record shows its report and says why it has no lines.
8. **Regime** shading uses only the regime the run itself recorded. A run that recorded none has no shading, and the panel says so. Results by market regime wait for 0118, still proposed in [#1200](https://github.com/SigmaRail/sigmarail/pull/1200). The example run below had its risk switch on in 44 of 250 sessions, so those are shaded.
9. **Compare uses shared sessions only.** The compare query gains new, separately named fields: both runs' lines, returns and drawdowns over those sessions, and the differences in period, costs, benchmark and strategy hash. Its present fields keep their meaning, including the whole-run Sharpe difference, which the panel shows only when both runs cover the same sessions. Today that query gives whole-run differences and each run's period, nothing over shared sessions. A panel opened with a second run gets the comparison in the same answer; a run picked later is read through the existing `CompareSigmaRailBacktests` tool. With no shared session, the panel says so and compares nothing.
10. **The same main numbers and warnings are the text answer,** complete without the panel (0144 rule 5). Rule 15 says how the lines arrive.
11. **Studio's drawing parts are reused, not its panels.** Studio's charts fetch their own data from its older service, so none runs in a chat panel as it stands. The return chart's drawing part (Recharts, in the shared component library) and the drawdown drawing are split from the fetching and used by both. 0144 rule 6 applies: no rules in the panel, only named tools, nothing loaded from another site.
12. **The trade explainer opens from a trade in the report,** by run ID, ticker and entry session (the session of the trade's first fill), because one run can hold several trades in a ticker. `ShowSigmaRailTradeExplainer(runId, ticker, entrySession)` opens it directly; from the report it draws in the same panel. It is one `trade` view of `runFacts`, with rule 1's ownership check. In order:
    - the screen row, then the Alpha rule and its setup;
    - the Portfolio target, and any limit that cut it;
    - the order and its fills, with slippage in dollars and basis points;
    - every stop change, or "no stop was set";
    - the rule that closed the trade, or "still open".

    Each rule shows its label, whether it matched, and what it read. Labels come from the copy of the strategy stored with the run, not from today's version; without a copy, the rule's ID is shown.
13. **It shows only what the run recorded** and never evaluates a rule again on today's data. A gap says "not recorded". That differs from a value the run recorded as missing, which says "no value", and from a rule that was skipped, which says why.
14. **New runs record every value a matched rule's condition read,** each stored once:
    - Already recorded: position, account, screen, candidate, group, order and other per-ticker values beside the rule, and the risk switch (on or off, and its score) once per session.
    - Added: the market signals the strategy names, once per session, with a missing one kept as missing; and the run's parameter values, once per run. A rule's values are joined from these when read, never copied into each rule.
    - Added by this record, not in the owner's request: the screen's returned row for each ticker ordered that session. Without it, the explainer's first line would be a gap in new runs too.

    This covers what a rule's condition read. A value read only by its action, such as a size or a stop price, shows as the result the run recorded. Older runs keep the gap and say so.
15. **Every panel's tool returns one read for the person and the agent:** the chart's data, and the same facts as text with units, dates covered, warnings, and the IDs to look further. Both come from the same server read, so they can't disagree. The text never lists a long series; it gives the main numbers and says how to read the rest.

## Why

A person deciding on a strategy needs the figures the server holds, beside the reasons to doubt them. Rejected: charts drawn by hand from copied numbers, for decisions; a link to Studio only; and a general chart of any query, which can't enforce rules 6 to 9.

**Why the values go in the session record.** They already exist in the run package, the run's captured inputs (0014), and the owner asked to use stored values where they exist. This record departs from that, so accepting it accepts the copy: that file stays on the machine that ran the backtest, the backend can't read it, and no rule says how long it is kept. It is also large: 161 MB for the longest run. Copying the few values needed is far smaller:

| Added to the session record | Example run (14.5 MB, 250 sessions) | Longest stored run (171.6 MB, 2,769 sessions) |
|---|---|---|
| six market values, once per session (chosen) | +56 KB (+0.39%) | +0.62 MB (+0.36%) |
| the screen row for each of 250 orders (chosen) | +19 KB (+0.13%) | not measured |
| parameter values, once per run (chosen) | under 0.1 KB | under 0.1 KB |
| two market values in every Alpha and Portfolio rule (rejected) | +2.5 MB (+17%) | +29.6 MB, to 201.2 MB: over the 200 MB limit |

**Later, each in its own record, in this order:** screen results with a funnel (the stocks each condition removes); stock chart; market conditions (trend, breadth, McClellan, 2-year yield, entry gate); strategy comparison (what changed, beside its effect on results); paper against backtest; data health (the last good date of each table).

## Consequences

- **Done when:** run `6b2e3fd4-6420-571e-acca-b9c153addee4` ends at $1,128,873.89 (+12.89%), with SPY +15.43% and a deepest drawdown of 7.8%, equal to the report; a run of 466 sessions draws every session and one of 2,769 draws its whole span; another workspace's run is refused; both panels read well on the Mac and on an iPhone in Claude Duet.
- **Done when, trade explainer:** in the same run, FOXA's trade entered 2024-07-01 shows 574 shares bought at $34.2053, setup a1, target weight 1.96%, slippage $48.96 and no stop set; and its sale on 2025-03-10 by p1 shows the position open, the risk switch on with score 1.0, and "not recorded" for the market signals behind that score. In a new run, every matched rule shows the values its condition read.
- **Studio's trade window already lists a trade's decisions,** joining them in the browser from several reads. It moves to the `trade` view, so there is one answer to "why this trade" (principle 8).
- **Studio disagrees with the report today.** It starts the strategy's line at the first session's close ($997,558.56), so it shows +13.16% for that run where the report says +12.89%. Studio must move to rule 4's base before "matches Studio" can be a test. That is a separate fix.
- **Two sources for drawdown.** The report's figure is the engine's, rounded to three decimals; the line comes from session closes (7.85% on 2024-12-18 for that run). The panel prints the report's figure.
- `benchmark_return` and `spy_return` are described as "in percent", and `relative_return` as "percentage points", but all three hold fractions (0.1543 for 15.43%). The descriptions are corrected in the same work ([#682](https://github.com/SigmaRail/sigmarail/issues/682)).
- **The benchmark's total return isn't saved as a series.** The run saves its raw closes, dividends and splits, and the server derives the series. For a run saved without them the report reads today's prices, warns, and gives no series: the panel then draws no benchmark line and says why.
- **Not verified:** a chart inside a chat panel; any panel in the phone app's normal chat or in Duet on a phone (Duet was tried from the Mac app only); the 1,000-session limit; how a chat app hands a panel the chart's data without also putting it in the conversation (if it can't, the panel asks for the same read itself through `GetSigmaRailRunFacts`); the size of rule 14's additions in a real new run, since the table was worked out from stored runs.
