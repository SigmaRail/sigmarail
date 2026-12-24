# Strategy expression, metric and rule architecture

**Status:** Historical analysis (ADR 0066). Its principles are now [principles.md](principles.md), and the current contract is [contracts.md](contracts.md) with the records it cites. Where this document and a record differ, the record wins. Originally accepted 2026-11-28 as the design tracked in #33.
**Analyzed revision:** `7229471` (2026-11-28), preserved on branch `archive/codex-five-slot-2026-11`, read-only. Paths in this document refer to that branch; the five-slot catalog, readiness and canonical editor files exist only there, while the legacy runtime also exists on `main`. Evidence comes from source reading and in-memory probes; nothing was run in LEAN.
**Companion:** [SPY buy-and-hold trace](spy-buy-and-hold-trace.md), a slot-by-slot walk through the current code.

---

## 1. Summary

**What exists.** The codebase already has useful pieces: Pydantic node classes with `evaluate()`, an immutable host-approved implementation catalog, typed actions with `apply()`, a five-slot document format, fail-closed run admission and generated capability metadata. They point in the right direction.

**What is wrong.** Those pieces were layered on top of the older system and never joined into one engine:

- **At least eight expression or query grammars** describe the same ideas with different node names, literal rules and operators.
- **Python and SQL disagree.** The SQL compiler lowers 3 of the 10 operand types and not `neq`. The Python evaluator rejects the prior-bar offsets SQL supports.
- **Missing data can make a negated condition true.** `not (close > sma50)` is true when `sma50` is missing.
- **Two rule models and two rule executors** do the same job.
- **The new five-slot format has no runtime.** The old runtime still decides most behavior in Python classes with constructor defaults.
- **Optimization bypasses the strategy document** through LEAN `GetParameter` values.

**Central idea.** Strategy logic splits cleanly into two kinds, which need different machinery:

| Kind | Depends on | Examples | Computed by |
|---|---|---|---|
| **Metrics** | market data for a symbol and date | indicators, prior-bar values, rolling windows, cross-sectional rank, screener filters, most signals | **SQL** (stored or generated), Python only when SQL is not feasible |
| **Decisions** | the strategy's own past actions | position entry, stops, days held, R multiple, pending orders, cash, free slots | **Python rules** evaluated day by day inside the run |

A metric gives the same answer for a date no matter what the strategy did, so the warehouse can compute it for every date at once. A decision depends on yesterday's decision, so only a day-by-day engine (LEAN) can make it.

**Recommendation.** Build five layers that can each run and be tested on their own:

1. **Expressions:** one grammar for metrics and rule logic. Each node declares where it can run.
2. **Metrics:** a registry of named metrics. Each is defined once and computed by the best available backend, SQL first.
3. **Rules:** a condition plus actions that return *effects* rather than changing state.
4. **Slots:** five thin, fixed SigmaRail framework classes that build a context, run rules, combine effects and create LEAN objects.
5. **Runs:** backtest, optimization, paper and live all execute the same document through the same engine.

Prove it with three reference strategies before rewriting anything else: [SPY buy-and-hold](reference/spy-buy-and-hold.md), [liquid universe](reference/liquid-universe.md) and [daily momentum](reference/daily-momentum.md).

---

## 2. Requirements, as acceptance criteria

1. **Nothing strategy-specific is hardcoded** in Python or the UI. Behavior comes only from the document.
2. **Rules are composed from expression units.** A new rule never needs a new UI widget or Python branch.
3. **One expression language** for screener filters, computed fields, sorting, row limits, rule conditions and action values.
4. **Expressions, metrics and rules run and are tested on their own**, outside any slot or LEAN.
5. **Slots are a framework** that hosts rules. Each uses one fixed SigmaRail implementation; documents never choose a LEAN class.
6. **Object-oriented and pluggable.** Each node, metric implementation or action is a class that defines its schema, validation and execution. Only host-approved classes can run.
7. **Close to LEAN.** Slot adapters create and consume LEAN types: insights, targets and orders.
8. **Empty slots block runs.** Defaults exist only when written in the document and visible.
9. **SQL first.** Calculations run in ClickHouse unless that is not feasible. Formulas stay transparent in SQL views.
10. **Agent-first.** An agent builds, tests, optimizes and deploys through MCP. The UI is for review and understanding.
11. **Backtest, optimization and live use one definition.**

---

## 3. Current state

### 3.1 Expression and query grammars

