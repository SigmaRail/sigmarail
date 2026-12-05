# Decision records

One decision per file. Read only the records your task touches; the index below says which.

## Process

1. **Propose:** copy [template.md](template.md) to the next number with status `Proposed`, link the section of `docs/architecture/` it implements, and open a PR.
2. **Review:** the owner reviews on the PR or in a working session. A decision reached in a session is quoted in a PR comment, so the PR keeps the record.
3. **Accept and merge:** once the owner agrees, change the status to `Accepted` with the date and PR number, and merge the PR as soon as `ci-ok` passes. The author (person or agent) merges it; the owner does not need to. This applies to PRs that change only `docs/adr/`, `docs/architecture/` and the design-record skill; code PRs follow their own review.
4. **Change:** never rewrite an accepted record's decision. Write a new record and set the old one to `Superseded by NNNN`.
5. **Implement:** implementation work is a GitHub issue labeled `design` that names the records it implements; its PRs cite them.

Long-lived rules that predate this folder remain in the repository `AGENTS.md`.

## Index

| # | Decision | Status | Read when changing |
|---|---|---|---|
| [0001](0001-design-records-in-repo.md) | Record design decisions in the repository | Accepted | the design process |
| [0002](0002-sql-first-metrics.md) | Compute metrics SQL first | Accepted | metrics, screener fields, transforms |
| [0003](0003-three-valued-logic.md) | Distinguish unknown fields, insufficient history and missing data | Accepted | expression evaluation or SQL lowering |
| [0004](0004-one-expression-grammar.md) | Use one expression and query grammar | Accepted | expression, query or rule node types |
| [0005](0005-rules-return-effects.md) | Rule actions return effects | Accepted | rules, actions, rule execution |
| [0006](0006-slot-no-match.md) | Define what no matching rule means per slot | Accepted | slot adapters, Portfolio, Risk, Execution |
| [0007](0007-explicit-run-settings.md) | Require explicit run settings | Accepted; refined by 0046 | backtest, optimization, live submission |
| [0008](0008-metric-registry-home.md) | Keep the metric registry with the module registry | Accepted | metric or module registries |
| [0009](0009-strategy-document-v3.md) | Start strategy document version 3 | Accepted | the strategy document schema |
| [0010](0010-sql-lowering-with-sqlglot.md) | Lower expressions to SQL through sqlglot (refined by 0018) | Accepted | SQL compilation or query execution |
| [0011](0011-version-1-scope.md) | Version 1 scope | Accepted | anything that adds an asset class, cadence or position type |
| [0012](0012-strategy-state.md) | Position, order and account state | Accepted (refined by 0050) | state services, rule namespaces, live recovery |
| [0013](0013-portfolio-allocation.md) | Choose among candidates with a declared allocation step | Accepted; refined by 0044 and 0045 | Portfolio slot, sizing, position limits |
| [0014](0014-run-input-capture.md) | Capture run inputs for reproducibility | Accepted | run packages, backtest data loading, optimization |
| [0015](0015-timing-price-basis-stops.md) | Decision timing, price basis and stops | Accepted; refined by 0042 | schedules, price fields, stops, Execution |
| [0016](0016-security-type-universe.md) | Classify instruments by security type and make equity universes explicit | Accepted | universe queries, screen presets, sector summaries, instrument metadata |
| [0017](0017-rs-rating-pool.md) | Rank relative strength within an instrument pool | Accepted | `rs_rating` and metrics built on it |
| [0018](0018-sql-lowering-location.md) | SQL lowering lives in SigmaRail core, keyed by node type | Accepted | SQL lowering, adding expression nodes |
| [0019](0019-retire-vera-mcp.md) | Retire the Vera MCP stack; SigmaRail MCP is the only MCP | Accepted | MCP routing, gateway, Funnel, broker data, `vera` imports |
| [0020](0020-membership-floors.md) | Membership price floors use closeunadj; compare size floors | Accepted | universe membership filters, screen presets, screener price and size fields |
| [0021](0021-source-field-names.md) | Exposed fields keep their source field name | Accepted | adding or renaming screener, catalog or MCP fields |
| [0022](0022-structure-bands-and-extension.md) | Moving-average structure bands and volatility-scaled extension metrics | Accepted | `ema21d`, EMA transforms, ATR-distance or z-scored extension metrics |
| [0023](0023-breadth-by-universe.md) | Market breadth components by point-in-time universe | Accepted | `broad_market_breadth`, McClellan breadth, regime breadth inputs |
| [0024](0024-price-history-renames.md) | Keep every stored price row; the loader applies Sharadar renames | Accepted | `sep`/`sfp` loading, `daily_prices`, ticker renames and reused symbols, price-mart inputs, LEAN map files |
| [0025](0025-v3-only.md) | Version 3 is the only strategy implementation; schema 2 is abandoned | Accepted | anything that reads, edits or runs schema 2 strategies, `PipelineDocument`, legacy editors or MCP pipeline tools |
| [0026](0026-shared-strategy-editing.md) | People and agents edit one strategy document; runs keep their own copy | Accepted | strategy saving and versioning, MCP strategy editing tools, Studio editor sync |
| [0027](0027-save-incomplete-run-valid.md) | Saving accepts an incomplete strategy; running requires a valid one | Accepted | strategy save validation, run admission, diagnostics |
| [0028](0028-resting-session-orders.md) | Resting session orders: buy stops at a pivot and limit targets | Accepted (refined by 0050) | Execution order types, sessions, fill models, entry stops |
| [0029](0029-application-boundaries.md) | One application service, one MCP, one library per layer | Accepted | where SigmaRail code goes, backend, MCP, UI, worker, anything under `studio/` |
| [0031](0031-ticker-scoped-refresh.md) | Refresh derived tables by ticker for restatements and by date for new sessions | Accepted; refined by 0032 | `sigmarail-populate`, transform freshness checks, refresh scope, per-ticker or cross-sectional transforms |
| [0032](0032-refresh-from-action-date.md) | Date-scoped transforms refresh from a restated ticker's action date | Accepted | `sigmarail-populate` refresh scope, transform `grain`, price floors in breadth or group transforms |
| [0033](0033-market-regime-and-drawdown-pause.md) | Strategies read the market regime and pause after an account drawdown | Accepted | `mkt`/`regime` namespaces, regime gates, `acct` drawdown fields, `pause_entries`, porting legacy strategies |
| [0034](0034-factor-sizing-and-rank.md) | Size positions from factors written as rules, with a cross-sectional rank | Accepted | `rank` node, query fields, Alpha confidence, Portfolio sizing rules, rank-based exits |
| [0035](0035-team-operating-model.md) | Agents work as a quant team: platform, research and independent validation | Accepted; refined by 0065 | agent roles and their models, handoffs between sessions, who may approve or merge, when a backtest counts as evidence, promotion to paper |
| [0036](0036-risk-sign-off.md) | Risk signs off on a strategy version; a run is evidence only with a prior sign-off | Accepted | Risk sign-offs, run evidence status, backtest or optimization admission |
| [0037](0037-validator-gate.md) | The Validator's decision on a strategy version gates promotion to paper | Accepted | Validator decisions, deployment admission, promotion to paper or live, owner overrides |
| [0038](0038-v3-validate-in-mcp.md) | SigmaRail MCP validates a version 3 document without saving; the schema 2 tools are removed | Accepted | MCP validate or lint tools, schema 2 MCP tools, diagnostics outside Save |
| [0039](0039-history-functions.md) | History functions are Universe query nodes over each ticker's sessions | Accepted | `lag`, rolling windows, crossovers, streaks, setup-then-trigger conditions, history in queries |
| [0040](0040-named-setups.md) | Alpha insights name their setup; Portfolio and Risk act on it | Accepted | the `insight` action, several Alpha rules matching one symbol, `cand`/`pos` setup fields, per-setup sizing or stops |
| [0041](0041-holding-ranks.md) | A holding outside the universe is ranked against the universe's population | Accepted | `rank` for held symbols, hold buffers, the capture's held rows |
| [0042](0042-unpriced-symbols.md) | Rules see whether a symbol has a price; the runtime only refuses orders it can't size | Accepted | missing bars, recycled or halted tickers, repeated data dates, allocation skips |
| [0043](0043-as-raw-conversion.md) | `as_raw` converts an adjusted price to the data date's traded price | Accepted | price bases, order prices from history or adjusted fields, pivots |
| [0044](0044-pyramid-fields.md) | Positions record their entries, so adds can be written as rules | Accepted | `pos` entry fields, `pos.r`, adding to positions, pyramiding |
| [0045](0045-group-limits.md) | Allocation can cap positions and weight per group, such as a sector | Accepted | allocation `groups`, sector or industry limits, top N per group |
| [0046](0046-cost-expressions.md) | A run's costs and fill limit are expressions over each fill | Accepted | run cost model, slippage, commissions and fees, participation limits, the fill model |
| [0047](0047-pit-classification.md) | Classification fields are read as of the data date, and say when they can't be | Accepted | `sector`, `industry`, `exchange`, `category`, `security_type` in the screener, `ticker_classification_daily` |
| [0048](0048-merge-on-green-and-lead-acceptance.md) | Merge on green; the Lead accepts records within the guidelines | Accepted; rule 3 superseded by 0065 | who merges, who accepts design records, what needs the owner |
| [0049](0049-raw-history-inputs.md) | A history input may read raw prices when its result carries no price basis | Accepted | `raw` fields inside `lag`, `window`, `count`, `since` or `value_at`; price-level history |
| [0050](0050-order-side.md) | Execution rules read the order's side | Accepted | Execution rules, `order` fields, buy-only order types, sizing of stop or limit orders |
| [0051](0051-stored-screen-membership.md) | Screen membership is stored for every session, keyed by the query's mask hash | Accepted; partly deferred by 0064 | screen or Universe membership history, saved screens, the mask hash, range lowering, `screen_membership` |
| [0052](0052-screen-metrics-rollup.md) | Each stored screen has a daily rollup of components, including an equal-weight return | Accepted | screen metrics, sector mix over time, `screen_metrics_daily`, screen indexes and comparisons |
| [0053](0053-bucket-aggregation.md) | Long ranges aggregate every session in a calendar bucket; no single day stands for a bucket | Accepted | downsampling, chart resolution, Universe history endpoints, bucketed series |
| [0054](0054-slot-authoring-facts.md) | Studio's slot authoring is built from Spec facts: slot jobs, condition trees, requirements and methods | Accepted; partly deferred by 0064 | slot headers, condition display, per-condition funnels or ticker checks, required-rule checks, method or recipe catalogs, agent rule proposals |
| [0055](0055-screen-metric-facts.md) | Rules read a declared screen's daily components as of the data date | Accepted; deferred by 0064 | the `screens` block, the `scr` namespace, breadth or screen-count gates in rules |
| [0056](0056-v1-scope-intraday-timing-and-snaptrade.md) | Version 1 adds intraday timing of daily decisions, per-strategy execution mode and SnapTrade accounts | Proposed | version 1 scope, intraday entry or exit timing, execution mode, brokers, SnapTrade, paper-to-live promotion |
| [0057](0057-stored-ema50d.md) | The 50-day EMA is a stored metric, `ema50d`, not a history node | Accepted (2026-12-04, #277), by the Lead (ADR 0048) | `ema50d`, EMA transforms, an `ema` history node, 0039's node list |
| [0058](0058-entry-values.md) | Positions keep values the author names, frozen at each entry | Accepted (2026-12-04, #277), by the Lead (ADR 0048) | `entry_values`, `first_entry`/`last_entry` namespaces, values at entry, entry pivots, `pos.sessions_since_entry` timing |
| [0059](0059-technical-fact-tables.md) | Technical facts are recipes unless they need storage; stored facts go in `tech_*` tables by refresh class | Accepted (2026-12-04, #294); partly deferred by 0064 | technical facts, `tech_*` tables, recipe vs stored column, `monthly_metrics`, transform orders 140–149 |
| [0060](0060-folds-and-confirmed-facts.md) | Stored technical folds share one seeding rule, and facts are dated when they are known | Accepted (2026-12-04, #294); partly deferred by 0064 | folds, seeded EMA and Wilder ATR lengths, fold state columns, confirmation dates, completed periods |
| [0061](0061-run-facts-and-tab-readers.md) | A run's session record is projected into queryable run facts; one reader serves Studio and MCP | Accepted (2026-12-04, #325); partly deferred by 0064 | backtest results, `run_session`/`run_slot_row`/`run_position`/`run_order`, stop levels in the trace, Backtest view, MCP report tools, `strategy_run_artifacts` |
| [0062](0062-stored-condition-results.md) | Per-ticker condition results are stored per session like screen membership, for previews before a run | Accepted (2026-12-04, #325); deferred by 0064 | Universe and Alpha previews, `condition_results`, per-ticker/per-date/run-only conditions, per-condition funnels |
| [0063](0063-scope-gate.md) | Need and cost are checked before a build or an acceptance | Accepted (2026-12-05, #345); rule 3 superseded by 0065 | issue and record scope, Need and Cost lines, the scope critic, what the Lead may accept, splitting a request into issues |
| [0064](0064-defer-unneeded-scope.md) | Parts of 0051, 0054, 0055 and 0059–0062 that no MVP gap needs are deferred | Accepted (2026-12-05, #347) | resuming deferred parts of those records, issues built from them, `tech_*` tables, run-fact tables, `condition_results`, `screens`/`scr` |
| [0065](0065-two-issue-threads-and-owner-approvals.md) | At most two issue threads, each owning one issue end to end; agents don't wait on the owner | Accepted (2026-12-05, #352) | agent sessions and their number, who owns an issue, checks as subagents, the Operator, production writes without per-write approval, promotion, what still needs the owner |
