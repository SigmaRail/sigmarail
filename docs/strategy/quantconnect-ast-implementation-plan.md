# Implementation plan: QuantConnect examples through the SigmaRail AST

This plan is paired with [the model review and AST coverage matrix](quantconnect-model-ast-review.md). It converts the model gaps into code, migration, UI/MCP, runtime, and verification work. A score of 1 in that review is not an end-to-end capability claim.

## Product contract

- A new strategy has five fixed slots and **no strategy rules**. No preset entry, exit, sizing, or execution behavior is synthesized from its name, stage count, selected symbol, UI component, or absent fields.
- The author adds a typed rule in one of the five slots. Each rule is `when: BooleanExpr` plus one or more slot-valid effects. Expressions compute; actions change membership, emit an insight, create targets, manage risk state, or request an order.
- The same serialized Spec is authored through Studio and MCP, validated by Spec, compiled to the fixed SigmaRail LEAN adapters, and decompiled losslessly for read/edit. UI controls are schema-driven views of Spec nodes.
- Strategy JSON can refer only to stable IDs in the host's approved implementation catalog. It cannot name modules, classes, import paths, arbitrary Python, or arbitrary SQL.
- The baseline is an empty, inert draft. SPY Buy-and-Hold is a reference model users build by explicitly composing rules in all five slots; it is not preloaded by the editor. Validation warns for each empty slot, while backtest, optimization, and live-run admission reject the draft with slot-specific errors shown in Studio. A deliberate no-op is allowed only as an explicit, documented slot choice. Every selected default is serialized in the strategy document and shown in Studio; the compiler and LEAN adapter do not silently invent it. Operational defaults are labeled separately from strategy rules.

## Architecture decisions to settle before expanding grammar

### 1. Inventory and source-of-truth boundary

Create a checked inventory from `packages/sigmarail-spec/src/sigmarail_spec/expr.py`, `expression_context.py`, `evaluate.py`, `strategy/pipeline.py`, `strategy/rules.py`, `implementation_catalog.py`, compiler/decompiler, `src/sigmarail_lab/runtime/lean_framework_interpreter.py`, Studio, and MCP. For every persisted field classify it as: authored strategy semantics, framework operational setting, derived compiler field, display/provenance data, deprecated migration input, or unsupported. Identify the current competing surfaces (`Stage`, `PipelineBindings`, `PolicyRule`, `SizingConfig.rules`, `ExitTranche`, `RiskRule`, and compiled slot parameters); assign one canonical authored owner to each meaning.

Keep `UniverseQueryV1` as the query envelope. Reuse an expression node there only when field types, null semantics, timing, and lowering are identical. Do not combine Universe query selection/projection with time-series, cross-section, account, or order expressions.

### 2. Expression evaluation scopes and types

Define these scopes before implementing nodes:

| Scope | Data/context | First candidate use |
|---|---|---|
| `row` | one dated instrument row; typed fields and explicit point-in-time values | filters, arithmetic, fundamentals |
| `time_series` | one instrument plus ordered history and observation timestamps | returns, SMA/EMA, ATR, crosses |
| `cross_section` | same as-of time and a bounded candidate set | ranks, winsorized moments, quantiles |
| `position` | one held position and entry/lifecycle state | stops, holding period, R multiple |
| `account` | portfolio/capital/slot state | exposure, available slots, drawdown gates |
| `pair` | two identified synchronized legs plus spread/model state | pair spread, pair formation, linked action |
| `order` | order intent, status, fills, fees and leg linkage | execution state and reconciliation |

Every node definition must include result type, scope, fields accepted, slots/sites, required context, temporal alignment, warm-up length, missing-data result/policy, determinism, backend implementation and semantic version. No implicit bool/text-to-number conversion; empty conjunction/disjunction is invalid. `offset=0` is the as-of row and positive offsets mean bars ago. Reject history nodes in a runtime context without history. Do not compare SQL and runtime for a node unless both advertise the same semantics and parity fixtures pass.

### 3. Primitive vs. trusted typed block boundary

Use primitive AST composition for arithmetic and boolean logic over values already available in the declared scope. Add individually typed feature nodes/blocks for rolling or cross-sectional calculations, and registered estimator blocks for bounded stateful/multi-asset work. Avoid `FuncCall(name, args)`, `eval`, code strings, free-form SQL, or import path nodes. The pair model must use a pair identity and linked two-leg targets/orders; two unrelated per-symbol rules are not a safe substitute.

`ImplementationCatalog` remains immutable and host-owned, but metadata expands to include `result_scope`, `warmup`, `missing_data`, `semantic_version`, and schema/docs. Catalog validation must validate every nested extension node using only the active catalog. Unknown nested IDs fail at bind time. Catalog digest and LEAN build identity are stored in run provenance.