| Grammar | Where | Used for | Node style |
|---|---|---|---|
| Expression dialect v3 | `sigmarail_spec/expr.py` | rules, gates, sizing, Python evaluation | `col`, `pos`, `ref`, `lit`, `formula`, `min`/`max`/`clamp`/`abs`/`cond`, `gt`…`neq`, `col_gte`, `between`, `in_tickers`, `signal`, `regime`… |
| Universe query (Spec) | `sigmarail_spec/universe_query.py` | screener and universe | its own `ColRef`, `LitVal`, `FormulaExpr`, `gt`…`eq` (no `neq`), plus `computed`, `order_by`, `post_where`, `where_sql` |
| Universe query (core copy) | `src/sigmarail/features/ir/universe_query_v1.py` | query service | near-copy of the Spec model, about 23 differing lines |
| Data query | `sigmarail_spec/data_query.py` | MCP dataset queries | different names: `field`, `literal`, `alias`, `arithmetic`, op-keyed predicates |
| Table query | `src/sigmarail/features/table_query_v1.py` | `query_table_v1` | its own classes, adds `in`, `between` |
| Legacy filters | `strategy/pipeline.py` `FilterCondition`/`FilterGroup` | old strategy stages | `op` + `left` string + `right_kind` |
| Entry triggers | `entry_trigger_ast.py` | named setups | named macros expanded into expressions |
| Graph policy | `signal`, `regime` nodes | sector and ETF strategies | needs a special runtime context |
| Frontend copies | `webapp/src/sigmaRail/lib/` (`rulesAst`, `filterTreeChips`, `screenAst`, `irFilters`, `astRows`) | display and editing | hand-written TypeScript readers and renderers |

### 3.2 Inconsistencies that break "one language"

- **Literals.** Rule `lit` accepts numbers only; query `lit` accepts strings and booleans. `ticker == "SPY"` is valid in a query and invalid in a rule, which needs `in_tickers` instead.
- **Operators.** Rules have `neq`; the Spec query grammar does not, and the SQL compiler does not lower it.
- **Operand coverage.** SQL lowers `col`, `lit` and `formula` only. `min`, `max`, `clamp`, `abs`, `cond` and `ref` work only in Python.
- **History.** SQL supports `col.offset`; the Python evaluator rejects any non-zero offset.
- **References.** `col`, `pos` (deprecated), `ref`, the old `__position.` prefix, query aliases and `computed` aliases all name values differently.
- **Shortcuts.** `col_gte`, `col_lte`, `col_eq` and `between` duplicate the general comparisons.
- **Two copies of the universe query model** have already drifted.

### 3.3 Missing-data behavior is unsafe

A comparison with a missing value returns **false**, and `all`/`any`/`not` then combine three values. So `close > sma50` with `sma50` missing is false, and `not (close > sma50)` is **true**: a "not above the 50-day" exit fires on missing data. `cond` also falls back to `otherwise` on missing data, silently.

### 3.4 Rules and actions

- **Two models:** legacy `Rule` (`name`, `enabled`, typed actions) and new `SlotRule` (`id`, `label`, `once_scope`, untyped `when`/`then` dicts).
- **Two executors:** `Rule.execute` and `ExecutableSlotRule.execute` repeat the same loop.
- **Actions mutate.** `apply(context)` calls methods such as `context.exit()`. Testing a rule needs a fake context that records calls.
- **Old and new actions share one registry.** `enter`, `add`, `displace` and `cap_weight` carry swing-trading runtime assumptions.

### 3.5 Slots and runtime

- **New format:** documents bind against the catalog, but `compile_pipeline` and run admission reject them. No slot adapter runs a bound rule.
- **Old format:** behavior lives in large Python classes with many constructor defaults:
  - Alpha: an 8% stop and 10-day cooldown, a hardcoded SPY 200-day bull gate, `regime-source` and `exit-mode` read from LEAN parameters.
  - Portfolio: ATR sizing, and holdings retained by code rather than by a rule.
  - Risk: a full stop, trim and trail ladder generated when `rules` is absent, with 20+ numeric defaults.
  - Execution: a buy-stop at 97% for a special `tranche1_add` order tag.
- **Daily loop** (`store_backed_loop.py`) is custom code that also filters insights.

### 3.6 Generated rules

`risk_ladder.py` and `pcm_ladder.py` build rule lists from settings such as `trailing_stop_pct`. That is useful when the result is written into the document, and hidden behavior when the runtime generates rules because `rules` is missing.

