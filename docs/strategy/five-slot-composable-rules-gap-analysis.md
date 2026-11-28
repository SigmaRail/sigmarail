# Five-Slot Composable Rules: Gap Analysis and Completion Plan

**Status:** implementation in progress; canonical drafts are authorable but not executable in LEAN.
**Contract in the current checkout:** `PipelineDocument` schema 2, expression dialect 3,
`slot_rules_version: 1`.

This document is an evidence-based implementation checklist. A capability is not called supported
because a control or JSON schema exists: the same behavior must be authored, validated, compiled,
executed by the intended backend, and covered by round-trip tests.

## Product invariant

Each of Universe, Alpha, Portfolio, Risk, and Execution is a list of explicit rules. A rule consists
of a typed boolean expression, metadata (ID, label, priority, once/scope), and ordered typed actions.
Expression operands are the reusable units that describe conditions and values. Studio and MCP edit
this same document. The host resolves stable IDs only against its approved implementation catalog;
documents never name Python modules, imports, classes, or callables. A missing slot may be saved as a
draft and warned about, but a run is rejected before job creation. Explicit `no_risk` is a selected
Risk behavior, not an implicit default. No editor seed, compiler default, strategy name, or order tag
may create behavior absent from the authored document.

## Current behavior and gaps

### Enforcement audit: does the current implementation follow the composition rule?

| Invariant | Evidence | Current assessment / required continuation |
|---|---|---|
| A rule is a predicate plus ordered effects, not a named strategy widget. | `CanonicalSlotsEditor` stores `when` and `then`; its action list and parameters come from generated action metadata. | The canonical editor follows this shape. Keep legacy fixed controls read-only and never hydrate canonical drafts from them. |
| Expressions are reusable units and available only where their declared capability allows. | Canonical condition and action-operand editors intersect generated node capability (slot, site, Python implementation, authoring contract); nested composites inherit those limits. | Improved in commit `71e0256`. Static React components still render the grammar, so add a renderer contract and schema coverage test whenever a node is added. Context-specific invalid references must be rejected before save, not merely hidden in Studio. |
| Canonical grammar stays composable instead of accumulating one-off sugar. | The catalog now marks `between` and `col_eq`/`col_gte`/`col_lte` as legacy-only in `slot_rules_v1`; Spec binding rejects them recursively. | Implement equivalent rules with `all` plus generic comparisons and operands. Keep the shortcut nodes for legacy/query compatibility; do not expose them as canonical slot rules. |
| Studio and MCP author the same validated document. | Studio REST and MCP validation now call Spec's `validate_pipeline_document`; both receive the same normalization, migration report, catalog digest, slot warnings, and runtime errors. | Still incomplete: compare normalized bytes/hashes through every REST, Apollo GraphQL, and FastMCP add/edit/remove/reorder/save/load path; save and compile orchestration remain separate. |
| The compiled artifact and LEAN runtime execute the authored tree. | The compiler rejects canonical documents; `require_authored_pipeline` and readiness diagnostics reject populated slots without adapters. | Correctly fail closed, but this means canonical authoring cannot yet produce a runnable backtest. Do not treat UI or Python evaluator support as LEAN support. |