### 4. Rule/action contract across all five slots

Consolidate the rule envelope (`id`, label/description, priority/order, `once`, predicate, effects, version) and declare allowed effects per slot:

- **Universe:** include/exclude a candidate, with explicit evaluation cadence and membership lifetime.
- **Alpha:** emit/withdraw/expire a signed insight with direction, magnitude, confidence, weight and period expressions.
- **Portfolio:** an explicit `set_target(weight)` action over a signed target-weight expression, plus typed quantity/ranking/capacity actions as their runtime semantics are defined. Legacy `enter`/`add`/`resize` are not canonical because they depend on separate sizing configuration.
- **Risk:** stop, trim, exit, cooldown, exposure/position cap, account circuit breaker; persistent state is named and replayable.
- **Execution:** order intent, timing/session, order type, linked legs, replace/cancel policy; fill constraints belong to the execution adapter, not alpha.

Each action is a Pydantic class that both validates and implements its bounded semantics against a typed context protocol. Keep trusted LEAN construction at the adapter boundary; Spec package imports and parsing remain LEAN-free. Runtime supplies only the typed context for that slot.

## Work packages

### WP0 — Evidence and baseline inventory

1. Freeze the model-to-AST review table and store machine-readable examples/scores with source URL, access status, and date inspected.
2. Trace an empty PipelineDocument and each current preset through compiler -> compiled JSON -> decompiler -> Studio state -> MCP operations -> LEAN interpreter. Record every injected value and whether it changes trading behavior.
3. Run the explicit SPY Buy-and-Hold baseline backtest and capture saved authoring input/hash, compiled artifact/hash, runtime build identity, data coverage, insights, order attempts/fills/rejections, holdings, fees, and reconciled start/end accounting. Do not use an unreconciled run as a reference result.

**Exit:** inventory reviewed; no implicit behavior is labeled operational without proof; baseline reproducible or blockers listed with evidence.

### WP1 — Canonical v2 authoring / dialect 3 contract

1. Migrate authoring `PipelineDocument` to `schema_version: 2`, `expression_dialect_version: 3`; keep v1 and dialect 2 readers only during deterministic migration. Migrate compiled `SigmaRailStrategyV2` from schema 1 to schema 2 with the new five-slot rule envelope. Keep `LeanFrameworkV1` and Universe query versions independent.
2. Put ordered rule lists in each canonical slot. Remove duplicate rule meanings from legacy bindings/knobs or define deterministic projections with a lossless round trip. Store original payload and normalized hash plus migration report; refuse conversions that would substitute behavior.
3. Keep old authoring stages as migration input and map only losslessly representable stages. For unsupported `EntryTrigger`, custom data or legacy mode, return a field/path-specific unsupported report; never drop or replace it with a default.
4. Define strict types/scopes and catalog metadata. Add only first-tranche nodes with documented evaluator and parity limits.
5. Build JSON Schema/capability resources from Python models/catalog. Generated artifacts and `trading_lab/sigmarail_spec/` are produced by repository tools, never hand edited.

**Migration acceptance:** old unversioned PipelineDocument/v1+dialect2 and compiled V1/schema3 fixtures migrate deterministically; source hashes are stable; repeated migration yields the same target; unsupported shapes stop with actionable diagnostics.

### WP2 — Five-slot implementation and LEAN runtime

1. Refactor compiler/decompiler to preserve each slot's rule order, action order, once/terminal behavior, scope and typed payload. Compiled fixed LEAN model types remain host-selected.
2. Update generic slot interpreter to bind expressions/actions against the registered catalog and slot context before execution. No payload-driven import or model class lookup.
3. Add typed row/history/cross-section/position/account/pair/order contexts incrementally. Preserve native LEAN objects behind adapter types; keep the Spec model package import free of LEAN imports.
4. Implement action hosts for U/A/P/R/X. Empty slot returns the explicit no-op policy and produces no strategy effect. Configure framework operational requirements separately and visibly.
5. Add single-symbol equity Buy-and-Hold as the first smoke strategy: explicit universe membership, long insight, equal-weight/full-capital target (subject to buying power), no risk rule, explicit session/market order. Reconcile any unfilled capital and accounting.
6. Add supports by archetype, in order: simple hold/trailing stop; daily momentum and EMA; liquid universe and value; gap/ORB only after intraday data/session semantics; outlier momentum after cross-sectional transforms; pairs after synchronized pair state/order reconciliation; sentiment only after point-in-time source contract. FX and Futures remain explicitly unsupported until their instrument adapters exist.

### WP3 — Studio and MCP from generated catalog