### 3.7 Backtest, optimization and live

- **Optimization** passes named numeric values through LEAN `GetParameter`, which overrides settings outside the document. A run cannot be reproduced from the document alone.
- **Run settings** silently fall back to 2022-01-01 → 2022-12-31, $100,000 and SPY.
- **Live** runs the same LEAN algorithm and requires a qualifying backtest, which is the right shape.

### 3.8 Studio

The UI reads generated capability metadata at build time. Its editors and readable text are hand-written per node, so a new node needs matching TypeScript and the UI can lag the Spec.

### 3.9 Keep these

- Pydantic classes that validate **and** execute.
- The immutable, host-approved catalog. Documents select IDs, never code.
- Capability metadata generated from the Spec.
- Typed actions with expression parameters.
- Fixed slots, empty-slot warnings and fail-closed run admission.
- Per-stage decision-evidence records.

---

## 4. Design

### 4.1 Layers

```
 Runs         backtest | optimization | paper | live     (one engine; data, clock and broker differ)
   │  run package = strategy + parameters + run spec + catalog and metric digests
 Slots        Universe → Alpha → Portfolio → Risk → Execution
   │  each: build context → RuleSet.evaluate → reduce effects → LEAN objects
 Rules        Rule(when, then) → [Effect]          pure, slot-agnostic, Python
   │  read metric values + position, order and account state
 Metrics      named, versioned definitions → stored column | generated SQL | ClickHouse extension | Python
 Expressions  one typed grammar; each node declares its backends
 Data         ClickHouse warehouse and query service · position, order and account state services
```

Each layer depends only on the layers below it and can be tested without the layers above.

### 4.2 Expression language

**One grammar.** Replace the eight grammars with one set of node classes in `sigmarail_spec.expr`. Metrics, queries, rule conditions and action values all use it. The old grammars are removed. Screens and strategies that are still needed are rewritten in the new grammar; no converters are built.

**Typed results.** Every node declares a result type, checked at bind time:

| Type | Examples |
|---|---|
| `bool` | comparisons, `all`, `any`, `not`, `is_known` |
| `number` | `lit`, `ref`, arithmetic, `min`, `max`, `clamp`, `abs`, `if` |
| `string` | `lit "SPY"`, `ref row.sector` |
| `set` | the list argument of `in(ref row.ticker, ["SPY","QQQ"])` |

Comparisons are typed: `eq`, `neq` and `in` work on strings; ordering works on numbers. No coercion between types.

**One reference node.** `{"type":"ref","ns":"row","field":"close"}` replaces `col`, `pos` and alias references. Each slot declares the namespaces it provides (4.6):

| Namespace | Meaning |
|---|---|
| `row` | the current dataset row, including metric values |
| `metric` | a registered metric by ID (4.3) |
| `def` | an expression defined inside the document |
| `param` | a declared strategy parameter (4.10) |
| `cand` | the candidate's insight, in Portfolio |
| `pos` | open position state |
| `acct` | account and portfolio totals |
| `order` | pending order state |
| `grp` | holdings and their weight in the symbol's group, one pair per allocation group limit ([0045](../adr/0045-group-limits.md)), in Portfolio and Risk |

**Named definitions.** A document can name expressions once and reuse them:

```json
"defs": {
  "trend_ok": {"type":"all","items":[
    {"type":"gt","left":{"type":"ref","ns":"row","field":"close"},"right":{"type":"ref","ns":"row","field":"sma50d"}},
    {"type":"gt","left":{"type":"ref","ns":"row","field":"sma50d"},"right":{"type":"ref","ns":"row","field":"sma200d"}}]}
}
```

This replaces query `computed` aliases, policy-rule roles and `SlotExpr` with one mechanism. Cycles are rejected at bind time. A definition that proves useful across strategies is promoted to a registered metric (4.3).

**Unknown fields, short histories and missing data are different** ([ADR 0003](../adr/0003-three-valued-logic.md)). A field that does not exist is a validation error. Expected data that is missing is a data-quality error found by a coverage check. A value that cannot be computed yet, such as a 200-day average with 100 days of history, is `unknown`:

- A comparison with an unknown operand is `unknown`.
- `all`, `any` and `not` use standard three-valued logic; `not unknown` is `unknown`.
- A rule fires, and a query keeps a row, only when the condition is exactly `true`.
- Authors decide what missing means with `is_known(x)` and `coalesce(x, fallback)`.
- Arithmetic with unknown, including division by zero, is unknown.
- Unknowns are counted by field in run diagnostics and traces.

This matches SQL `NULL` semantics, so SQL and Python agree naturally.

**Market-data functions are SQL-side nodes.** `lag(x, n)`, `window(fn, x, n)` (rolling mean, max, min, sum, std) and `cs(fn, x)` (cross-sectional rank, percentile, z-score) declare their warm-up and lower to ClickHouse window functions. They do not need a Python implementation, because rules read their results as metric values. They are introduced only when needed by a reference strategy.

**Every node is a class with one contract.**

```python
class Node(BaseModel):                              # Pydantic: schema and validation
    type: ClassVar[str]
    result: ClassVar[ResultType]
    backends: ClassVar[frozenset[Backend]]          # {"sql"}, {"python"} or both

    def evaluate(self, ctx: EvalContext) -> Value | Unknown: ... # when "python" in backends
    def requirements(self) -> Requirements: ...    # fields, namespaces, warm-up, scopes
    def describe(self, ctx: DescribeContext) -> str: ...         # plain English
    def children(self) -> Iterable["Node"]: ...                  # generic tree walking
```

- **SQL lowering is registered in SigmaRail core by node type** ([ADR 0018](../adr/0018-sql-lowering-location.md)), so the Spec package stays free of sqlglot.
- **Backends are declared, not assumed.** Market-data nodes are SQL. State namespaces (`pos`, `order`, `acct`, `cand`) are Python only and are rejected in queries at bind time. Comparisons, arithmetic and boolean logic support both.
- **Parity tests cover only nodes that claim both backends.** One shared harness generates rows, including missing values, and checks that the SQL and Python results agree. This set is small: comparisons, arithmetic and boolean logic.
- `describe()` produces readable text, such as "close is above the 50-day average", instead of free-text descriptions.
- `requirements()` tells the engine which fields and how much history to load, replacing hand-maintained column lists.
- `children()` lets one generic binder, linter and UI renderer walk any tree, including host extensions at any depth.

### 4.3 Metrics

A **metric** is a named, versioned market-data calculation, such as `rs_rating`, `sma50d`, `ret_12m_ex_1m` or `vcp_pivot`. Its meaning is defined once. Where it is computed is chosen at run time.

**Registry entry:**

| Field | Example |
|---|---|
| `id`, `version` | `dist_52w_high_atr`, `2` |
| `definition` | an expression, or the ID of a registered implementation |
| `result`, `grain` | `number`, `ticker × trading day` |
| `inputs`, `warmup` | `close`, `high_52w`, `atr_14`; 252 sessions |
| `as_of` | value uses data through the prior session close |
| `backends` | which of the four below are available |
| `owner`, `docs` | module, description, formula |

**Backend preference, in order:**

1. **Stored column:** computed by a warehouse transform into a table or view. Fastest, screenable across the whole market, and visible to researchers.
2. **Generated SQL:** standard ClickHouse SQL from the definition, including window and array functions and joins. Screenable, slower per query.
3. **ClickHouse extensions:** user-defined SQL functions, array and lambda functions such as `arrayFold` for sequential logic, and executable UDFs where justified. Computation stays inside ClickHouse, so the metric stays screenable.
4. **Python outside ClickHouse:** a last resort, only with a recorded reason the first three are not feasible, such as external data or a calculation ClickHouse cannot express.

The resolver picks the highest-ranked backend available for the metric's exact version. Strategies name the metric, never the backend.

**Two use cases, one definition:**

- **Screening.** The metric must be a stored column, generated SQL or a ClickHouse extension, because it is filtered and sorted across the whole market.
- **Not-yet-stored metrics.** An agent can define a new metric and use it right away through generated SQL. A Python-only metric can be used only after SQL has narrowed the candidates, for example "top 200 by liquidity, then compute VCP pivots".

**Promotion.** A metric that proves useful is promoted: a transform writes it to the warehouse, and every strategy that names it gets the stored version with no document change. Before the stored version is used, a test compares it with the on-the-fly version over history. A stored column is used only when its version matches the definition.

**Rules for every backend:**