| Area | Evidence in source | Assessment |
|---|---|---|
| Canonical document | `PipelineDocument` defines five ordered slot lists and rejects mixed legacy behavior fields. It now carries `universe_query` as a separate, typed `UniverseQueryV1` envelope; canonical Universe readiness requires both that query and at least one membership rule. | Partial: Rule `when`/`then` are raw dicts until catalog binding, and canonical compile/LEAN execution remain unavailable. Canonical queries must use the typed JSON `where` tree; `where_sql` is rejected. |
| Rule composition | `ImplementationCatalog.bind_strategy_slots` binds `ExecutableSlotRule` instances, sorts by priority while preserving authored ties, enforces once scopes, and stops after terminal effects. | Partial: this evaluator has no LEAN slot contexts/effect sinks and is not wired to the framework lifecycle. Preview and LEAN must call the same evaluator. |
| Expression composition | Existing bool/operand AST and `BoolExprEditor` build nested expressions. Canonical rule creation starts with empty operands; Apply remains disabled until the condition is complete. The canonical editor filters boolean and numeric units through generated slot/site/backend/contract capability metadata, including nested operands and action values. | Improved, still partial: rendering is a trusted frontend registry, not generated from node schemas. Some catalog nodes have no composable Studio renderer, and context/scope errors can still be found only by Spec validation. The generated catalog now excludes legacy column-predicate shortcuts from canonical slot rules; those conditions can be composed from `all` + comparisons + operands instead. |
| Universe screener query | Canonical drafts keep `universe_query` separate from membership rules. Studio binds output fields, deterministic sort, row cap, and the recursive `where` editor to the saved query; preview submits that exact query. A supported legacy screener filter can be forked into it with an explicit Universe inclusion rule, while other slots remain empty. | Adding a query writes a visible minimal envelope: ticker output, ticker ascending (required deterministic ordering), 5,000 row cap, and the query-level empty `all` sentinel (no filter). These are query-envelope mechanics, not implicit slot rules. Output fields, sort, cap, and filter are editable. SPY migration and exact-AST preview are covered by Studio tests. Canonical compilation and LEAN execution still do not consume this query. Unsupported legacy query shapes remain read-only for manual re-authoring. |
| Action authoring | The generic composer reads generated action parameters. Canonical Portfolio now exposes `set_target(weight)` with an expression operand and a signed `[-1, 1]` weight; legacy `resize` is hidden from canonical authoring to avoid duplicate labels and legacy target semantics. Canonical UI continues to hide legacy-only `enter`, `add`, `displace`, and deprecated `cap_weight`. | Partial: the Spec evaluator validates and applies the target effect through a typed context, but no canonical action has a LEAN effect adapter; backend support remains Python-only. |
| Default SPY strategy | Existing noncanonical strategies now render read-only with their legacy document inspectable; fixed slot widgets are hidden and saved content is not rewritten. | Safer migration boundary, but no lossless migration or one-click fork/re-author flow is implemented. |
| Empty drafts/readiness | `readiness.py` warns per canonical empty slot; `pipeline_slot_runtime_diagnostics` reports configured-but-unimplemented LEAN slots. Save paths support canonical drafts. | Partial: inspect every ingress, including GraphQL, REST, Apollo MCP, FastMCP, optimizer variants, paper/live, queued worker snapshots, and direct LEAN. One shared admission service and immutable revalidation are still needed. |
| Compile/runtime | `compiler.py::compile_pipeline` intentionally rejects `slot_rules_version=1`; `lean_framework_interpreter.py` rejects canonical slots until interpreters exist. | Correctly fail-closed, but core execution is absent. No canonical compiled schema 3, generic five-slot LEAN rule interpreter/effect bridge, or source-to-LEAN run package is implemented. |
| Migrations | Legacy pipeline remains accepted for existing compile paths. | Missing: deterministic authoring/compiled migration, preservation of source bytes/hash, explicit unsupported conversion diagnostics, and legacy runtime pinning are not complete. |
| Studio/MCP parity | Studio canonical draft editor/save path and MCP save exist. Studio REST validation and MCP validation now delegate to the Spec-owned shared validator. | Partial: prove identical schemas, add/replace/remove/move operations, and normalized hashes through REST, Apollo GraphQL MCP, and FastMCP. Save and compile orchestration and migration/compile previews still need a shared service. |
| Five-slot references | `docs/strategy/quantconnect-model-ast-review.md` and coverage JSON contain model mapping work. | Not yet acceptance-complete: build SPY B&H, Liquid Universe, and Daily Momentum from an empty doc and pass Studio, MCP, compile/decompile, LEAN, order, and accounting tests. |
| Primary stack | Local `/health` currently responds `healthy`. | Not deployment evidence. Must identify UI/API/worker/MCP source and revisions and visibly exercise the saved canonical edit/run flow after backend support exists. |

## Completion blockers by user-visible outcome

