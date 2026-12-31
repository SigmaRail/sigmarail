# Slot authoring: technical design

**Status:** Accepted (2026-12-02, #261); partly deferred by [ADR 0064](../adr/0064-defer-unneeded-scope.md): only 0054 rule 5 (the method catalog), rule 3's live scan and rule 4's `run` kind are kept, and the rest is not built until #33 M3. Rules 1–2 (slot questions, condition trees, `FieldSpec.group`) were resumed on 2026-12-08 for the owner's teaching priority (#673, #664), which 0064 rule 1 allows without a new record. Implements [ADR 0054](../adr/0054-slot-authoring-facts.md). Builds on [strategy-editing.md](strategy-editing.md) (saving, operations, merge) and ADRs 0006, 0026, 0027, 0038 and 0040, and on proposed ADR 0051 (stored screen membership, PR #258). Describes `main` at `94f7a54`.

Studio should explain what each of the five slots is for and show each rule's conditions one per line. On a chosen date it shows which condition binds, checks one ticker against every condition, shows what the strategy contains and what it lacks, and offers well-known methods as ordinary rules. Nothing here changes the strategy document format.

## 1. Today

| Area | Today | Code |
|---|---|---|
| Rule display | Each expression collapses to one `describe()` line; a Universe `where` reads as one run-on sentence | `V3ExprView.tsx`, `edits.describe_expressions` |
| Rule editing | A form per expression node | `V3ExprEditor.tsx`, `V3RuleListEditor.tsx` |
| Slot purpose | Not shown | `V3StrategyEditor.tsx` |
| Universe results | Members on one date and a sampled history | `V3UniverseResults.tsx`, `universe_v3_results.py` |
| Diagnostics | One list, attached to rules by `rule_id`; any diagnostic blocks a run | `V3DiagnosticList.tsx`, ADR 0027/0038 |
| Recipes | Schema 2 `setup_recipes` compose a `PipelineDocument`; due for removal (0038 rule 4) | `sigmarail_spec/strategy/setup_recipes.py` |
| Field help | Catalog descriptions exist (`fields.json`, `FieldSpec.description`), with no grouping | `lang/schema.py` |
| Run trace | Per decision, slot and symbol: each rule's status, unknown paths and effects; no condition values | `sigmarail_lab/v3/runtime.py` `_trace_json` |

## 2. Screen layout

Each slot panel has the same parts, top to bottom:

1. **Header** (ADR 0054 rule 1, ADR 0090). The slot's question is its heading. `GetSigmaRailStrategyAuthoring.slots` serves, per slot, the question, the namespaces its rules read, its actions, what happens when no rule matches, and its profile: Does, Inputs, Capabilities and Outputs, with a "How rules run" line, each capability and output naming its records (`sigmarail_spec/rules/slot_profiles.py`). The profile replaces the served `fixed` list and Studio's "What SigmaRail does on its own" block, both removed (0090 rule 2); 0081 rule 2 stays the record for those behaviours. The teaching text goes in the Learn sidecar's `slot:` topics rather than on the page, which keeps the rules editor and the slot's results (#810).
2. **Requirements** (rule 4). One line per requirement, either met or missing:
   - A missing `run` requirement is red, says "blocks runs", and links to its diagnostic.
   - A missing `coverage` requirement is grey and states only what is absent, for example "No price floor on `closeunadj` (ADR 0020)". It never suggests a method.
3. **Conditions** (rule 2). Each rule's `when`, and the Universe `where`, is drawn from `conditions(expr)`:
   - one leaf per line, under its group heading;
   - an `any` as an indented "one of" block.

   Each leaf line shows:
   - its description, with param refs as editable chips (editing a chip is a `set params.<name>` operation);
   - field names, with the catalog description on hover;
   - a funnel cell (§3);
   - in ticker mode, ✓, ✗ or ? and the operand values.

   "Promote to param" turns a number literal into a param with two operations: add the param, then set the expression. The structured form remains the editor (`V3ExprEditor`). This view replaces only the collapsed line.
4. **Rules list.** It works as it does today: id, priority and actions, with the setup name on Alpha insights (0040).

Above the slots there are two controls:

- **Pipeline line.** It reads, for example, "Universe 214 → Alpha 9 → Portfolio 4 → Risk 6 open → Execution 4 orders" for the chosen date. Universe and Alpha counts are computed live (§3). If any Alpha rule reads `pos` or `cand`, the live Alpha count covers only the market-only rules. It is then labelled "partial", and the run trace gives the full count. Portfolio, Risk and Execution counts come from a selected run's trace on that decision date, labelled with the run. With no run, they show "needs a run".
- **Date and ticker pickers.** The date is the screen date, a screener session. Choosing a ticker switches every condition to ticker mode, slot by slot. This is the live form of [reference/trend-template-breakout.md](reference/trend-template-breakout.md).

Side drawers hold the method library (§5) and the field picker (§6).

## 3. Condition evaluation (ADR 0054 rule 3)

A request names a document, a date, and optionally a ticker and a run. The response has, per leaf path:
- `after`: the rows that pass every leaf up to and including this one, in document order;
- `alone_removes`: the rows that pass every other leaf but fail this one;
- `unknown`: the rows where the leaf is unknown;
- in ticker mode, the leaf's value and operands.

A leaf with `alone_removes = 0` is redundant on that date.

Every leaf is evaluated, including those after a false one. The SQL scan does this anyway. The runtime evaluator stops short-circuiting when it traces conditions. `after` and `alone_removes` are defined for the lines of the top-level `all`. A leaf inside an `any` or a negated group reports only its own true, false and unknown counts, and the group as a whole is the line.

- **Universe.** One `SELECT` over the screener for the date. The query has one column per leaf, from the leaf's SQL lowering. Its `countIf` aggregates give the counts above.
  - A `where` keeps only true rows (0003), so an unknown leaf removes its row and is also counted in `unknown`.
  - History nodes use the per-date warm-up (0039).
  - The leaves come from the normalised mask of ADR 0051, so this funnel and stored membership agree on members by construction. A funnel over a range of dates reads 0051's range lowering. That comes after stage 5.
- **Alpha, market-only rules.** The same scan, restricted to the Universe's members, for rules whose leaves read only `row`, `param`, `def`, `mkt` and `regime`.
- **State-reading rules** (`pos`, `acct`, `order`, `cand`, and every Portfolio, Risk and Execution rule that reads them). A run supplies the values: `_trace_json` gains `conditions: [{path, value, operands}]` for each evaluated rule. Studio reads the trace for the selected run and date. The run capture is unchanged (0014).

The evaluation is read-only and lives in SigmaRail core next to `universe_v3_results.py`. The backend exposes it as one GraphQL query, which is also an MCP tool, so agents see the same funnel.

## 4. Requirements (ADR 0054 rule 4)

Initial list. `run` requirements are the diagnostics `edits.diagnose` already emits. This list adds none; [ADR 0072](../adr/0072-execution-covers-every-side.md) added Execution's `uncovered_side` and `multiple_orders`. A coverage item names the record where its feature is defined. That record does not require the feature.

The coverage items built so far are the table in [ADR 0086](../adr/0086-coverage-requirements-served.md) rule 4, with the two that [ADR 0137](../adr/0137-two-more-coverage-items.md) adds; they ship in `sigmarail_spec.requirements`. The coverage column and the machine checks below are not built, except the order-side check. "Exit for a setup" asks a different question from `exit_exists`: whether each setup has an exit, not whether the strategy has one.

| Slot | `run` (blocks; existing diagnostic) | `coverage` (fact only; feature defined in) |
|---|---|---|
| Universe | `missing_query`, `missing_ticker`, `empty_slot` | a `security_type` filter (0016); a `closeunadj` floor (0020); a liquidity floor on `adv20_dollar` (0020); an explicit `order_by` and a `limit` ([strategy-expression-architecture.md §4.4](strategy-expression-architecture.md#44-queries)) |
| Alpha | `empty_slot`; setup names that no insight produces (0040 rule 5) | at least one rule with an `insight` (0005); each insight names its setup (0040) |
| Portfolio | `empty_slot`; `missing_value` for each allocation field: `order_by`, `max_positions`, `max_weight`, `max_exposure`, `cash_buffer`, `overflow` (0013) | a sizing rule, `target_weight` or `target_quantity` (0034) |
| Risk | none (`risk.mode: none` is valid) | for each setup, an initial stop and at least one other exit (0012, 0044, 0033) |
| Execution | `empty_slot`; `uncovered_side` for each order side the other slots can produce that no rule is sure to match; `multiple_orders` for a rule with more than one order (0072) | none |

Machine checks:
- **Exit for a setup:** a Risk or Portfolio rule with an exit effect (`exit`, `exit_fraction`, or `target_weight` 0) whose `when` either doesn't read `pos.entry_setup` or compares it with that setup.
- **Initial stop:** a rule of that kind with a `set_stop` action.
- **Order side:** built as `uncovered_side`, by [ADR 0072](../adr/0072-execution-covers-every-side.md) rules 1–3 (`rules/order_sides.py`). A side is covered only by a rule without `once` whose `when` is true for that side whatever else it reads.

The runtime still fails a target that no Execution rule matches (`NotRunnable`, 0006), as an invariant check: `uncovered_side` refuses such a document before the run (0072 rule 5).

Candidate coverage items that need a machine definition first are left out for now. One example is "a buy stop for a pivot setup", which needs the pivot as a declared fact.

## 5. Method library (ADR 0054 rule 5)

File: `packages/sigmarail-spec/methods/<id>.json`, validated by a Spec schema.

| Key | Content |
|---|---|
| `id`, `title`, `summary` | the method's name and one paragraph |
| `sources`, `unverified` | `[{author, title, year, url?, note}]`: the verified book or paper the rules follow; `unverified` is true when the list is empty |
| `slots` | the slots it adds rules to |
| `params`, `requires` | the params it declares, prefixed by `id`; the catalog fields it reads |
| `deviations` | where the rules differ from the source, for example a proxy for a field we don't have |
| `operations` | 0026 edit operations; rule ids `<id>__<name>` |

The file writes ids and param names with the method prefix already applied, and its expressions refer to params by those names, so nothing is rewritten on insert. Insertion is the edit operation `insert_method` (`{op: "insert_method", method: "<id>"}`), sent to the edit endpoint with the base hash; the MCP tool is `EditSigmaRailStrategy`, and `GetSigmaRailStrategyMethods` lists the catalog. Studio first shows the diff, and the person accepts it or not. It is refused when a rule, param or def it writes already exists, which includes inserting the same method twice; when the document already has a query, a regime or an allocation field it sets; and when a method it requires is not inserted. A method that adds Risk rules sets `risk.mode` to `rules`. New rules go first in their slot.

`tools/build.py` copies the files into the package data, and every consumer reads the catalog from the installed package (`sigmarail_spec.methods`).

Initial methods and the sources to verify while writing them. The builder checks each citation against the source before the method enters the catalog. A method with no verified source ships with an empty `sources` list and `"unverified": true`, and Studio shows it as unverified.

| Method | Slots | Starts from (`packages/sigmarail-spec/`) | Source to cite |
|---|---|---|---|
| Trend template and pivot breakout | Universe, Alpha, Execution, Risk | `examples/v3/trend-template-breakout.json` | Minervini, *Trade Like a Stock Market Wizard* (2013) |
| CAN SLIM screen | Universe, Alpha | new | O'Neil, *How to Make Money in Stocks* |
| 12-1 month cross-sectional momentum, hold buffer | Universe, Alpha, Portfolio | `examples/v3/liquid-rs-leaders.json`, 0041 recipe | Jegadeesh and Titman (1993), *Journal of Finance* |
| Dual momentum / ETF rotation | Universe, Alpha, Portfolio | `examples/v3/etf-momentum-rotation.json` | Antonacci, *Dual Momentum Investing* (2014) |
| Pullback in an uptrend | Universe, Alpha, Risk | `examples/v3/pullback-in-uptrend.json` | chosen when written |
| Risk overlays: sector cap, drawdown pause, regime exit, R-multiple partial sells | Portfolio, Risk | ADRs 0045, 0033, 0044 | the records themselves |

A Spec test applies every method to each v3 example and to a minimal runnable fixture: a valid query, a full allocation and one rule per required slot. It then checks:
- that the outline passes;
- that the method's own rules have no diagnostics;
- that a method that fills all five slots, applied to a blank document plus the fixture's query and allocation, reaches zero diagnostics.

`GetSigmaRailStrategyAuthoring` lists the catalog, and the MCP adds `GetSigmaRailMethods`.

## 6. Authoring help

- **Field picker.** Fields grouped by `FieldSpec.group`, each with its description, type and basis (0015). Choosing one inserts a `ref`.
- **Plain-language requests** (ADR 0054 rule 6). The person asks their own Claude, which edits through SigmaRail MCP and returns 0026 operations against the current hash. Studio adds no agent runtime. Studio shows the diff and the diagnostics the result would have, and applies the operations only on accept. A stale hash is merged as in strategy-editing.md §6.4.
- **Coverage requirements** stand in for cross-slot lint (§4).

## 7. Delivery

| Stage | Contents | Depends on |
|---|---|---|
| 1 | Spec: slot jobs in authoring, `conditions()`, `FieldSpec.group` with groups for every catalog field. Studio: headers and the structured condition view with chips and hover. | — |
| 2 | Core and backend (needs ADR 0051 accepted, PR #258): condition evaluation for Universe and market-only Alpha rules; GraphQL and MCP query. Studio: funnel cells, ticker mode, live Universe and Alpha counts. | 1; shares 0051's normalised mask (#257) |
| 3 | Spec: requirements list and checks; Validate returns `requirements`. Studio: requirements block. | 1 |
| 4 | Spec: method schema, the six methods, tests; MCP methods query; the schema 2 recipes removed, if 0038 rule 4 hasn't already. Studio: method drawer with diff and insert. | 1 |
| 5 | Runtime: condition values in the trace. Studio: Portfolio, Risk and Execution counts and funnels from a selected run. | 2 |
| 6 | Studio: field picker; agent proposals as diffs. | 1, 4 |

Stages 2, 3 and 4 can be built in parallel after stage 1. Each stage regenerates Spec artifacts (`tools/build.py`) and refreshes the lock when it touches a `SOURCES` path. It also checks whether the LEAN vendor subset changes.

## 8. Tests

- **Spec:**
  - `conditions()` round-trips: the leaf paths address the original AST, and leaf groups match the catalog.
  - Every requirement is checked against fixtures that pass and fail.
  - Every method is applied as described in §5.
- **Core:** on a synthetic screener, the funnel's `after` on the last leaf equals `execute_universe_query`'s members for that date. `alone_removes` and `unknown` are checked against hand counts. Ticker-mode operands equal the screener row.
- **Runtime:** the trace's condition values match `evaluate()` for the same inputs, including leaves after a false one.
- **Studio:** jest tests for the condition view, chips (they emit `set params`) and the method diff. An e2e scenario inserts a method, checks the funnel on a fixed date, and runs a ticker check.

## 9. Not in scope

Changing the strategy document format; conditions stored as their own objects; making any coverage requirement block runs; funnels over date ranges (after 0051 lands); an in-app chat panel (it needs its own record).