- **Point-in-time:** a value for date D uses only data available at the decision time for D. Python implementations are the most likely place for lookahead, so they carry a dedicated test.
- **Backtest caching:** non-stored metrics are computed once for the run's date range and cached as a temporary table, not recomputed per day.
- **Live:** the same resolver applies. A stored metric requires that session's data to be loaded, or the run falls back to the next backend or fails with a clear error. It never uses stale values silently.

### 4.4 Queries

A screener query, a data query and the Universe slot's query are one object:

```json
{
  "type": "query", "version": 3,
  "from": "screener",
  "fields": {"ticker": {"type":"ref","ns":"row","field":"ticker"},
             "rs":     {"type":"ref","ns":"metric","field":"rs_rating"}},
  "where":  {"type":"ref","ns":"def","field":"trend_ok"},
  "order_by": [{"expr":{"type":"ref","ns":"metric","field":"rs_rating"},"direction":"desc"},
               {"expr":{"type":"ref","ns":"row","field":"ticker"},"direction":"asc"}],
  "limit": {"type":"ref","ns":"param","field":"max_names"}
}
```

- **Fields, filter, sort keys and limit are expressions.** The row limit can be a parameter and optimized.
- **A query runs on its own** through the query service.
- **The output fields are what the query selects.** No hardcoded list of returned columns.
- **Deterministic order** stays required; the validator suggests `ticker asc` as the tie-breaker instead of an editor writing an invalid empty sort.
- **One query model** replaces the universe, data and table query models, using the module registry's dataset and join declarations.

### 4.5 Rules return effects

```python
class Rule(BaseModel):
    id: str; label: str
    when: BoolExpr
    then: list[Action]
    priority: int = 0
    once: OnceScope | None = None      # "symbol" | "position" | "strategy"

class Action(BaseModel):              # e.g. TargetWeight, Insight, ExitFraction, SetStop
    type: ClassVar[str]
    def effects(self, ctx: EvalContext) -> list[Effect]: ...    # pure; no mutation
    def describe(self, ctx) -> str: ...

class RuleSet:
    def evaluate(self, ctx: EvalContext) -> RuleTrace:           # effects plus why each rule matched
```

- **Python only.** Rules read metric values from the row plus state namespaces. They never recompute market data.
- **Pure.** Actions return typed effects such as `TargetWeight(symbol, 0.95)`. The slot applies them. A rule is tested with a dictionary of inputs and an expected list of effects.
- **Traced.** `RuleTrace` records each condition's result, including unknown parts, and each effect. It feeds decision evidence, the UI and MCP dry runs.
- **Ordered.** Priority, then authored order. A terminal action, a full exit, an Alpha insight (0040) or a Portfolio target ([0094](../adr/0094-portfolio-first-target-wins.md)), stops later rules for that symbol.
- **One rule model and one executor** replace `Rule`, `SlotRule`, `ExecutableRule` and `ExecutableSlotRule`.

### 4.6 Slots

*Corrected 2026-12-08 to match `sigmarail_spec/rules/slots.py` ([ADR 0081](../adr/0081-slot-fixed-behaviours.md) rule 4). The rest of this document is historical.*

Each slot is one fixed SigmaRail class per LEAN slot. It declares its decision unit, the namespaces in its context (every slot also reads `param`, `def`, `mkt` and `regime`, [ADR 0033](../adr/0033-market-regime-and-drawdown-pause.md)), the effects it accepts, how effects combine, and what "no match" means.

| Slot | Decision unit | Context | Effects | No match means |
|---|---|---|---|---|
| Universe | each query row | `row` | `include`, `exclude` | not included |
| Alpha | each member and each holding | `row`, `pos` | `insight(direction, period, confidence, weight, setup)`, terminal: the first matching rule names the setup ([0040](../adr/0040-named-setups.md)) | no new insight |
| Portfolio | each symbol with an insight or holding, plus the book | `cand`, `pos`, `sym`, `acct`, `order`, `row`, `grp` | `target_weight`, `target_quantity`, `exit`, each terminal: the first matching rule sets the target ([0094](../adr/0094-portfolio-first-target-wins.md)) | **no change** to the position or working orders |
| Risk | each open position | `pos`, `sym`, `acct`, `order`, `row`, `grp` | `exit_fraction`, `set_stop`, `cooldown`, `pause_entries` | no change |
| Execution | each target that differs from holdings | `order`, `row`, `acct` | `order(type, session, limit, stop, attach_stop, tif)`: market at the open or close, limit at the open, close or for the day, buy stop and stop-limit for the day ([0028](../adr/0028-resting-session-orders.md)) | **not runnable**: every target must match a rule |