1. **A user can compose all supported rule trees.** Generate a renderer contract from each registered node schema: shape, child ports, result type, slot/site/context support, defaults and documentation. The UI should hide only nodes with no registered renderer and present a precise unsupported-node diagnostic when opening an older tree. Add parity checks between renderer IDs and Spec IDs. Current slot filtering is a guardrail, not a fully schema-generated editor.
2. **A user can save through either authoring surface.** Put add/replace/remove/move, validation, normalization, migration preview and compile preview behind one service. Exercise the real Studio REST route, Apollo GraphQL MCP route and FastMCP adapter against the same fixture and compare normalized authored documents and diagnostics.
3. **A user can run the saved document.** Version the compiled schema and add LEAN adapters for the five slots. Use a common evaluation context/effect contract, preserve native LEAN boundaries in adapters, and make every required action's backend support visible. Until then, the present slot runtime diagnostic is the correct result for any populated canonical strategy.
4. **A user can migrate an existing model safely.** Provide dry-run migration with original source/hash, per-path converted/unsupported results, and a fork/re-author workflow. Do not translate screenshot-only tranche controls to generic rules without proving equivalent state, timing, and partial-fill semantics.
5. **The delivered service is the tested service.** Build the reference strategies from empty documents using Studio and MCP, compile/decompile, run LEAN, verify orders and accounting, then update the primary Compose stack and verify all component revisions plus the visible user flow at `http://127.0.0.1:4300/`.

## Violations to remove before calling the editor composable

1. **No implicit condition.** Fixed for canonical rule creation: conditions start empty and Apply requires a complete expression. New comparisons also use the first comparison operator declared for the slot rather than forcing `gte`.
2. **No fixed legacy rule panel presented as the canonical editor.** Fixed for the editor boundary: noncanonical saved documents are read-only and inspectable. Deterministic conversion and a safe fork/re-author workflow remain.
3. **No backend support inferred from labels.** `ActionSpec.backends` is generated and canonical action selection excludes legacy-only actions. All current canonical actions still lack LEAN support; only draft authoring is permitted.
4. **No second semantic owner.** Remove or isolate legacy compiler/runtime choices after migration. UI-only settings and `PipelineDocument` legacy stages must not remain alternative sources for a canonical document.
5. **No generic action that hides required decisions.** For example, “Enter” cannot rely on a hidden `size_expr`, sizing policy, order style, or framework default. Required size, target semantics, time-in-force/session, and risk selection must be represented explicitly in typed nodes and visible in the document.
6. **No mismatched rule execution contract.** Define stable ordering (priority then authored order), once identity/scope, missing-as-unknown predicate behavior, action sequencing, terminal effects, and per-slot context. Use that implementation for preview and LEAN execution.
7. **No shorthand-only canonical predicates.** Compact `between` and `col_*` nodes remain valid to the historical expression dialect but are excluded from `slot_rules_v1`. Canonical rules express equivalent logic using comparison, operand, and boolean-composition nodes, so Studio/MCP can build and inspect the same trees.

## Required completion sequence

### 1. Freeze and test the semantic contract

- Define expression result types (`bool`, scalar numeric, integer, string, symbol set, target/order effect) and evaluation scopes (`row`, `time_series`, `cross_section`, `position`, `account`, `pair`, `order`).
- Publish a per-node matrix: valid slots/sites, required context/data, history alignment and bar offsets, warm-up, unknown/missing behavior, backend support, semantic version, and examples.
- Make `all`/`any` non-empty, forbid implicit coercions, reject invalid references at bind time, and require unknown values to fail closed (`true` alone matches).
- Define slot effects and terminal semantics. A condition is always an expression tree; a rule groups expression + actions and adds only priority/once metadata.
- Derive UI, MCP schemas, docs, and capability metadata from this catalog. Frontend widgets may render declared parameter schemas but cannot invent strategy semantics.

### 2. Implement a single catalog-bound interpreter

