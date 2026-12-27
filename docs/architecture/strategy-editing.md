# Strategy editing: technical design

**Status:** Accepted (2026-11-30, #86). Implements [ADR 0026](../adr/0026-shared-strategy-editing.md) and [ADR 0027](../adr/0027-save-incomplete-run-valid.md). Describes `main` at `87c7e6d`.

People in Studio and agents through SigmaRail MCP edit the same version 3 strategy document. This document says what changes in the Spec, the backend, MCP and Studio, and how it is tested and delivered.

## 1. Current behavior

| Area | Today | Code |
|---|---|---|
| Save | `POST /api/backtests/specs` writes the whole document. A version 3 document must pass every check. | `WorkspaceStrategySpecsView.post`, `views.py` |
| Concurrency | `expected_hash` is optional and is compared before the transaction, without a row lock. | same |
| Versions | A save to a strategy with runs, or with `force_new_version`, creates `<ir_id>-vN` with `mutation_type: fork`. | same |
| Hash | `content_hash` is SHA-256 hex of `json.dumps(spec, sort_keys=True, separators=(",", ":"))`. | same |
| Change check | `GET /api/backtests/specs/<ir_id>/head` returns `ir_content_hash`. Studio polls it every 15 s and offers a reload that discards local edits. | `DomainAPIRouteView`, `V3StrategyPanel.tsx` |
| Diagnostics | When the Pydantic model rejects a document, `parse_document` folds every model error into one message with no diagnostics. The backend reports it as one problem at path `$`, and the semantic checks, such as empty slots, never run. | `sigmarail_spec/document.py`, `v3_document_diagnostics` |
| Runs | A backtest stores `strategy_content_hash` and `strategy_snapshot`. Admission refuses a version 3 document with diagnostics. | `WorkspaceBacktestReference`, `views.py` |
| Optimizations | Store `base_strategy_content_hash` only. Launch is forwarded without version 3 validation. | `WorkspaceOptimizerReference` |
| Deployments | Store `strategy_content_hash` only, and require the approval run's hash to equal the strategy's current hash. | `WorkspaceDeploymentReference` |
| MCP save | `sigmarailSaveStrategy` calls the REST view in process through `_workspace_api_call`. | `graphql.py` |

## 2. Shared vocabulary: items

Merging (Studio) and edit results (backend) both work on **items**, the smallest units that change independently. `sigmarail_spec.edits.items(document)` returns a map from item key to value. Studio has a TypeScript twin, tested against the same fixtures (section 7).

| Key | Value |
|---|---|
| `name` | the name |
| `schedule` | the whole schedule object |
| `universe.query` | the whole query |
| `params.<name>` | one param spec |
| `defs.<name>` | one def expression |
| `<slot>.rule.<id>` | one rule object, for slots `universe`, `alpha`, `portfolio`, `risk`, `execution` |
| `<slot>.order` | the list of rule IDs in that slot |
| `portfolio.allocation.<field>` | one allocation field (`order_by`, `max_positions`, `max_weight`, `max_exposure`, `cash_buffer`, `overflow`, and `groups` when present: [0045](../adr/0045-group-limits.md)) |
| `risk.mode` | `none` or `rules` |

Values are compared by canonical JSON (sorted keys, compact separators).

## 3. Spec: `sigmarail-spec` (PR 1)

### 3.1 Outline check (ADR 0027 rule 1)

`edits.check_outline(document) -> list[Diagnostic]`. It works on the raw dictionary, not the Pydantic model. It checks:
- the top-level keys and their JSON types;
- every slot's `rules` is a list of objects;
- each rule `id` matches `^[a-z][a-z0-9_]{0,62}$` and is unique within its slot;
- `risk` is `{mode: "none"}` or `{rules: [...]}`.

Diagnostics use code `invalid_outline`. A non-empty result means the document can't be saved.

### 3.2 Diagnostics for the whole document

`edits.diagnose(document) -> list[Diagnostic]`, run in order:
1. **Outline problems.** If any are found, return them alone.
2. **Model errors.** Collect every Pydantic error from `StrategyDocument.model_validate`, not just the first. Each becomes code `schema` with a path built from the error location. A rule location uses the rule's ID, for example `alpha.rules[id=a1].when`, instead of a list index.
3. **Semantic checks.** Run `validate_document` on each slot or part that passed step 2. Today this runs only when the whole document is valid. The change means an incomplete rule no longer hides the empty-slot warning elsewhere.

`Diagnostic` gains an optional `rule_id`, so Studio can attach a diagnostic to its rule card. `v3_document_diagnostics` in the backend calls `diagnose`. Fixing step 2 is what removes the "1 problem, no location" bug.

### 3.3 Rule descriptions

`edits.describe_rules(document) -> dict[str, str]`, keyed by `<slot>.rule.<id>`. It holds `Rule.describe()` for every rule that parses, and omits the rest.

`edits.describe_expressions(document) -> dict[str, str]` holds `describe()` for every expression Studio's editor shows, keyed by the editor's path (`universe.query.where`, `defs.<name>`, `<slot>.rules[id=<id>].when`, `<slot>.rules[id=<id>].then[<i>].<field>`, `portfolio.allocation.<field>`, ...). It omits expressions that do not parse. Studio shows each expression collapsed to this one line and opens the form on demand (issue #152).

`edits.describe_changes(before, after) -> list[dict]` lists every item whose stored value differs between two documents, in document order (#1480). Each entry has `item`, `change` (`added`, `removed`, `changed`, or `moved` for a slot's rule order), `before`, `after`, `described` (`[{path, before, after}]`; a rule's own line and an expression's line come from the two functions above, while the lines for the schedule, the Risk mode and a rule order, and the second line of a rule added to a slot with other rules, are built from served titles and rule labels; a side that has no such part, or can't be described, is null), `title` (the Spec's title for the part, a rule's label or else its ID, or null), and `unit` and `display` from the Spec's setting where it has them. A rule order appears only when rules present on both sides are in a different order. An item it can't describe is still listed with both values.

### 3.4 Edit operations (ADR 0026 rule 5)

Pydantic models with `extra="forbid"`, discriminated by `op`. Rules are named by `slot` and `rule` (the rule ID), never by position.

| `op` | Fields | Effect | Fails when |
|---|---|---|---|
| `add_rule` | `slot`, `rule` (rule object), `after` (rule ID or `null` for first) | inserts the rule | the ID already exists in the slot; `after` is unknown; `slot` is `risk` with mode `none` |
| `remove_rule` | `slot`, `rule` | removes it | the rule is unknown |
| `move_rule` | `slot`, `rule`, `after` | moves it | the rule or `after` is unknown |
| `set_rule` | `slot`, `rule`, `field`, `value` | replaces one field: `label`, `when`, `then` (the whole action list), `priority` or `once` | the rule is unknown; the field is not listed |
| `set_name` | `value` | sets the name | |
| `set_schedule` | `value` | replaces the schedule | |
| `set_query` | `value` | replaces the universe query | |
| `set_allocation` | `field`, `value` | sets one allocation field; for `groups`, replaces the whole list, and `null` removes it ([0045](../adr/0045-group-limits.md)) | the field is not listed in section 2 |
| `set_param` | `name`, `value` (a param spec, or `null` to remove) | adds, replaces or removes the param | removing an unknown name |
| `set_def` | `name`, `value` (an expression, or `null` to remove) | adds, replaces or removes the def | removing an unknown name |
| `set_regime` | `value` (a regime block, or `null` to remove; ADR 0033) | declares, replaces or removes the regime block | |
| `set_risk_mode` | `mode` (`none` or `rules`), `discard_rules` (bool) | switches the Risk form | switching to `none` while rules exist and `discard_rules` is false |
| `insert_method` | `method` (a method ID from the catalog; [0054](../adr/0054-slot-authoring-facts.md) rule 5) | applies the method's operations to the document as it stands at that point in the batch; its rules go first in their slot | the ID is unknown; a rule, param or def it writes already exists; the document already has a query, a regime or an allocation field it sets; a method it requires is not inserted; a method it requires is not in the catalog (code `catalog_fault`, a fault in the catalog and not in the document) |

`edits.apply(document, operations) -> EditResult(document, touched)`:
- It is pure and copies the input.
- `touched` is the set of item keys changed. `add_rule`, `remove_rule` and `move_rule` also touch `<slot>.order`.
- On a failure it raises `EditError(index, code, message)` and nothing is applied. `index` is the operation's place in the batch, for `insert_method` too: a method's own operations are never numbered.
- Operations don't check expression contents. That is `diagnose`'s job, so an agent may add a rule whose condition it fills in later.

### 3.5 Blank documents and the reference merge

- `edits.blank_document(name)` is the smallest document that passes the outline: every part present, no rules, `universe.query` and the allocation limits `null`. It saves, and `diagnose` reports `missing_query`, `missing_value` for each allocation field and `empty_slot` for each slot. Building an example from it with operations is the rebuild-from-blank test (7.1).
- `edits.merge_documents(base, mine, theirs)` implements the section 6.4 table and returns the merged document and the conflicting item keys. It is the reference the merge fixtures are generated from (`tools/editing_fixtures.py`); Studio's `v3Merge.ts` must give the same results.

### 3.6 What stays unchanged

`document_hash` in `document.py` (prefix `sha256:`, `ensure_ascii=False`) is a different function from the backend's `content_hash`. The backend hash stays the save hash, because stored runs use it. Making the two the same is not part of this work.

## 4. Backend (PR 2)

### 4.1 Storage

New migration `0012`:
- **`StrategyRevision`:** `id` (UUID), `strategy` (foreign key to `WorkspaceStrategyReference`, deleted with it), `tenant`, `content_hash`, `title`, `document` (JSON), `source` (`studio`, `mcp`, `api` or `import`), `user` (nullable), `operations` (JSON, nullable), `created_at`. Indexed on `(strategy, created_at)`.
- **Backfill:** one revision per existing version 3 strategy, with source `import`.
- **`strategy_snapshot` (JSON, nullable)** added to `WorkspaceOptimizerReference` and `WorkspaceDeploymentReference`.

### 4.2 Service: `apps/sigmarail_bridge/strategy_store.py`

Both REST and GraphQL call this module directly. The MCP path stops going through `_workspace_api_call` for strategy writes, so the source is passed as an argument, not a header a client could set.

`save_document(workspace, user, ir_id, title, document, expected_hash, source, operations=None)`:
1. Refuse a schema 2 document with `unsupported_version` (ADR 0025).
2. Run `check_outline`. Problems give `invalid_outline` (HTTP 400) with diagnostics.
3. In `transaction.atomic()`, lock the row with `select_for_update()`.
   - For an existing strategy, `expected_hash` is required (`hash_required`, 409) and must equal `content_hash` (`conflict`, 409, returning `current_hash`).
   - For a new `ir_id`, `expected_hash` must be empty. An existing ID returns `conflict`.
4. Ownership and shared read-only checks stay as they are today. They run before the hash check, so another workspace never sees the hash. A stored schema 2 strategy is refused with `legacy_read_only` (409, ADR 0025 rule 3).
5. Compute `content_hash`. If it and the title equal the stored ones, return without writing a revision. A change to notes, category or tags alone updates the row without a revision.
6. Write the strategy row. `mutation_type` is `init` when created and `edit` after that. There is no `-vN` copy, and `force_new_version` is removed.
7. Write a `StrategyRevision`.
8. Return `{ir_id, ir_content_hash, diagnostics, runnable, rules}`, where `rules` comes from `describe_rules`.

`edit_document(workspace, user, ir_id, expected_hash, operations, source)`:
1. Lock the row, looked up in the caller's workspace, and check the hash, as in step 3. An ID that workspace doesn't have gives `not_found` (404).
2. Run `apply`. An `EditError` gives `invalid_edit` (400) with the failing `index` and the operation's error code as `reason`.
3. When the operations changed the document's name, the new name is also the strategy's title, without spaces around it. Otherwise, or when the new name is blank, the title stays as it was, even where the two differ. A new name longer than the 255 characters a title holds is refused with `invalid_request` (400) (#1513).
4. Save through steps 5–8 above, with the operations recorded.
5. Return the same result plus `touched`.

`edit_document` and `try_edit` share `_apply_checked(reference, workspace, user, expected_hash, operations)`: the ownership and shared read-only checks, the hash check, `apply` and the new name's length, in that order. Neither has its own copy of a check.

`try_edit(workspace, user, operations, ir_id=None, expected_hash=None, document=None, include_document=False)` (#1480) applies operations and writes nothing: no row, no revision, no lock.
1. Exactly one base: `ir_id` with `expected_hash` for a saved strategy, or `document`. Anything else gives `invalid_request` (400).
2. A saved base goes through `_apply_checked`, so it is refused as an edit is, with the same code and extras. A document base is refused with `unsupported_version` or `invalid_outline` as a save is.
3. Return `{ok, saved: false, name, base_hash, after_hash, operations, changes, checks_before, checks_after}`, and `document` when asked. `changes` is `describe_changes` with each entry's `operation_indexes`, from `EditResult.changed_by`. An operation is named on each item whose value it changed. One that adds, removes or moves a rule is named on that rule's item when it is listed, on `<slot>.order` when that is listed and the rule is in the slot on both sides, and otherwise on every rule added to that slot. Every entry names at least one operation. `touched` includes `<slot>.order` whenever a rule is added, removed or moved; `changes` lists it only when rules present on both sides are in a different order. Each of the checks is `validate_document` reduced to `diagnostics`, `runnable` and `requirements`, with each requirement's `text`. `after_hash` is the hash an edit with the same operations stores.

### 4.3 REST

| Endpoint | Change |
|---|---|
| `POST /api/backtests/specs` | Calls `save_document` with source `studio`, or `api` when the request isn't from a browser session. Returns diagnostics. Problems beyond the outline no longer refuse the save. |
| `POST /api/backtests/specs/<ir_id>/edit` | New. Body `{expected_hash, operations}`. Calls `edit_document` with source `api`. |
| `GET /api/backtests/specs/<ir_id>` and `/head` | Add `last_saved` with `source`, `user` and `at`, taken from the latest revision. |
| `POST /api/strategy/v3/validate` | Returns `diagnose`, `describe_rules` and `describe_expressions` (`expressions`). |
| `POST /api/backtests/specs/<ir_id>/pipeline-ops` | Unchanged here. Removed with schema 2 (ADR 0025). |

### 4.4 Admission

- **Backtests:** unchanged. A version 3 document with any diagnostic is refused before a job record exists.
- **Optimization:** before forwarding `POST backtests/optimize`, apply the same check to the base strategy. Store `strategy_snapshot` on the optimizer record.
- **Deployment:**
  - A deployment needs an approval run (`approval_run_required`, 400) of the same strategy (`approval_run_mismatch`, 409) that has a stored copy (`approval_run_without_snapshot`, 409).
  - It deploys that run's `strategy_snapshot` and stores the snapshot and hash on the deployment record.
  - A start on paper needs that run finished with its costs stated, and the Validator's standing `accept` on its exact version or the owner's override of a rejection. Risk's sign-off is needed for live only ([0149](../adr/0149-paper-without-sign-off.md)).
  - The check that the run's hash equals the strategy's *current* hash is removed, because the document may have changed since the run.
  - Remote deployment starts stay disabled, as they are today.

## 5. MCP (PR 2)

| Tool | Change |
|---|---|
| `EditSigmaRailStrategy` | New mutation `sigmarailEditStrategy(tenantId, irId, expectedHash!, operations: GenericScalar!)`. Calls `edit_document` with source `mcp`. Added to `mutation-allowlist.txt`. Returns `ok`, `irContentHash`, `touched`, `diagnostics`, `runnable`, `rules`, or on failure `code`, `message` and `currentHash`. |
| `TrySigmaRailStrategyEdit` | Query `sigmarailStrategyTryEdit(tenantId, operations, irId, expectedHash, document, includeDocument)` (#1480). Calls `try_edit`. A query, so not in `mutation-allowlist.txt`; it needs the `strategies.read` permission (ADR 0146). Returns `ok`, `saved` (always false), `name`, `base_hash`, `after_hash`, `operations`, `changes`, `checks_before`, `checks_after` and, when asked, `document`; or on failure `code`, `message` and, by code, `currentHash`, `index`, `reason` or `diagnostics`. |
| `SaveSigmaRailStrategy` | Calls `save_document` with source `mcp`. `expectedHash` is required for an existing strategy. Version 3 only. Returns diagnostics instead of refusing an incomplete document. |
| `GetSigmaRailSavedStrategy` | Includes `ir_content_hash` and `last_saved`. |
| `GetSigmaRailStrategyAuthoring` | New query returning `v3_authoring()`: slots, actions, nodes, and fields with types and descriptions. It replaces `GetSigmaRailStrategyPositionFields` for version 3. |

The tool descriptions in the `.graphql` comments explain the workflow: read the strategy and its hash, send edits with that hash, and on `conflict` re-read and retry.

## 6. Studio (PR 3)

All in `packages/webapp/src/sigmaRail/components/strategyV3/`.

### 6.1 State

`V3StrategyPanel` keeps `base` (the last server document and its hash) and `doc` (local edits). `dirty` means `doc` differs from `base`.

### 6.2 Save

Studio sends the whole document with `expected_hash: base.hash`. On success `base` becomes the saved document. Saving is allowed while diagnostics exist. The header shows "Saved · not runnable: N problems" or "Saved · runnable". The `-vN` notice is removed.

### 6.3 Seeing other saves

Studio polls `/head` every 5 s. When the hash differs from `base.hash`, it fetches the document and then:
- **Not dirty:** replace `base` and `doc` with theirs, and show "Updated by <agent or user> at <time>".
- **Dirty:** `mergeDocuments(base, doc, theirs)` (section 6.4).
  - With no conflicts, `doc` becomes the merge result and `base` becomes theirs, so only your unsaved changes remain marked dirty.
  - With conflicts, a panel lists each conflicting item with **Keep mine** and **Take theirs**. Saving is disabled until every conflict is resolved.
- Items changed by the other side are highlighted until the next save.

A save that returns `conflict` runs the same flow.

### 6.4 Merge rules (`v3Merge.ts`)

For each item key in the union of the three documents:

| Base → mine | Base → theirs | Result |
|---|---|---|
| unchanged | any | theirs |
| changed | unchanged | mine |
| changed | changed to the same value | that value |
| changed | changed differently | conflict |
| edited | deleted | conflict |
| deleted | edited | conflict |

Rule order (`<slot>.order`) is not a conflict. If only one side reordered, that order wins. If both did, theirs wins, and rules only you added are appended at the end. Rules deleted on either side are dropped from the order. The merged document is rebuilt from its items in canonical slot order.

### 6.5 Editor changes

- Each rule card shows its description (from `rules`) and the diagnostics carrying its `rule_id`.
- Each rule card has controls for `priority` (number) and `once` (none, symbol, position, strategy).
- The field picker shows each field's description and basis, and offers only fields of the expected type (boolean or number).

Notes from the implementation:
- The `priority` and `once` options come from the authoring metadata, which lists `Rule`'s own fields under `rule`, so Studio defines neither.
- A document saved without a Universe query (a blank document from SigmaRail MCP) opens with a **Start query** control.
- Diagnostics are matched to rule cards by rule ID (`alpha.rules[id=a1]`), never by position.
- Every expression control carries `data-path`, its document path, so the end-to-end tests can build any example through the editor.

## 7. Tests

The [example strategies](reference/example-strategies.md) are the shared fixtures for every tier. SPY buy-and-hold stays as the smallest case. Each tier names its CI job; section 7.5 lists the CI changes needed first, because two of these suites don't run in CI today.

### 7.1 Unit (CI job `unit`, pytest; `webapp`, jest)

- **Examples:**
  - every file in `examples/v3/` has zero diagnostics;
  - `describe_rules` output matches a checked-in snapshot;
  - `items()` matches its fixture.
- **Rebuild from blank:** for each example, a checked-in list of operations (`tests/fixtures/editing/build-<id>.json`) applied to a blank document produces exactly the example. This proves the operations can express every part of a real strategy.
- **Operations:**
  - each operation, including every failure in the section 3.4 table;
  - `apply` is all or nothing;
  - `touched` equals the changed item keys.
- **Diagnostics:**
  - a blank document returns every empty-slot and allocation problem;
  - model errors carry rule-ID paths and `rule_id`;
  - removing one action from an example yields exactly one diagnostic at that rule;
  - mixing price bases (raw `closeunadj` against split-adjusted `sma50d`) is reported.
- **Outline:** duplicate rule IDs, bad IDs and a missing slot are refused.
- **Merge** (jest, from `tests/fixtures/editing/merge-*.json`, generated from the examples):
  - edits to different rules merge;
  - edits to the same rule conflict;
  - edit against delete conflicts;
  - reorders on both sides, and parameter edits on both sides.
  - The TypeScript `items` matches the Python fixtures.
- **Editor:**
  - every example loads into the editor and saves back unchanged;
  - priority and `once` controls, rule descriptions, and fields filtered by type.
- **Runtime** (no LEAN, `StrategyRuntime` on synthetic sessions): each example has a short scenario with expected decisions per session, written like the existing reference documents:
  - `trend-template-breakout`: entry size from risk, stop set, stop moved to breakeven at 2R once, a third sold at 3R once, a full exit below the 50-day average, and a 10-session cooldown that the Portfolio entry rule reads, so the symbol isn't bought back.
  - `pullback-in-uptrend`: a time exit after `hold_days`, and an exit on recovery.
  - `liquid-rs-leaders`: a buy at one rating and a sale at a lower one, an exit when the name leaves the universe, a holding kept when its data is missing, and allocation capped at `max_names`.
  - `etf-momentum-rotation`: rotation, going to cash, and a holding kept when its data is missing.

### 7.2 Integration (CI job `backend`, new; job `integration`, ClickHouse)

- **Backend API** (Django test client with Postgres and Redis):
  - creating a strategy without a hash works; saving an existing one without a hash or with a stale hash gives 409 with `current_hash`;
  - two concurrent saves: the second gets 409, using two connections and the row lock;
  - no `-vN` copy appears;
  - each save writes one revision with the right source; saving an unchanged document writes none;
  - an incomplete example saves with diagnostics and `runnable: false`;
  - edits: success, conflict, and `invalid_edit` with the failing index, leaving the stored document unchanged;
  - admission: backtests and optimizations of a non-runnable strategy are refused before any record is created; a deployment uses the approval run's copy after the strategy has been edited;
  - migration `0012` backfills one `import` revision per version 3 strategy.
- **GraphQL / MCP:**
  - `sigmarailEditStrategy` and `sigmarailSaveStrategy` record source `mcp`;
  - a client header can't change the source;
  - a tenant can't edit another tenant's strategy;
  - `GetSigmaRailStrategyAuthoring` matches `v3_authoring()`;
  - the allowlist contains the new mutation.
- **ClickHouse** (`--sigmarail-clickhouse`, synthetic test database): each example's universe query compiles and runs for one date without errors.

### 7.3 LEAN (CI job `lean-smoke`)

- `trend-template-breakout` runs a backtest in the test ClickHouse alongside SPY (`tests/test_v3_lean_trend_breakout.py`). The test checks that it finishes, places entries, triggers at least one stop or partial exit, and that its decision trace matches the runtime scenario in 7.1.
  - Like the SPY reference, it seeds a database of its own with the runtime scenario's sessions, and the Universe rows travel in the run package's capture. LEAN therefore sees exactly the scenario's data.
  - It compares LEAN's orders and matched Risk rules, session by session, with `StrategyRuntime` on the same data.
- The other examples are added once the test database has fitting symbols.

### 7.4 End to end (CI job `e2e`, new; Playwright in `packages/webapp`)

The tests run against the Docker stack built from the PR, with the synthetic ClickHouse test database. The stack's Postgres is temporary; each scenario works on strategies with IDs of its own, so no scenario sees another's saves. The schema 2 strategy for scenario 5 is seeded by `packages/backend/scripts/e2e/seed_user.py`, since the API no longer saves schema 2 documents.

1. **Build in Studio:** create a new strategy, build `pullback-in-uptrend` through the editor, and see the problem count fall to "runnable". Save, reload, and confirm the document equals the example.
2. **Incomplete save:** save a strategy missing its Execution rule. It saves as "not runnable", and starting a backtest is refused with the diagnostic.
3. **Agent and person together:** open `liquid-rs-leaders`, change a Portfolio rule without saving, and apply an agent edit to an Alpha rule through the GraphQL mutation behind `EditSigmaRailStrategy`. Studio merges both, highlights the agent's change, and saving keeps both.
4. **Conflict:** as in 3, but both sides edit the same rule. The conflict panel appears; choose **Keep mine**, save, and confirm the agent's edit is replaced and recorded.
5. **Legacy:** a schema 2 strategy opens read-only.
6. **Run:** run `trend-template-breakout` as a backtest from Studio, and check that the job completes and its report lists trades.
   - The test queues the run from **New backtest** (July–September 2022, when the synthetic database has breakouts), waits for the job, and reads the report through the query behind `GetSigmaRailBacktestReport`. The report must list the run's orders, and Studio's queue must show the job as done.
   - Studio's run list must name the run's strategy, and selecting the run opens its report with the same order count. The run list reads completed runs from `strategy_runs` and everything else from the backend's PostgreSQL, so it needs neither `strategy_algorithm_specs` nor `backtest_jobs`, production-only ClickHouse tables that no source file defines.

### 7.5 CI changes (done first, in PR 0)

- **`webapp`:** add `pnpm --filter webapp test`. Jest doesn't run in CI today.
- **`backend`** (new): Postgres 16 and Redis 7 service containers, then `pytest packages/backend`. The backend's tests don't run in CI today.
- **`e2e`** (new):
  - runs on a GitHub-hosted Ubuntu runner: the stack (`deploy/compose.e2e.yml`) needs no LEAN, and the workstation's Docker is shared with the live stack and `lean-smoke`;
  - builds and starts the stack, seeds the synthetic ClickHouse database, runs Playwright, and uploads traces when it fails (`scripts/e2e-local.sh` runs the same steps locally);
  - runs when `packages/webapp`, `packages/backend`, `packages/sigmarail-spec` or `src/sigmarail_lab` change.
- **`e2e-lean`** (PR 4): scenario 6 on the self-hosted workstation, which has the LEAN image.
  - `scripts/e2e-local.sh --lean` adds the stack's backtest worker (Compose profile `lean`) and runs only the tests tagged `@lean`. Without `--lean` those tests are skipped.
  - LEAN's containers join the stack's network and read the e2e ClickHouse.
  - It runs when the `e2e` or `lean` areas change.
- **`ci-ok`** requires `backend`, and `e2e` and `e2e-lean` when they ran.

## 8. Delivery

| PR | Contents | Depends on |
|---|---|---|
| 0 | CI: jest in `webapp`; new `backend` and `e2e` jobs (7.5). Example strategy files with zero-diagnostic tests and runtime scenarios (7.1). | — |
| 1 | Spec: outline check, `diagnose`, `describe_rules`, items, operations, rebuild-from-blank and merge fixtures. Regenerate artifacts and check whether the LEAN vendor subset changes. | 0 |
| 2 | Backend and MCP: migration `0012`, `strategy_store`, REST, admission, MCP tools and allowlist, integration tests | 1 |
| 3 | Studio: save and merge flow, editor changes, jest tests, e2e scenarios 1–5 | 2 |
| 4 | LEAN: `trend-template-breakout` in `lean-smoke`, e2e scenario 6 | 0, 3 |

Deploying PR 2 runs migration `0012` on the workstation's Postgres. The rebuild and restart follow `docs/PRIMARY_DOCKER_RUNTIME.md`.

## 9. Not in scope

Named version labels; a history and undo screen; live push updates; recipes; removing the schema 2 endpoints and tools (ADR 0025).