The slot code only builds the context, runs its `RuleSet`, reduces effects by a documented policy (a Risk `exit_fraction` scales the Portfolio's target rather than overriding it; [ADR 0081](../adr/0081-slot-fixed-behaviours.md) lists each slot's fixed behaviours) and converts the result to LEAN `Insight`, `PortfolioTarget` and order objects.

Risk sees the stops its own decision sets: when `set_stop` changes a position's stop, the slot applies it and runs that position's Risk rules that have not matched yet again, on the new stop. `set_stop`, `cooldown` and `pause_entries` are applied after each pass, so a later pass reads them. A rule matches at most once per decision and `once` state carries between passes, so each effect applies once. A stop set at the first decision after a fill is therefore checked against the fill session's close in that decision, which is ADR 0015's `decision_time` exit at the next session.

**State services** live outside the slots and supply namespaces:

- **Position:** entry, stops, highest price, R multiple, days held.
- **Order:** pending, rejected, partially filled.
- **Account:** cash, exposure, positions.

**Decision time is document data,** for example `"schedule": {"decide": "before_open", "minutes": 30}`.

### 4.7 Strategy document

```json
{
  "kind": "sigmarail.strategy", "version": 3,
  "name": "SPY buy and hold",
  "params":  {"target": {"type":"number","value":0.95,"min":0.5,"max":1.0}},
  "defs":    {},
  "schedule":{"decide": "before_open", "minutes": 30},
  "universe":{"query": {"type":"query","version":3,"from":"screener",
                "fields":{"ticker":{"type":"ref","ns":"row","field":"ticker"}},
                "where":{"type":"eq","left":{"type":"ref","ns":"row","field":"ticker"},"right":{"type":"lit","value":"SPY"}},
                "order_by":[{"expr":{"type":"ref","ns":"row","field":"ticker"},"direction":"asc"}],
                "limit":{"type":"lit","value":1}},
              "rules":[{"id":"u1","label":"Include query rows","when":{"type":"lit","value":true},"then":[{"type":"include"}]}]},
  "alpha":    {"rules":[{"id":"a1","label":"Go long","when":{"type":"lit","value":true},
                "then":[{"type":"insight","direction":"up","period_days":{"type":"lit","value":1}}]}]},
  "portfolio":{"rules":[{"id":"p1","label":"Buy once, then hold",
                "when":{"type":"all","items":[
                   {"type":"not","item":{"type":"ref","ns":"pos","field":"is_open"}},
                   {"type":"not","item":{"type":"ref","ns":"order","field":"is_pending"}}]},
                "then":[{"type":"target_weight","weight":{"type":"ref","ns":"param","field":"target"}}]}],
              "allocation":{"order_by":[{"expr":{"type":"ref","ns":"row","field":"ticker"},"direction":"asc"}],
                "max_positions":{"type":"lit","value":1},"max_weight":{"type":"lit","value":0.95},
                "max_exposure":{"type":"lit","value":0.95},"cash_buffer":{"type":"lit","value":0},"overflow":"skip"}},
  "risk":     {"mode":"none"},
  "execution":{"rules":[{"id":"e1","label":"Market on open","when":{"type":"lit","value":true},
                "then":[{"type":"order","order_type":"market","session":"open"}]}]}
}
```

The Universe query is SQL. The Portfolio rule is state: buy when not held and no order is pending, otherwise do nothing. A rejected order clears the pending flag, so the same rule tries again next session.

### 4.8 Recipes, not hidden generators

The risk and portfolio ladders become **recipes**: functions an agent or the UI calls to insert ordinary rules and definitions into the document, such as `recipe.r_ladder(stop="2 ATR", trims=[(2.5, 0.2), (4.5, 0.33)])`. The output is a normal rule list anyone can read, edit and diff. The runtime never generates rules. Presets become documents built from recipes.

### 4.9 Pluggable implementations

The catalog stays the only way code enters. It holds node classes, metric implementations, action classes, recipes and slot classes, each with a stable ID and version. A run records the catalog and metric registry digests. A host registers a new node or metric by importing it explicitly; the binder, linter, `describe` and UI renderer work through the shared contract.

The UI gets a **generic renderer** driven by each node's schema and `describe()`. Specialized editors, such as the filter-chip editor, stay optional and must convert to and from the tree without loss.