1. Generate/serve one catalog resource containing five slots, rule roles/effects, node JSON Schemas, labels/help/examples, scope/context/limitation metadata, and active implementation digest. No separate handwritten frontend role vocabulary.
2. Replace `LIVE_POLICY_ROLES`, `STRATEGY_FIELD_CATALOG`, hardcoded operand/operator lists and model-specific slot widgets as behavior sources with generated metadata and generic typed node editors. Preserve dedicated visual affordances only where they round-trip to a canonical node/action.
3. Every slot starts with an empty rule list. “Add rule” opens a choose-rule/effect composition flow and initializes a structurally valid, non-executing draft only after the user chooses a node. Never seed `setup_pass`, `conf_scale`, `always_long`, MOO/MOC, exit tranches, stop values, or sizing policy as implicit strategy behavior.
4. Keep baseline framework wiring visible in an “Engine requirements” area with a clear operational label. Any selected default is present in the strategy Spec and visible as the effective value. If the user changes execution policy, persist the exact action/spec field.
5. MCP exposes catalog discovery, add/update/remove/reorder rule, validation, compile preview, migration preview and save/load. Reject unknown IDs before persistence. Studio and MCP invoke the same Spec validation/compiler.
6. Ensure an unsupported legacy spec opens as a migration/error state with exact path and safe read-only rendering, never as a substituted strategy.

### WP4 — Research-model examples and docs

1. Store the five-slot matrix and scores as machine-readable fixtures alongside the human review. Scores describe SigmaRail capability only; source performance claims stay in separate fields.
2. For each first-release supported model provide a minimal serialized strategy, expression tree, slot actions, required data, warm-up/alignment/missing policies, LEAN adapter, and reproducible synthetic/market-data fixture.
3. Document all 13 Boot Camp archetypes, the two Research posts, public-source limitations, claims vs. independently reproduced results, and equity/Forex/Futures boundary.
4. Publish examples in documentation and generated agent-facing catalog. Confirm docs are generated or link to the same capability source.

## Implementation order and dependencies

`WP0 -> WP1 -> WP2 basic actions -> WP3 generic authoring -> WP4 minimum examples -> advanced features in data-dependency order.` The statistical outlier model depends on cross-section evaluation. Pairs depend on multi-symbol state and linked order lifecycle. Intraday strategies depend on session calendars and intraday price history. Sentiment depends on a licensed point-in-time source. No later model should be wired into the UI before those dependencies and runtime semantics exist.

## Test and operational acceptance matrix

| Layer | Required checks |
|---|---|
| Spec | composition/type errors; empty all/any; scope/slot/context refusal; history offset alignment; warm-up and null behavior; catalog nested binding; unknown IDs/path strings rejected; migration deterministic/hash preserving; schema snapshots |
| SQL/backend | allowlisted identifiers and parameterized literals; only declared SQL+runtime nodes compared; parity fixtures include nulls and lookback boundaries |
| Compiler/decompiler | exact rule/action/order/once/terminal and slot preservation; Studio and MCP edits compile and decompile without semantic drift |
| Studio | SPY Buy-and-Hold baseline renders each of its five serialized slot choices; incomplete drafts remain editable and validation warns per empty slot; backtest/optimization/live-run are blocked with slot-specific errors; explicit no-op choices are labeled; add rule starts a blank chooser, accepted action persists exact JSON, and reload preserves it; capability limitations visible; no dead control mutates hidden state |
| MCP | same capability digest/schema as Studio; add/patch/remove/reorder; validate/preview errors; save/load parity |
| LEAN | each action at native slot boundary; no LEAN import on Spec import/parse; realistic market context; orders, rejections, partial fills, holdings and fees inspected |
| E2E examples | construct supported models from empty strategy in both Studio and MCP, inspect persisted AST, compile/decompile, run representative LEAN jobs and reconcile accounting. At minimum Buy-and-Hold equities, liquid selection, and daily momentum before declaring the first release ready. |
| Delivery | build canonical Spec with `python packages/sigmarail-spec/tools/build.py --lean-source ../Lean`; sync vendor; run Spec tests, Studio tests/typecheck, service/MCP tests, LEAN tests; update primary local dev Compose stack; verify UI `http://127.0.0.1:4300/`, runtime identity matches API/UI revision, and exercise the visible rule flow. Commit only task-owned hunks/files; report merge/deployment separately. |

## First-release gate

The first release is **not** “all 15 models supported.” It is: the explicit SPY Buy-and-Hold starter has all five slot choices serialized and visible; incomplete drafts receive per-slot warnings and cannot be run; one simple equity Buy-and-Hold strategy can be built through both Studio and MCP using the same schema; the saved Spec is lossless through compile/decompile; LEAN emits the authored target only; orders/accounting reconcile; and the capability catalog clearly marks all other examples supported, partial, or unsupported with reasons. Expand model support only after this gate passes.
