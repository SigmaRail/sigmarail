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

| Area | Evidence in source | Assessment |
|---|---|---|
| Canonical document | `packages/sigmarail-spec/src/sigmarail_spec/strategy/pipeline.py` defines five ordered slot lists, strict slot models, and rejects mixed legacy/canonical fields. | Partial: structural contract exists. Rule `when`/`then` are raw dicts until catalog binding, so generated JSON Schema and frontend do not yet fully describe the nested executable expression contract. |
| Rule composition | `strategy/rules.py` has typed action classes, catalog metadata, and an existing `Rule.execute`. | Partial: `Rule.execute` is not the interpreter used by `PipelineDocument`; `once_scope` is in `SlotRule` but runtime bookkeeping in `Rule.execute` is keyed by name only. Priority ordering, terminal behavior across rules, typed effects, and slot contexts need one canonical evaluator. |
| Expression composition | Existing bool/operand AST and `BoolExprEditor` can build nested expressions. | Partial: the composer supplies a slot-specific default comparison (`close >= 0` or `pos.r >= 0`). This silently creates a predicate and invents semantics. A new rule must begin without a condition; users explicitly choose scope, operand, operator, and value. |
| Action authoring | Generic rule composer consumes generated action catalog metadata for names, parameters, and backend labels. | Partial: action widgets are generic by parameter kind, but catalog metadata does not yet define full operand types/scopes, conditional visibility, validation UX, effect result types, or parameter control schema. “LEAN pending” actions can be saved to drafts, but no LEAN backend implementation exists. |
| Default SPY strategy | Legacy strategies are opened through the existing slot-card editor. The screenshot’s fixed T1/T2/T3, ATR, hold, and cooldown controls are legacy UI behavior. | Fails product direction: legacy form still presents bespoke strategy controls as if these were composable rules. Do not silently convert or erase saved behavior. Show legacy documents read-only with an explicit migration/re-author workflow and a field-by-field conversion report. |
| Empty drafts/readiness | `readiness.py` warns per canonical empty slot; `pipeline_slot_runtime_diagnostics` reports configured-but-unimplemented LEAN slots. Save paths support canonical drafts. | Partial: inspect every ingress, including GraphQL, REST, Apollo MCP, FastMCP, optimizer variants, paper/live, queued worker snapshots, and direct LEAN. One shared admission service and immutable revalidation are still needed. |
| Compile/runtime | `compiler.py::compile_pipeline` intentionally rejects `slot_rules_version=1`; `lean_framework_interpreter.py` rejects canonical slots until interpreters exist. | Correctly fail-closed, but core execution is absent. No canonical compiled schema 3, generic five-slot LEAN rule interpreter/effect bridge, or source-to-LEAN run package is implemented. |
| Migrations | Legacy pipeline remains accepted for existing compile paths. | Missing: deterministic authoring/compiled migration, preservation of source bytes/hash, explicit unsupported conversion diagnostics, and legacy runtime pinning are not complete. |
| Studio/MCP parity | Studio canonical draft editor and save path exist; MCP save supports canonical draft validation in one adapter. | Partial: prove identical schemas, validation diagnostics, add/replace/remove/move operations, and normalized hashes through both Studio and every MCP transport. Catalog discovery and compile/migration previews must share the same service. |
| Five-slot references | `docs/strategy/quantconnect-model-ast-review.md` and coverage JSON contain model mapping work. | Not yet acceptance-complete: build SPY B&H, Liquid Universe, and Daily Momentum from an empty doc and pass Studio, MCP, compile/decompile, LEAN, order, and accounting tests. |
| Primary stack | Local `/health` currently responds `healthy`. | Not deployment evidence. Must identify UI/API/worker/MCP source and revisions and visibly exercise the saved canonical edit/run flow after backend support exists. |

## Violations to remove before calling the editor composable

1. **No implicit condition.** `CanonicalSlotsEditor.tsx::defaultComparisonFor` creates an expression on rule creation. Start with an unconfigured expression builder; Apply remains disabled until the user composes a valid condition.
2. **No fixed legacy rule panel presented as the canonical editor.** Existing stored legacy strategies need a read-only view and migration report. Only after deterministic conversion may the generic slot-rule editor be enabled. Ambiguous risk behavior requires re-authoring; do not guess.
3. **No backend support inferred from labels.** `ActionSpec.backends` must be generated from registered implementation metadata and verified against actual host adapters. Until then, all canonical actions remain non-runnable; only draft authoring is permitted.
4. **No second semantic owner.** Remove or isolate legacy compiler/runtime choices after migration. UI-only settings and `PipelineDocument` legacy stages must not remain alternative sources for a canonical document.
5. **No generic action that hides required decisions.** For example, “Enter” cannot rely on a hidden `size_expr`, sizing policy, order style, or framework default. Required size, target semantics, time-in-force/session, and risk selection must be represented explicitly in typed nodes and visible in the document.
6. **No mismatched rule execution contract.** Define stable ordering (priority then authored order), once identity/scope, missing-as-unknown predicate behavior, action sequencing, terminal effects, and per-slot context. Use that implementation for preview and LEAN execution.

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

- Replace legacy fixed risk/portfolio/alpha/execution widgets with a legacy read-only explanation plus explicit migration/re-author action; never hydrate canonical authoring from compiled defaults.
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