### 4.10 Parameters and optimization

- Tunable values are declared in `params` with type and range, and referenced as `ref param.x`.
- The optimizer varies only declared parameters. Each candidate is the document plus a parameter set with its own hash, validated and admitted like any run.
- LEAN `GetParameter` passes only the run package identity, never strategy behavior.
- Walk-forward and out-of-sample splits belong to the run spec.

### 4.11 One engine for backtest, paper and live

- **Run spec** is separate from the strategy and always explicit: dates or live, cash, benchmark, data snapshot, fees and slippage, brokerage. No silent fallbacks.
- **Run package** = strategy bytes and hash, parameter set, run spec, catalog and metric registry digests, compiler and LEAN build. LEAN verifies it before subscribing to data.
- **Live** differs only in data source, clock and broker. Promotion to live requires a backtest of the same strategy hash.
- **Benchmark and schedule anchor** are run settings, not universe members.

### 4.12 Agent and MCP surface

| Tool | Purpose |
|---|---|
| `catalog.describe` | nodes, metrics, actions, slots, namespaces, backends, examples |
| `metric.define`, `metric.preview`, `metric.promote` | create a metric, compute it for dates, request storage |
| `query.preview` | run a query for a date |
| `strategy.patch` | operations addressed by rule ID and field path, applied and saved in one step against the current hash, with validation results ([0026](../adr/0026-shared-strategy-editing.md)) |
| `strategy.validate` | structured diagnostics with slot, path and code |
| `strategy.explain` | plain-English description of the whole document |
| `strategy.dry_run` | run all five slots for one date and return rule traces |
| `backtest.submit`, `optimize.submit`, `deploy.start` | runs, through one admission service |
| `run.trace` | per-day decisions: matches, effects, orders, fills |

Studio uses the same services. It is a full authoring tool: a person can build a whole strategy there, an agent can build it through MCP, or both can edit the same strategy together ([0026](../adr/0026-shared-strategy-editing.md)). Studio also shows the document's description, traces and results.

### 4.13 Testing

| Level | Proves |
|---|---|
| Node | validation, unknown handling, `describe`, SQL lowering or Python evaluation |
| Parity | SQL and Python agree for nodes that claim both |
| Metric | definition vs stored column over history; point-in-time correctness |
| Rule | given inputs, a rule set produces exact effects and traces |
| Slot | correct context and effect reduction, with fake LEAN objects |
| Reference strategy | SPY buy-and-hold, liquid universe, daily momentum: expected insights, targets, orders and fills per day, including a rejected order |
| End to end | build from empty via MCP, backtest in LEAN, reconcile cash and equity, review in Studio |

### 4.14 Precedents

No single public system combines all of this, but each layer follows an established pattern:

- **Slots:** QuantConnect LEAN's Algorithm Framework; NautilusTrader for one definition across backtest and live.
- **Expressions and metrics:** WorldQuant BRAIN formula alphas; Microsoft Qlib's expression engine; Zipline Pipeline's windowed and cross-sectional factors; dbt MetricFlow and Cube for define-once, store-or-compute metrics.
- **SQL compilation:** sqlglot, already used here for parsing and lineage, builds and renders SQL as expression trees ([ADR 0010](../adr/0010-sql-lowering-with-sqlglot.md)). Ibis and Substrait solve a multi-engine problem SigmaRail does not have.
- **Safe rules:** Google CEL (typed, side-effect free, host-registered functions, explicit unknowns); Open Policy Agent and AWS Cedar (policy as data, decisions returned, decision logs and tests).
- **No-code trading trees:** Composer.

The new part is the integration: one grammar that becomes screener SQL and LEAN rules, with an agent as the primary author.

---

## 5. Migration plan

1. **Agree the contract:** this document and the decisions in section 6.
2. **Expression core:** unified node classes, typed literals, `ref`, `defs`, `params`, three-valued logic, the node contract and parity harness. *Done when* the three reference strategies' screens and rules are written in it.
3. **Metric registry and unified query:** registry, resolver and the SQL backends, starting from existing warehouse columns. *Done when* current screener presets return identical rows.
4. **Rule engine:** one `Rule`, pure actions, `RuleSet` with traces, and state services. *Done when* rule tests run without LEAN.
5. **Slot framework:** five thin slot classes, reducers and the run package. Admit only documents whose nodes, metrics and actions all have tested implementations. *Done when* SPY passes its day-by-day test in LEAN.
6. **Reference strategies:** liquid universe and daily momentum, then optimization over declared parameters, then SPY paper trading.
7. **Removal:** remove the old runtime, grammars and schema 2 component by component, without waiting for rewrites ([ADR 0025](../adr/0025-v3-only.md)). Strategies that are still wanted are written as new version 3 documents; recipes replace ladders. Stored schema 2 records stay as read-only history.

