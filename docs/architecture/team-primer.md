# SigmaRail team primer

- **Status:** Reference. Read it first, in any role. It points to the records and code that decide things; where it and they differ, they win.
- **Describes:** `main` at `1a3d3231`, 2026-12-09

## 1. What SigmaRail is for

SigmaRail is the owner's own trading platform, for the owner's returns and a few trusted people. It is not a product for sale ([product-spec.md](product-spec.md) §1–2).

- **The trading it serves:** daily growth-stock methods. Screens for leaders (trend template, relative strength, earnings), buys through a pivot or on a pullback, stops set before the entry, sizes from the risk to the stop, adds to winners, trims and exits by rule. Sources the owner follows: SEPA, CAN SLIM, TraderLion and SMB-style rules. The research desk checks that a recipe matches its source.
- **The loop:** idea → screen → five-slot strategy → backtest → evidence → paper → live ([product-spec.md](product-spec.md) §3). The first target is #33's M3: one all-slots strategy paper trading automatically, monitored in Studio (§7).
- **Studio must teach.** A person who walks through a strategy in Studio should learn, slot by slot, what each slot decides, what its rules can read, and what the runtime does by itself. Teaching is in the Learn sidecar, the intro and the tours, not in page headers (#810). This is the owner's dominant priority for the UI.
- **People and agents are equal authors.** Studio and the SigmaRail MCP edit the same document through the same GraphQL operations ([0026](../adr/0026-shared-strategy-editing.md), principle 8). A capability an agent can't reach through the MCP isn't done.

## 2. How a strategy works, end to end

**The document.** A version 3 strategy document ([0009](../adr/0009-strategy-document-v3.md)) holds a schedule, parameters (`param.*`), definitions (`def.*`), an optional market regime ([0033](../adr/0033-market-regime-and-drawdown-pause.md)) and the rules of five fixed slots. A rule is a condition plus actions; conditions are expressions from one Spec grammar ([0004](../adr/0004-one-expression-grammar.md)) with three-valued logic: a test reading an unknown value is neither true nor false ([0003](../adr/0003-three-valued-logic.md)). Saving accepts an incomplete document; running needs a valid one ([0027](../adr/0027-save-incomplete-run-valid.md)).

**The five slots,** run in order at each decision ([0006](../adr/0006-slot-no-match.md), [0081](../adr/0081-slot-fixed-behaviours.md), [0090](../adr/0090-slot-profile.md)):

| Slot | Decides | Reads | Hands on |
|---|---|---|---|
| Universe | which stocks to consider | a query over the screener; rules read `row` | members (`row.in_universe`) |
| Alpha | which members show the setup today | `row`, `pos` | an insight with a setup name and a life in sessions ([0040](../adr/0040-named-setups.md), [0075](../adr/0075-insight-age.md)) |
| Portfolio | how much to hold of each | `cand`, `pos`, `sym`, `acct`, `order`, `row`, `grp` | targets; allocation applies the limits ([0013](../adr/0013-portfolio-allocation.md), [0045](../adr/0045-group-limits.md); first target wins, [0094](../adr/0094-portfolio-first-target-wins.md); accepted, not built: [0095](../adr/0095-allocation-limits-read-market.md)) |
| Risk | what to cut or protect | `pos`, `sym`, `acct`, `order`, `row`, `grp` | `set_stop`, `exit_fraction`, `cooldown`, `pause_entries`; `set_mark` is accepted, not built ([0093](../adr/0093-position-mark.md)) |
| Execution | how each change reaches the market | `order`, `row`, `acct` | one order per change: type, session, prices, `attach_stop` ([0028](../adr/0028-resting-session-orders.md), [0050](../adr/0050-order-side.md), [0072](../adr/0072-execution-covers-every-side.md)) |

Every slot also reads `param`, `def`, `mkt` and `regime` (`rules/slots.py`). When no rule matches, Universe leaves the stock out, Alpha gives no insight, Portfolio and Risk change nothing, and Execution stops the run: every change needs an order rule. Strategies are long only.

**Facts, not defaults** ([principles.md](principles.md) 3–4). The platform supplies facts as fields; the author's rules choose behaviour; the runtime decides only what is physically forced. Example: a stock with no price on the data date is a fact (`0042`); the runtime refuses only the order it can't size, and whether to hold, exit or pause is a rule. When a fact can't be known, it reads unknown and the rule fails closed. Never fill a gap with a guess, a fallback value or the owner's favourite setting.

**The pipeline:**

1. **Author and save** in Studio or the MCP → GraphQL → `strategy_store` in the backend, which checks the document with the Spec and stores a revision ([system-architecture.md](system-architecture.md) §3).
2. **Check and compile.** The Spec validates the document and refuses what the runtime can't run ([0080](../adr/0080-validate-refuses-what-the-runtime-cannot-run.md)).
3. **Capture.** The backtest worker builds the run's inputs from ClickHouse (`sigmarail.v3_capture`) as one file per date ([0159](../adr/0159-a-backtest-reads-one-file-per-date.md)), and a hashed run package ([0014](../adr/0014-run-input-capture.md)) with explicit run settings and costs ([0007](../adr/0007-explicit-run-settings.md), [0046](../adr/0046-cost-expressions.md)).
4. **Run on LEAN.** The worker starts the LEAN container. Inside it, the Python v3 runtime (`src/sigmarail_lab/v3`: `lean_algorithm.py`, `runtime.py`, `state.py`) runs the five slots at each decision and places orders through LEAN; SigmaRail's own fill model fills them on daily bars.
5. **Run record.** The runtime writes one session record per run (`v3_sessions`, the file `sigmarail-v3-sessions.json`): per decision, slot and ticker, the rule trace, the state values read, allocation statuses, orders and fills. A backtest writes it as the run goes, in compressed parts that are read one session at a time ([0061](../adr/0061-run-facts-and-tab-readers.md), [0084](../adr/0084-orders-name-their-rules.md)). Total return, max drawdown and win rate are LEAN's statistics ([0089](../adr/0089-report-metrics.md)); assumed-fill counts and setup-trade win rates are SigmaRail's own.
6. **Readers.** The backend projects the record into run facts, and one GraphQL reader (`runFacts`) is meant to serve Studio and the MCP alike, so both show the same numbers (0061 rule 4). It is partly built: Studio's view doesn't use it yet (#330, #331).

**Timing: two modes** ([0015](../adr/0015-timing-price-basis-stops.md), [0096](../adr/0096-decide-and-trade-at-the-close.md)), set by `schedule.decide` in the document:

- **Trade at the open** (`before_open`): decide 30 minutes before session D's open, on data through D−1. Market orders fill at D's open; `day` orders rest through D and expire at its close.
- **Trade at the close** (`at_close`, built for backtests, #839): decide on D's close, so the data date is D. `market` at `close` fills at D's close; `day` orders rest through D+1. Stops are judged on D's bar before the decision. Paper and live runs at the close are decided in [0098](../adr/0098-live-decisions-at-the-close.md) but not built (#819), so they are refused until then. This is the owner's chosen focus; both modes stay.
- `schedule.decide` is the extension point for later intraday modes. Never treat it as two-valued.

**Fills from daily bars** (0028 rule 4, [0087](../adr/0087-limit-fills-capped-at-the-limit.md)). A backtest sees only open, high, low and close. A buy stop fills at max(open, stop); a limit fills at min(open, limit) for a buy; a gap through a stop fills at the open, worse than the stop. When one bar can't say which of two orders came first (a buy `stop` or `stop_limit` entry and its attached stop, or a sell stop and a sell limit), the runtime assumes the worse order and the trace flags it as assumed. A buy `limit` entry and its attached stop in one bar is a known fill, not assumed. Costs and slippage go on top; slippage never moves a limit fill past its limit.

**Prices.** Orders, stops, positions and account values use raw prices (as traded); indicators may use split-adjusted or total-return prices. Comparing bases is refused; `as_raw` converts ([0043](../adr/0043-as-raw-conversion.md)). Source data semantics: [data-sources.md](data-sources.md). A worked example of one stock through every slot: [reference/trend-template-breakout.md](reference/trend-template-breakout.md).

## 3. The map

**Records.** [`docs/adr/README.md`](../adr/README.md) is the index: each row says what to read it for. Open issues say what is not built yet. [contracts.md](contracts.md) lists each contract surface, its source of truth, its records and the known gaps. [principles.md](principles.md) is the owner's; only the owner changes it. Read only the records the index lists for your area. Accepted records bind; a build that conflicts with one stops and reports.

**Change rules** ([0066](../adr/0066-contract-changes-and-principles.md)): adding to a surface needs an accepted record with an M3-path Need; removing, renaming or redefining needs the owner's yes, quoted; a build never reopens an accepted record.

**Code areas** ([working-rules.md](working-rules.md), "Development cycle", [0085](../adr/0085-standing-team-and-live-review.md) rule 2, one developer each):

| Area | Paths | Owns |
|---|---|---|
| Spec and backend | `packages/sigmarail-spec/`, `packages/backend/apps/sigmarail_bridge/` | the contract: schemas, ASTs, Check, field and action text, glossary; strategy storage, run admission, GraphQL |
| MCP | `packages/mcp-server/` | Apollo MCP; each tool is one GraphQL operation |
| UI | `packages/webapp/src/sigmaRail/` | Studio, including Learn |
| Data | `src/sigmarail/` | ClickHouse schema, loads, transforms, populate, query and screen execution, run capture |
| Python runtime | `src/sigmarail_lab/`, `trading_lab/` (not its generated `sigmarail_spec/`) | the v3 algorithm passed into LEAN at each run: slots, state, orders, the fill model, the run record |
| LEAN fork and image | the `SigmaRail/Lean` repository | LEAN's C# and ClickHouse support, and the image `lean-clickhouse:<sha12>` this repository pins |

Paths in the Spec's `SOURCES` list stay with their area, but a change to one refreshes the Spec lock and generated documents in the same commit. `trading_lab/sigmarail_spec/` is generated; never edit it. `studio/` is being retired ([0029](../adr/0029-application-boundaries.md)); add nothing there.

## 4. How one change flows

1. **Owner direction** reaches the Lead (on an issue or in the Lead's session). The Lead routes it to the owning role within minutes.
2. **Queue.** The Lead puts each candidate through the scope-critic ([0063](../adr/0063-scope-gate.md)), the spec-checker when it touches a contract, and the product designer in spec mode when a person will see it ("Done when").
3. **Design,** if a contract changes or a choice is costly to reverse: the Architect writes the proposal on the issue, checked by one spec-checker and one scope-critic. The Lead agrees it (0065 rule 8) or sends it to the owner (0066). The record is written in the pull request that builds it, and accepted before the merge.
4. **Goal.** The Lead claims the goal's first issue (`scripts/agent-board.py claim`), keeps the work folder `~/FinanceProjects/sigmarail` on `staging`, and briefs each area developer on its part, in a secondary worktree on a branch cut from `staging`.
5. **Build.** Each developer works in its own area's files, runs focused tests only, and commits only its own paths. Never push, merge, stash or switch the folder's branch.
6. **Live review on 4300** (turnip:8445 on the tailnet): the work folder's Studio against the staging backend. The developer reports it to the Lead, which launches the product designer and, for Spec or teaching text, the Architect, and passes their findings back; the developer fixes on its branch. A change shows there once the Lead has merged it into `staging`.
7. **CI.** GitHub runs the full suite on the pull request that promotes `staging` to `main`. `ci-ok` must pass there; a failed run is fixed by a side track.
8. **Sign-off and merge.** The goal's checklist, on its issue: designer usable, Architect records and domain truth, a reviewer subagent. The Lead merges each finished branch into `staging` with a merge commit and deploys at once; `staging` is promoted to `main` with a merge commit, never a squash, once `ci-ok` is green ([ADR 0163](../adr/0163-staging-branch-two-stage.md)).
9. **Staging rebuild.** The Lead rebuilds the staging services the goal touched from the work folder (never the data updater, built only from `origin/main`).
10. **Verified.** A fresh verifier subagent and the designer's live check confirm the behaviour on the running stack. Done means verified live.

Every role runs as a background agent the Lead launches. Its final report is the four-line block from the `cycle` skill: ready for review, blocked or done; an agreement that changes the plan is recorded on the issue. Decisions go on the issue or pull request, never only in a message. Hard stop: 3 attempts on one failure or 2 hours.

## 5. The roles

**Lead.** Owns the one queue, the goal, `staging`, the work folder, the promotion pull request, merges, pushes and staging deploys; runs the `cycle` and `research-cycle` skills. Never builds or designs. Must understand: which area owns a path, which records an issue touches, and the Mac's load (about two builders at once).
- *Mistakes:* letting a role widen its own item instead of filing a new issue; merging before every sign-off is in.

**Spec and backend developer** ([quant-developer.md](../../.claude/agents/quant-developer.md)). Owns the contract and its served text. Must understand: text says what the runtime does (0082 rule 5), so read the runtime before writing a meaning; the build tools (`build.py --write-lock`, then `build.py`, then `sync_lean_vendor.py --write`).
- *Mistakes:* served text that names issue or record numbers; a `SOURCES` change without a lock refresh; describing behaviour the runtime doesn't have.

**Python runtime developer** (quant-developer playbook). Owns `src/sigmarail_lab/` and `trading_lab/`. Must understand: the slot order, the state book and reconciliation with the broker, the fill model, the run record, and that this code is passed into LEAN at each run, not baked into the image.
- *Mistakes:* treating a runtime change as a LEAN fork change (#816 needed no fork or image change); a fallback that filled an unknowable value instead of reading unknown (#801's review: a sale the fills can't explain makes the trade result unknown, and the loss streak after it reads unknown, rather than a substituted number); an exit and an attached stop both selling the same shares (#807, fixed by #824: together they never sell more than is held).

**LEAN fork and image developer.** Owns the `SigmaRail/Lean` fork (PRs to `SigmaRail/master`; upstream checks never run) and the published image. Must understand: merging publishes a new image, and this repository pins it. Strategy behaviour is not here.

**Data developer** ([data-engineer.md](../../.claude/agents/data-engineer.md)). Owns ClickHouse schema, transforms and the populate ([populate-lineage.md](populate-lineage.md)). Must understand: point-in-time reads (a fact is dated when it is known), source field names kept as Sharadar names ([0021](../adr/0021-source-field-names.md)), price bases. There is no production system yet; staging is the only one. Only the Lead writes to the database.
- *Mistakes:* coined field names instead of source names; a view that reads the future.

**MCP developer.** Owns `packages/mcp-server/operations/`. Each tool is one GraphQL operation on the backend; no logic in the MCP.

**UI developer.** Owns Studio and its Learn mode. Must understand: Studio shows the Spec's served facts and text; it never defines strategy behaviour or adds UI-only fields (principle 1). Port 4300 always runs the work folder.
- *Mistakes:* teaching text written in the UI instead of served from the Spec; header text the owner wants moved to the sidecar (#810).

**Product designer** ([product-designer.md](../../.claude/agents/product-designer.md)). Judges whether a person can use a screen or MCP flow: writes "Done when" in spec mode, clicks through on 4300 in check mode, three viewports. Never builds.

**Documentation writer** ([documentation-writer.md](../../.claude/agents/documentation-writer.md)). Writes the user guide and the teaching content (glossary, Learn, intro, tours) as part of each goal, and keeps both true. Never changes behaviour. Claims go to the Architect for runtime truth and to the slot's research reviewer for soundness.
- *Mistakes:* worked examples that imply a rule is profitable. A run shows each rule behaved as written; it does not show it works. Say so beside every example that cites a run. Citing a superseded run.

**Architect** ([architect.md](../../.claude/agents/architect.md)). One record at a time, process documents, and domain truth: teaching text says what the runtime really does. Owns `docs/adr/`, `docs/architecture/`, `AGENTS.md`, `.agents/skills/`, `.claude/agents/`.
- *Mistakes:* accepting a recipe's claim about runtime behaviour without reading the runtime. `set_stop` is not terminal: the last one set in a Risk pass wins (#802), so a trail must run before breakeven. Overselling stops: a stop without `attach_stop` is a note, not a broker order: nothing sells unless a Risk rule compares the close with it and exits, and that sale fills at the next open; and a gap fills below any stop; never write that a stop caps a loss.

**Research desk** (dormant until the Lead runs a research cycle or asks for a text review): researcher (turns a hypothesis into v3 strategies and backtests, through the MCP only), risk (limits and sign-off, [0036](../adr/0036-risk-sign-off.md)), execution-analyst (costs, slippage, liquidity), validator (tries to break a result, [0037](../adr/0037-validator-gate.md)). In text review mode they judge whether teaching text is sound for a trader.
- *Mistakes:* "this strategy works" from one backtest; a split mistaken for a lowered stop (a 1-for-7 split rescales the stop); a stock's entry-day stop-out attributed to the wrong ticker. Check every claim against the run record.

**Operator.** Production data jobs only, one holder at a time, each logged on #121. No agent runs deploys, schema changes or backfills on its own.

**Fresh subagents** do the independent checks: reviewer, spec-checker, scope-critic, verifier, ci-triage, focused-test, repo-search. Never check your own work in your own context.

## 6. Glossary

The served glossary is `packages/sigmarail-spec/glossary.json` ([0083](../adr/0083-served-glossary.md)); it wins for teaching text. Its decision-time entries still describe only trade at the open until #816 lands. Terms roles keep needing:

| Term | Meaning |
|---|---|
| Decision | One run of the five slots for one session. |
| Decision session (D) | The session a decision's orders are for. |
| Data date | The last completed session a decision reads. Trade at the open: D−1. Trade at the close: D. Every `row`, `mkt` and `regime` value is as of it. |
| Revision | One saved state of a document, named by its content hash; a run keeps its own copy. |
| Run package / capture | The hashed inputs of one run: document and settings in the package, captured rows in one file per date ([0014](../adr/0014-run-input-capture.md), [0159](../adr/0159-a-backtest-reads-one-file-per-date.md)). |
| Run record | The runtime's per-run session record (`v3_sessions`); the source for run facts and every reader. |
| Trace | Per decision, slot and ticker: which rules matched, `stopped_by`, `also_true`, unknown paths, values read, effects. |
| Insight | Alpha's note that a stock shows a named setup, with a life in sessions. |
| Candidate (`cand`) | A symbol with a live insight, as Portfolio sees it. |
| Target | What Portfolio wants held: a weight, a share count, or exit. |
| Allocation | The Portfolio step after its rules that applies `max_positions`, `max_weight`, `max_exposure`, group limits and the cash buffer. |
| Stop | A raw price on a position, set by Risk's `set_stop`. Without an attached stop it is only a note a rule compares with. |
| Attached stop | `attach_stop` on an entry order: a sell stop that rests at the broker from the fill, moved by later `set_stop`s from the next session. |
| Entry stop | A buy stop at an authored price, such as a pivot; rests one session ([0078](../adr/0078-entry-stop-lifetime-and-price.md)). |
| Assumed fill | A fill whose order within one daily bar can't be known; the worse order is assumed and the trace flags it. |
| R (`pos.r`) | Gain at the last close in units of first risk: (close − average entry) ÷ (average entry − first stop). Unknown without a first stop below entry. |
| Pilot | A recipe term, not a field: a first entry smaller than the full planned size, with adds later if the stock works (#773). |
| Unknown | A value that can't be known. A test reading it is neither true nor false; facts fail closed. |
| Setup trade | From first buy to flat, at average cost; what by-setup win rates count. LEAN's closed trades count each partial sale. |
| Evidence | A run counts as evidence only with a Risk sign-off made before it ([0036](../adr/0036-risk-sign-off.md)); otherwise it is exploratory. Paper doesn't need evidence: it needs a finished run of that exact version with its costs stated, and the Validator's `accept` or the owner's override of a rejection ([0149](../adr/0149-paper-without-sign-off.md)). |
| Goal | One issue or group of issues the team builds together and the Lead merges into `staging`. |
| 4300 | The primary Studio build: the work folder on `staging`, against staging, at turnip:8445. |
