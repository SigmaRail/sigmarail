# Decision records

One decision per file. Read only the records your task touches; the index below says which.

## Process

1. **Propose:** copy [template.md](template.md) to the next number with status `Proposed`, link the section of `docs/architecture/` it implements, and open a PR.
2. **Review:** the owner reviews on the PR or in a working session. A decision reached in a session is quoted in a PR comment, so the PR keeps the record.
3. **Accept and merge:** once the owner agrees, or the Lead accepts it under ADR 0065 rule 8 (removals, renames and redefinitions still need the owner, ADR 0066), change the status to `Accepted` with the date and PR number, and merge the PR as soon as `ci-ok` passes. The author (person or agent) merges it; the owner does not need to. This applies to PRs that change only `docs/adr/`, `docs/architecture/` and the design-record skill; code PRs follow their own review.
4. **Change:** never rewrite an accepted record's decision. Write a new record and set the old one to `Superseded by NNNN`.
5. **Implement:** implementation work is a GitHub issue labeled `design` that names the records it implements; its PRs cite them. The PR that finishes a record updates its **Built** cell in the index.

Every record is checked against the owner's [principles](../architecture/principles.md); the [contract map](../architecture/contracts.md) says what each contract surface is and how it may change (ADR 0066). Long-lived rules that predate this folder remain in the repository `AGENTS.md`.

## Index