- Bind every nested condition, operand, and action against an immutable host catalog. Unknown IDs, Python-path strings, undeclared fields, invalid namespaces, and slot/scope mismatches fail before execution.
- Evaluate conditions with explicit contexts and an `Unknown`/missing result; execute only when result is exactly true.
- Sort rules by ascending priority and authored order; track once state by `(strategy revision, slot, rule ID, declared scope key)`; stop the rule sequence on a terminal effect.
- Return typed effects (membership decision, insight, target, position-risk update, execution intent) rather than mutating arbitrary QCAlgorithm fields from nodes.
- Use this same evaluator in dry-run preview and LEAN adapters; keep LEAN object creation in small trusted adapters at slot boundaries.

### 3. Define minimum actions for three equity references

- **Universe:** explicit candidate inclusion over the authored query result; define whether query membership is the implicit starting set or an explicit action.
- **Alpha:** explicit directional insight and expiry; define symbol, period, confidence/magnitude/weight, and replacement/expiry semantics.
- **Portfolio:** explicit target sizing (fraction/equity, fixed quantity, or named sizing expression), zero/flatten semantics, and target reconciliation. “Enter” must not consult an unstored `size_expr`.
- **Risk:** explicit no-risk selection or composable position rules (exit/trim/ratchet/cooldown) with documented state, price basis, and evaluation cadence. Migrate T1/T2/T3 to separate rules only when each can be expressed without hidden tranche-specific runtime switches.
- **Execution:** explicit order intent with session, type, time-in-force, quantity source, order lifecycle, idempotent retry/cancel/partial-fill semantics, and brokerage constraints.

Implement only actions with end-to-end semantics for the three reference cases; mark other actions unavailable for LEAN. Do not use generic callable/function nodes or arbitrary Python extension code from documents.

### 4. Version compiled contract and migration

- Introduce the planned compiled `SigmaRailStrategyV2` schema version 3 with an explicit canonical slot payload and implementation/catalog digest.
- Compile only on the server after validation. Draft saves have authored document/hash and no runnable artifact. Bind the authored source through resolver and binder to the LEAN startup guard.
- Preserve authored bytes/hash, compiled bytes/hash, compiler/catalog identity, LEAN build, data snapshot, and resolved run inputs.
- Provide deterministic migration previews for authoring and compiled legacy forms. Preserve originals, run identities, and field-level reports. Ambiguous behavior remains read-only until the owner re-authors it.

### 5. Align Studio, MCP, and all run gates

- Replace legacy fixed risk/portfolio/alpha/execution widgets with a legacy read-only explanation plus explicit migration/re-author action; never hydrate canonical authoring from compiled defaults. The Universe fork currently migrates only the explicit screener filter/query and reports the deterministic ticker sort; migrate other slot behavior only when its translation is proven.
- Use generated expression/action schemas and catalog for both Studio and MCP. Support add, replace, remove, and move without separate business logic.
- Share validate, bind, preview, compile, migration preview, and admission services. Make draft-save warnings structured and run blockers slot-specific.
- Gate GraphQL and REST queueing, optimization candidates, paper/live admission, FastMCP direct workers, and worker-stage revalidation before any job/deployment record or LEAN subscription is created.

### 6. Validate and deliver

- Spec tests: expression typing/scopes, empty composites, unknown values, once scopes, terminal actions, catalog binding, and deterministic migrations.
- Contract tests: generated catalog/schema parity across Spec, Studio, and MCP; round-trip add/edit/remove/move; exact normalized authored and compiled hashes.
- Runtime tests: each supported action with realistic native LEAN contexts; source → resolver → binder → QCAlgorithm; rejection before subscriptions/jobs/orders; no behavior from absent values.
- E2E: construct all three references from empty strategies in Studio and MCP; inspect AST; compile/decompile; run LEAN; verify insights, targets, orders, fills, and independent cash/equity/P&L reconciliation.
- Deploy the verified commit to the primary local Compose development stack. Record UI/API/worker/MCP revisions and test the real user-visible rule flow at `http://127.0.0.1:4300/`.

## Exit criteria

The work is complete only when every supported catalog node passes the Spec → Studio/MCP → compile → LEAN → accounting path; unsupported nodes fail with precise diagnostics; legacy behavior cannot be mistaken for canonical composable authoring; all three reference strategies pass their E2E gates; and the local running stack identifies and shows the verified revision. Until then, report implementation and blockers by layer without describing the whole solution as complete.