Steps 2 to 4 need no LEAN. Schema 2 gets no fixes (ADR 0025).

---

## 6. Decisions

Each decision is a record in [`docs/adr/`](../adr/README.md); the record is authoritative.

| Decision | Record | Status |
|---|---|---|
| Design records live in the repository | [0001](../adr/0001-design-records-in-repo.md) | Accepted |
| Metrics are computed SQL first; Python only when SQL or ClickHouse extensions are not feasible | [0002](../adr/0002-sql-first-metrics.md) | Accepted |
| Unknown fields, short histories and missing data are handled differently | [0003](../adr/0003-three-valued-logic.md) | Proposed |
| One expression and query grammar; no converters | [0004](../adr/0004-one-expression-grammar.md) | Accepted |
| Rule actions return effects | [0005](../adr/0005-rules-return-effects.md) | Accepted |
| No-match semantics per slot | [0006](../adr/0006-slot-no-match.md) | Accepted |
| Explicit run settings; optimization only over declared parameters | [0007](../adr/0007-explicit-run-settings.md) | Accepted |
| Metric registry lives with the module registry | [0008](../adr/0008-metric-registry-home.md) | Accepted |
| Clean strategy document version 3 | [0009](../adr/0009-strategy-document-v3.md) | Accepted |
| SQL lowering builds sqlglot trees; Ibis not adopted | [0010](../adr/0010-sql-lowering-with-sqlglot.md) | Proposed |
| Version 1 scope: daily US equities, long only, one account, including live | [0011](../adr/0011-version-1-scope.md) | Accepted |
| Position, order and account state fields | [0012](../adr/0012-strategy-state.md) | Proposed |
| Declared allocation step for choosing among candidates | [0013](../adr/0013-portfolio-allocation.md) | Proposed |
| Capture run inputs for reproducibility | [0014](../adr/0014-run-input-capture.md) | Proposed |
| Decision timing, price basis and stops | [0015](../adr/0015-timing-price-basis-stops.md) | Proposed |

---

## 7. Evidence

Paths are relative to the repository root.

| Claim | Source |
|---|---|
| Expression nodes and unions | `packages/sigmarail-spec/src/sigmarail_spec/expr.py` |
| Numeric-only rule literals | `expr.py` `LitVal._numeric_only` |
| Query literals allow strings and booleans; no `neq` | `packages/sigmarail-spec/src/sigmarail_spec/universe_query.py` |
| Duplicate universe query model | `src/sigmarail/features/ir/universe_query_v1.py` |
| Separate data and table query grammars | `packages/sigmarail-spec/src/sigmarail_spec/data_query.py`, `src/sigmarail/features/table_query_v1.py` |
| SQL lowers only `col`, `lit`, `formula`; no `neq` | `src/sigmarail/features/ir/sigmarail_bool_expr.py` |
| Python rejects offsets | `packages/sigmarail-spec/src/sigmarail_spec/expression_context.py` |
| Missing-data semantics | `packages/sigmarail-spec/docs/EXPRESSIONS.md` |
| Nested extension limit | `packages/sigmarail-spec/docs/IMPLEMENTATIONS.md` |
| Two rule models and executors | `packages/sigmarail-spec/src/sigmarail_spec/strategy/rules.py`, `strategy/pipeline.py`, `implementation_catalog.py` |
| New format not compilable or runnable | `strategy/compiler.py` `compile_pipeline`, `strategy/readiness.py` |
| Runtime defaults | Schema 2 runtime, deleted with it (#1007) |
| Generated ladders | `strategy/risk_ladder.py`, `strategy/pcm_ladder.py` |
| Optimizer uses LEAN parameters | `studio/sigmarail_studio_mcp/backtest_runner/optimizer_runner.py` |
| Run fallbacks | Schema 2 `ir` package, deleted with it (#1007) |
| Live requires a backtest | `studio/screens/live_runtime.py` |
| Earlier gap analysis (archive branch) | `docs/strategy/five-slot-composable-rules-gap-analysis.md` |