Built: `yes`, `partly` or `no`, with the pull requests that built it and the issues that remain; `deferred` by 0064; `rule` for a standing rule with nothing to build; `process` for how the team works. Accepted decisions the code does not yet follow are listed in [contracts.md](../architecture/contracts.md#known-gaps-between-records-and-code).

### Principles, scope and process

| # | Decision | Status | Built | Read when changing |
|---|---|---|---|---|
| [0001](0001-design-records-in-repo.md) | Record design decisions in the repository | Accepted | process | the design process |
| [0011](0011-version-1-scope.md) | Version 1 scope | Accepted | scope | anything that adds an asset class, cadence or position type |
| [0056](0056-v1-scope-intraday-timing-and-snaptrade.md) | Version 1 adds intraday timing of daily decisions, per-strategy execution mode and SnapTrade accounts | Proposed | — | version 1 scope, intraday entry or exit timing, execution mode, brokers, SnapTrade, paper-to-live promotion |
| [0035](0035-team-operating-model.md) | Agents work as a quant team: platform, research and independent validation | Accepted; refined by 0065 and 0085 | process | agent roles and their models, handoffs between sessions, who may approve or merge, when a backtest counts as evidence, promotion to paper |
| [0048](0048-merge-on-green-and-lead-acceptance.md) | Merge on green; the Lead accepts records within the guidelines | Accepted; rule 2's guidelines superseded by 0066, rule 3 by 0065 | process | who merges, who accepts design records, what needs the owner |
| [0063](0063-scope-gate.md) | Need and cost are checked before a build or an acceptance | Accepted (2026-12-05, #345); rule 3 superseded by 0065 | process | issue and record scope, Need and Cost lines, the scope critic, what the Lead may accept, splitting a request into issues |
| [0064](0064-defer-unneeded-scope.md) | Parts of 0051, 0054, 0055 and 0059–0062 that no MVP gap needs are deferred | Accepted (2026-12-05, #347) | process | resuming deferred parts of those records, issues built from them, `tech_*` tables, run-fact tables, `condition_results`, `screens`/`scr` |
| [0065](0065-two-issue-threads-and-owner-approvals.md) | At most two issue threads, each owning one issue end to end; agents don't wait on the owner | Accepted (2026-12-05, #352); rule 8 refined by 0066; rules 2 and 4 superseded by 0085 | process | agent sessions and their number, who owns an issue, checks as subagents, the Operator, production writes without per-write approval, promotion, what still needs the owner |
| [0066](0066-contract-changes-and-principles.md) | Contracts change only by the principles and the change rules; removals need the owner | Accepted (2026-12-05, #355) | process | the principles, the contract map, adding, removing, renaming or redefining any contract surface |
| [0085](0085-standing-team-and-live-review.md) | A standing team, one agent per role, reviews work live on port 4300 | Accepted (2026-12-08, #696); amended (#705): one goal branch and pull request; amended: 4300 is the primary build; amended (2026-12-09): rule 2 splits the LEAN runtime area into Python runtime and LEAN fork and image | process | standing roles and how many items are in flight, the goal branch, the shared work folder (the main checkout, on the goal branch) and single pull request, staging rebuilds, who commits and pushes, the sign-off checklist, one developer per code area, domain truth in teaching text, the review slot on port 4300, who reviews before ready, messages between roles, who merges, routing owner feedback |

### Strategy document, slots and rules

| # | Decision | Status | Built | Read when changing |
|---|---|---|---|---|
| [0005](0005-rules-return-effects.md) | Rule actions return effects | Accepted | yes (#64) | rules, actions, rule execution |
| [0006](0006-slot-no-match.md) | Define what no matching rule means per slot | Accepted | yes (#68) | slot adapters, Portfolio, Risk, Execution |
| [0009](0009-strategy-document-v3.md) | Start strategy document version 3 | Accepted | yes (#68) | the strategy document schema |
| [0012](0012-strategy-state.md) | Position, order and account state | Accepted (refined by 0050) | yes (#63) | state services, rule namespaces, live recovery |
| [0013](0013-portfolio-allocation.md) | Choose among candidates with a declared allocation step | Accepted; refined by 0044 and 0045 | yes (#63) | Portfolio slot, sizing, position limits |
| [0025](0025-v3-only.md) | Version 3 is the only strategy implementation; schema 2 is abandoned | Accepted | partly (#84; #123) | anything that reads, edits or runs schema 2 strategies, `PipelineDocument`, legacy editors or MCP pipeline tools |
| [0026](0026-shared-strategy-editing.md) | People and agents edit one strategy document; runs keep their own copy | Accepted | yes (#96, #98) | strategy saving and versioning, MCP strategy editing tools, Studio editor sync |
| [0027](0027-save-incomplete-run-valid.md) | Saving accepts an incomplete strategy; running requires a valid one | Accepted | yes (#95, #96) | strategy save validation, run admission, diagnostics |
| [0033](0033-market-regime-and-drawdown-pause.md) | Strategies read the market regime and pause after an account drawdown | Accepted; refined by 0096 | yes (#115) | `mkt`/`regime` namespaces, regime gates, `acct` drawdown fields, `pause_entries`, porting legacy strategies |
| [0034](0034-factor-sizing-and-rank.md) | Size positions from factors written as rules, with a cross-sectional rank | Accepted | yes (#117) | `rank` node, query fields, Alpha confidence, Portfolio sizing rules, rank-based exits |
| [0036](0036-risk-sign-off.md) | Risk signs off on a strategy version; a run is evidence only with a prior sign-off | Accepted | no (no issue) | Risk sign-offs, run evidence status, backtest or optimization admission |
| [0037](0037-validator-gate.md) | The Validator's decision on a strategy version gates promotion to paper | Accepted; amended 2026-12-11 (owner: an `accept` is required) | no (no issue) | Validator decisions, deployment admission, promotion to paper or live, owner overrides |
| [0040](0040-named-setups.md) | Alpha insights name their setup; Portfolio and Risk act on it | Accepted | yes (#171) | the `insight` action, several Alpha rules matching one symbol, `cand`/`pos` setup fields, per-setup sizing or stops |
| [0042](0042-unpriced-symbols.md) | Rules see whether a symbol has a price; the runtime only refuses orders it can't size | Accepted; refined by 0096 | yes (#186) | missing bars, recycled or halted tickers, repeated data dates, allocation skips |
| [0044](0044-pyramid-fields.md) | Positions record their entries, so adds can be written as rules | Accepted | yes (#223) | `pos` entry fields, `pos.r`, adding to positions, pyramiding |
| [0045](0045-group-limits.md) | Allocation can cap positions and weight per group, such as a sector | Accepted | partly (#232; Studio editor #230) | allocation `groups`, sector or industry limits, top N per group |
| [0054](0054-slot-authoring-facts.md) | Studio's slot authoring is built from Spec facts: slot jobs, condition trees, requirements and methods | Accepted; partly deferred by 0064; rule 1 refined by 0090 (header retired); rules 1–2 resumed for #664, rule 4's `coverage` kind for #667 (0064 rule 1, built by 0086) | partly (#278); rules 1–2 #664/#656; rule 4 coverage #667; rest deferred | slot headers, condition display, per-condition funnels or ticker checks, required-rule checks, method or recipe catalogs, agent rule proposals |
| [0058](0058-entry-values.md) | Positions keep values the author names, frozen at each entry | Accepted (2026-12-04, #277), by the Lead (ADR 0048); refined by 0096 | no (#271) | `entry_values`, `first_entry`/`last_entry` namespaces, values at entry, entry pivots, `pos.sessions_since_entry` timing |
| [0073](0073-max-weight-overflow.md) | The author chooses whether a target above `max_weight` is clipped or skipped | Accepted | — | allocation `max_weight`, `max_weight_overflow`, `capped_max_weight`, sizing above a per-name cap |
| [0075](0075-insight-age.md) | Rules read how many sessions ago the candidate's insight was set: `cand.sessions_since_insight` | Accepted (2026-12-08, #652); refined by 0096 | — | `cand` fields, insight age, stale signals, `period_days`, Portfolio entry guards |
| [0076](0076-allocation-limits-read-market.md) | Allocation limits can read the market and the regime | Superseded by 0095 | — | allocation limits, `mkt` or `regime` in `max_exposure`, `max_positions`, `max_weight`, `cash_buffer` or group limits, regime-scaled exposure |
| [0077](0077-allocation-tie-break.md) | The author states the last allocation tie-break | Proposed | — | allocation `order_by`, ties, `row.ticker`, `order_by_not_unique` |
| [0081](0081-slot-fixed-behaviours.md) | What each slot does on its own is listed in the Spec's slot table, each item with its record | Accepted (2026-12-08, #676); rule 1 amended by 0090 (`fixed` removed, slot header retired) | — (#656) | the runtime's fixed slot behaviours, `SlotRules.fixed` (removed; see 0090), design §4.6, `exit_fraction` and Portfolio targets, insight lifetime, pause timing, whole-share sizing |
| [0090](0090-slot-profile.md) | Each slot is described in one served shape: Does, Inputs, Capabilities, Outputs; its limits are issues | Accepted (2026-12-08, #746); amended 2026-12-09 (rule 4a, #673; rule 7, header retired, profile in the Learn sidecar, slot questions rewritten, #810) | no (#746–#750) | slot headers, slot questions (0054 rule 1 text), `SlotRules.profile`, Learn `slot:` topics, slot limits, removing `fixed`, run numbers checked against a pinned run |
| [0091](0091-account-risk-and-results-facts.md) | Rules read open risk, the account's recent return and the losing streak | Accepted (2026-12-08); amended 2026-12-09 (rule 2, first week; `acct.high_water_equity`); refined by 0096 | no (#761) | `pos.open_risk`, `acct.open_risk`, `acct.last_session_return`, `acct.week_return`, `acct.loss_streak`, `sym.last_trade_return`, portfolio heat, loss limits, losing streaks |
| [0092](0092-position-trade-history-facts.md) | Positions record their trims and the size of their entries | Accepted (2026-12-08) | no (#761) | `pos.trim_count`, `pos.first_entry_quantity`, `pos.last_entry_quantity`, `pos.peak_quantity`, partial sales, scaling out, smaller adds |
| [0093](0093-position-mark.md) | Risk can mark a position for a number of sessions | Accepted (2026-12-09); refined by 0096 | no (#761) | `set_mark` action, `pos.mark_sessions_left`, the 8-week hold |
| [0095](0095-allocation-limits-read-market.md) | Allocation limits can read the market and the regime | Accepted (2026-12-09) | no (#773) | `mkt` and `regime` in allocation limits, regime exposure, `max_exposure`, `max_positions`, `cash_buffer`, group limits |
| [0096](0096-decide-and-trade-at-the-close.md) | A strategy can decide and trade at the close | Accepted (2026-12-09); amended 2026-12-09 (mode titles, intraday extension point; rule 3, session counts from the fill session, breakout-day recipe, first-week `week_return`) | no (#816) | `schedule.decide: at_close`, decision timing, market-on-close, order sessions after a close decision, data date D |
| [0097](0097-universe-members-after-rules-preview.md) | The Universe page previews members after the Universe rules, for the document as edited | Accepted (2026-12-09, #812) | — | Universe after-rules preview, shared Universe step, `members_after_rules`, `matched` |
| [0098](0098-live-decisions-at-the-close.md) | Live at the close: decide on stand-in rows cut at 15:45 ET, send market-on-close orders by 15:48:30 | Accepted (2026-12-09, #819) | — | live `at_close` times, stand-in rows and field kinds, deploy check, order timing, closing sales near the cutoff |
| [0099](0099-live-session-inputs.md) | A paper deployment reads each session's inputs from a per-session capture file, written after the daily load | Accepted (2026-12-09, #883) | — | live capture producer and timing, per-session files and hashes, live run spec, live session record |
| [0100](0100-paper-deployment-hosting.md) | Paper deployments run in their own Compose service, which launches and supervises one LEAN live container per deployment | Accepted (2026-12-09, #883) | — | `paper-runner` service, live containers, clock check, broker key secrets |
| [0101](0101-decision-timeline.md) | One decision timeline, from the Spec, lines up backtest, paper and live by decision session and names every difference | Accepted (2026-12-11, #925) | — | decision timeline, when a strategy decides and fills by stage, stand-in gap, allowed backtest-vs-paper differences, parity test |
| [0102](0102-parameter-unit.md) | A number parameter may carry a unit, so its value reads correctly | Accepted (2026-12-11) | no | parameter unit, how a parameter's value reads, definition meaning from its expression |
| [0103](0103-served-deployment-states-and-checks.md) | The backend serves paper deployment states and every promotion check; clients switch on codes, never on sentences | Accepted (2026-12-11, #970); rule 7 amended 2026-12-11 (who acts and what is on record, #1023) | no | runner statuses, deployment fields (slot, ended, account, sale, start, sell), the gate's checks list, refusal codes and words |
| [0094](0094-portfolio-first-target-wins.md) | In Portfolio, the first matching target wins | Accepted (2026-12-09) | no (#771, #770) | Portfolio terminal targets, `also_true` in Portfolio traces, one target per symbol (#770) |
| [0082](0082-field-and-action-text.md) | Every field a rule reads and every action it returns carries a title, a unit and a meaning in the Spec | Accepted (2026-12-08, #676); amended for #680, #681, #733 and #864/#863 | — | `FieldSpec` text, field titles and units, action and allocation field text, namespace names, `mkt`/`regime` descriptions, field-row `summary`/`unit_text`/`display`, `problem_groups` |
| [0086](0086-coverage-requirements-served.md) | Coverage requirements are Spec data, returned beside diagnostics and never blocking | Accepted (2026-12-08, #697) | — (#667) | `sigmarail_spec.requirements`, `requirements` on Validate and Save, coverage items, editor notes about stops, cooldowns and holdings sizing |
| [0088](0088-expression-node-text.md) | Every expression node carries a title, a meaning and an example in the Spec | Accepted (2026-12-08) | no (#728; #729, #730) | node text, `nodes` in authoring, the expression picker, Learn `node:` topics, `EXPRESSIONS.md` |

### Expressions and queries

| # | Decision | Status | Built | Read when changing |
|---|---|---|---|---|
| [0003](0003-three-valued-logic.md) | Distinguish unknown fields, insufficient history and missing data | Accepted | yes (#35) | expression evaluation or SQL lowering |
| [0004](0004-one-expression-grammar.md) | Use one expression and query grammar | Accepted | yes (#35) | expression, query or rule node types |
| [0010](0010-sql-lowering-with-sqlglot.md) | Lower expressions to SQL through sqlglot (refined by 0018) | Accepted | yes (#35) | SQL compilation or query execution |
| [0018](0018-sql-lowering-location.md) | SQL lowering lives in SigmaRail core, keyed by node type | Accepted | yes (#35) | SQL lowering, adding expression nodes |
| [0039](0039-history-functions.md) | History functions are Universe query nodes over each ticker's sessions | Accepted | yes (#176) | `lag`, rolling windows, crossovers, streaks, setup-then-trigger conditions, history in queries |
| [0041](0041-holding-ranks.md) | A holding outside the universe is ranked against the universe's population | Accepted | yes (#170) | `rank` for held symbols, hold buffers, the capture's held rows |
| [0043](0043-as-raw-conversion.md) | `as_raw` converts an adjusted price to the data date's traded price | Accepted; refined by 0096 | yes (#221) | price bases, order prices from history or adjusted fields, pivots |
| [0049](0049-raw-history-inputs.md) | A history input may read raw prices when its result carries no price basis | Accepted | yes (#219) | `raw` fields inside `lag`, `window`, `count`, `since` or `value_at`; price-level history |
| [0071](0071-screener-source-reads-sibling-tables.md) | The version 3 `screener` source reads the screener's sibling tables, so a built-in screen is a Universe query | Accepted; rule 5 amended 2026-12-11 (columns one by one, #984); rule 5's check refined by 0106 | — | the `screener` source and `row` catalog, screener sibling tables, joins in query or range lowering, screen → version 3 conversion, "Use in strategy" |
| [0105](0105-fundamentals-on-their-filing-date.md) | Fundamentals count from the session after they were filed, in the version that was filed | Accepted (2026-12-11, #997) | no (#983) | SF1, `arq`/`ary`/`art` and their derived tables, `daily_fundamentals`, restated (MR) columns and ranks, `daily_fundamentals_restated`, filing-date fact fields |
| [0106](0106-fundamental-ratings-read-point-in-time-inputs.md) | The fundamental ratings read only point-in-time inputs | Accepted (2026-12-11, #1013) | no (#983) | `screener_ratings` inputs: ART margins, DAILY valuation columns, `sicindustry` as of the data date, `is_bull_market`, point-in-time list entries |
| [0055](0055-screen-metric-facts.md) | Rules read a declared screen's daily components as of the data date | Accepted; deferred by 0064 | deferred | the `screens` block, the `scr` namespace, breadth or screen-count gates in rules |

### Runs and execution

| # | Decision | Status | Built | Read when changing |
|---|---|---|---|---|
| [0007](0007-explicit-run-settings.md) | Require explicit run settings | Accepted; refined by 0046, 0087 | yes (#60, #69) | backtest, optimization, live submission |
| [0014](0014-run-input-capture.md) | Capture run inputs for reproducibility | Accepted | yes (#65, #69) | run packages, backtest data loading, optimization |
| [0015](0015-timing-price-basis-stops.md) | Decision timing, price basis and stops | Accepted; refined by 0042, 0080, 0096 | yes (#49, #134) | schedules, price fields, stops, Execution |
| [0028](0028-resting-session-orders.md) | Resting session orders: buy stops at a pivot and limit targets | Accepted (refined by 0050, 0080, 0087, 0096); amended 2026-12-09 (rule 6, confirmed cancel before a closing sale, #807; rule 4, entry-bar stop after a limit entry is known, #769) | yes (#235) | Execution order types, sessions, fill models, entry stops |
| [0046](0046-cost-expressions.md) | A run's costs and fill limit are expressions over each fill | Accepted; refined by 0087 | yes (#242) | run cost model, slippage, commissions and fees, participation limits, the fill model |
| [0087](0087-limit-fills-capped-at-the-limit.md) | Slippage never moves a limit fill past its limit | Accepted (2026-12-08, #717); refined by 0096 | no (#717) | limit and stop_limit fills, slippage caps, the fill model, version 1 slippage |
| [0050](0050-order-side.md) | Execution rules read the order's side | Accepted; refined by 0096 | yes (#235) | Execution rules, `order` fields, buy-only order types, sizing of stop or limit orders |
| [0072](0072-execution-covers-every-side.md) | Validation checks that Execution always matches a buy and a sell; a rule places one order | Accepted | — | Execution rules, `uncovered_side`, `multiple_orders`, `NotRunnable`, Execution coverage in Validate |
| [0078](0078-entry-stop-lifetime-and-price.md) | An entry stop rests one session at an authored raw price; the trace states gap fills | Accepted (2026-12-08, #654); refined by 0096 | — | entry stops, buy stops at a pivot, how long an entry order lives, pivot price sources, gap-up fills, `entry_fill` in the trace |
| [0079](0079-pending-orders-as-rules.md) | Execution rules decide what happens to a pending order | Proposed | — | the pending-order skip, `order.pending_*` fields, `keep_order`/`cancel_order`, cancel and replace |
| [0080](0080-validate-refuses-what-the-runtime-cannot-run.md) | Check and Validate refuse orders and schedules the v3 runtime can't run | Accepted (2026-12-08, #674); refined by 0096 | yes (#674) | Execution order types and sessions, `schedule.minutes`, `unsupported_order`, `unsupported_schedule`, what the runtime supports |
| [0061](0061-run-facts-and-tab-readers.md) | A run's session record is projected into queryable run facts; one reader serves Studio and MCP | Accepted (2026-12-04, #325); partly deferred by 0064; amended 2026-12-09 (rule 1, row values read, #805); refined by 0096 | partly (#327, #329); #330, #331 open; rest deferred | backtest results, `run_session`/`run_slot_row`/`run_position`/`run_order`, stop levels in the trace, Backtest view, MCP report tools, `strategy_run_artifacts` |
| [0084](0084-orders-name-their-rules.md) | Each order and closed trade names the rules behind it and the sessions it was decided and filled | Accepted (2026-12-08, #676); refined by 0096 | — (#668) | order records, closed trades, `target_rule`, `risk_rules`, `exit_rule`, `exit_kind`, insight origin, Trades' Why? |
| [0089](0089-report-metrics.md) | A run's total return, max drawdown and win rate are LEAN's statistics, stated exactly | Accepted (2026-12-08) | yes (describes today; RATE_DEFINITIONS text fix with #682) | `total_return`, `max_drawdown`, `win_rate`, `closed_record_win_rate`, by-setup win rates, `RATE_DEFINITIONS`, results glossary entries |
| [0062](0062-stored-condition-results.md) | Per-ticker condition results are stored per session like screen membership, for previews before a run | Accepted (2026-12-04, #325); deferred by 0064 | deferred | Universe and Alpha previews, `condition_results`, per-ticker/per-date/run-only conditions, per-condition funnels |

### Data and metrics

| # | Decision | Status | Built | Read when changing |
|---|---|---|---|---|
| [0002](0002-sql-first-metrics.md) | Compute metrics SQL first | Accepted | rule | metrics, screener fields, transforms |
| [0008](0008-metric-registry-home.md) | Keep the metric registry with the module registry | Accepted | rule | metric or module registries |
| [0016](0016-security-type-universe.md) | Classify instruments by security type and make equity universes explicit | Accepted | yes (#41) | universe queries, screen presets, sector summaries, instrument metadata |
| [0017](0017-rs-rating-pool.md) | Rank relative strength within an instrument pool | Accepted | no (no issue; ranks are still one shared percentile) | `rs_rating` and metrics built on it |
| [0020](0020-membership-floors.md) | Membership price floors use closeunadj; compare size floors | Accepted | partly (#62; floor choice open on #33) | universe membership filters, screen presets, screener price and size fields |
| [0021](0021-source-field-names.md) | Exposed fields keep their source field name | Accepted | rule | adding or renaming screener, catalog or MCP fields |
| [0022](0022-structure-bands-and-extension.md) | Moving-average structure bands and volatility-scaled extension metrics | Accepted; refined by 0096 | partly (#337; rest #77) | `ema21d`, EMA transforms, ATR-distance or z-scored extension metrics |
| [0023](0023-breadth-by-universe.md) | Market breadth components by point-in-time universe | Accepted | no (#77) | `broad_market_breadth`, McClellan breadth, regime breadth inputs |
| [0024](0024-price-history-renames.md) | Keep every stored price row; the loader applies Sharadar renames | Accepted | partly (#140, #213; #75, #229) | `sep`/`sfp` loading, `daily_prices`, ticker renames and reused symbols, price-mart inputs, LEAN map files |
| [0031](0031-ticker-scoped-refresh.md) | Refresh derived tables by ticker for restatements and by date for new sessions | Accepted; refined by 0032; detection and refresh range superseded by 0068 | yes (#111) | `sigmarail-populate`, transform freshness checks, refresh scope, per-ticker or cross-sectional transforms |
| [0032](0032-refresh-from-action-date.md) | Date-scoped transforms refresh from a restated ticker's action date | Accepted; rules 1–3 and 5 superseded by 0068 | yes (#111) | `sigmarail-populate` refresh scope, transform `grain`, price floors in breadth or group transforms |
| [0068](0068-lineage-fingerprints.md) | The populate rebuilds a piece when its inputs' fingerprints change | Accepted | no (#407) | `sigmarail-populate` refresh scope and detection, `build_state`, `build_id`, view lineage keys (`lookback`, `reads`), crash and rerun behaviour, bootstrap |
| [0047](0047-pit-classification.md) | Classification fields are read as of the data date, and say when they can't be | Accepted | yes (#233) | `sector`, `industry`, `exchange`, `category`, `security_type` in the screener, `ticker_classification_daily` |
| [0051](0051-stored-screen-membership.md) | Screen membership is stored for every session, keyed by the query's mask hash | Accepted; partly deferred by 0064 | partly (#280, #341); rest deferred | screen or Universe membership history, saved screens, the mask hash, range lowering, `screen_membership` |
| [0052](0052-screen-metrics-rollup.md) | Each stored screen has a daily rollup of components, including an equal-weight return | Accepted | yes (#280) | screen metrics, sector mix over time, `screen_metrics_daily`, screen indexes and comparisons |
| [0070](0070-cap-weight-screen-return.md) | Each stored screen also has a cap-weight return, beside its equal-weight return | Proposed | no (#427) | `screen_metrics_daily`, `cw_return`, cap-weight screen indexes, `marketcap` weights |
| [0053](0053-bucket-aggregation.md) | Long ranges aggregate every session in a calendar bucket; no single day stands for a bucket | Accepted | yes (#280) | downsampling, chart resolution, Universe history endpoints, bucketed series |
| [0057](0057-stored-ema50d.md) | The 50-day EMA is a stored metric, `ema50d`, not a history node | Accepted (2026-12-04, #277), by the Lead (ADR 0048) | yes (#337; production fill pending) | `ema50d`, EMA transforms, an `ema` history node, 0039's node list |
| [0059](0059-technical-fact-tables.md) | Technical facts are recipes unless they need storage; stored facts go in `tech_*` tables by refresh class | Accepted (2026-12-04, #294); partly deferred by 0064 | rules 1–2 (no build needed: recipes add no tables); rest deferred | technical facts, `tech_*` tables, recipe vs stored column, `monthly_metrics`, transform orders 140–149 |
| [0060](0060-folds-and-confirmed-facts.md) | Stored technical folds share one seeding rule, and facts are dated when they are known | Accepted (2026-12-04, #294); partly deferred by 0064; refined by 0096 | partly (#336); rest deferred | folds, seeded EMA and Wilder ATR lengths, fold state columns, confirmation dates, completed periods |

### Application boundaries and MCP

| # | Decision | Status | Built | Read when changing |
|---|---|---|---|---|
| [0019](0019-retire-vera-mcp.md) | Retire the Vera MCP stack; SigmaRail MCP is the only MCP | Accepted | yes (#43) | MCP routing, gateway, Funnel, broker data, `vera` imports |
| [0029](0029-application-boundaries.md) | One application service, one MCP, one library per layer | Accepted | partly (#331) | where SigmaRail code goes, backend, MCP, UI, worker, anything under `studio/` |
| [0038](0038-v3-validate-in-mcp.md) | SigmaRail MCP validates a version 3 document without saving; the schema 2 tools are removed | Accepted | no (#123) | MCP validate or lint tools, schema 2 MCP tools, diagnostics outside Save |
| [0069](0069-stock-summary-reader.md) | One reader returns a stock's stored summary as of a date, for one ticker or a list | Proposed | — | `sigmarailStockSummaries`, stock summary or snapshot readers, Watchlists and the summary panel's data, stock-overview |
| [0074](0074-serve-v3-examples.md) | The Spec ships its version 3 examples; one GraphQL field and MCP tool serve them | Accepted (2026-12-08, #652) | — | `examples/v3` and its manifest, Spec package data, `sigmarailStrategyExamples`, `GetSigmaRailStrategyExamples`, starting a strategy from an example |
| [0104](0104-query-preview.md) | One GraphQL field and MCP tool preview a version 3 Universe query at one session | Accepted (2026-12-11, #990) | no (#985) | `sigmarailQueryPreview`, `PreviewSigmaRailQuery`, query rows, count and total at a session, `sigmarailScreenPreview`'s legacy spec form |
| [0083](0083-served-glossary.md) | The Spec ships a glossary of strategy concepts; one GraphQL field and MCP tool serve it | Accepted (2026-12-08, #676); amended (#715): optional `example` | — | `glossary.json`, `sigmarailGlossary`, `GetSigmaRailGlossary`, concept definitions, worked examples, hovers |
