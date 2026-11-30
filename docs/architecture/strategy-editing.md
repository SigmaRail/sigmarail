# Strategy editing: technical design

**Status:** Proposed. Implements [ADR 0026](../adr/0026-shared-strategy-editing.md) and [ADR 0027](../adr/0027-save-incomplete-run-valid.md). Describes `main` at `87c7e6d`.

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
| `portfolio.allocation.<field>` | one allocation field (`order_by`, `max_positions`, `max_weight`, `max_exposure`, `cash_buffer`, `overflow`) |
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
| `set_allocation` | `field`, `value` | sets one allocation field | the field is not listed in section 2 |
| `set_param` | `name`, `value` (a param spec, or `null` to remove) | adds, replaces or removes the param | removing an unknown name |
| `set_def` | `name`, `value` (an expression, or `null` to remove) | adds, replaces or removes the def | removing an unknown name |
| `set_risk_mode` | `mode` (`none` or `rules`), `discard_rules` (bool) | switches the Risk form | switching to `none` while rules exist and `discard_rules` is false |

`edits.apply(document, operations) -> EditResult(document, touched)`:
- It is pure and copies the input.
- `touched` is the set of item keys changed. `add_rule`, `remove_rule` and `move_rule` also touch `<slot>.order`.
- On a failure it raises `EditError(index, code, message)` and nothing is applied.
- Operations don't check expression contents. That is `diagnose`'s job, so an agent may add a rule whose condition it fills in later.

### 3.5 What stays unchanged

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
4. Ownership and shared read-only checks stay as they are today.
5. Compute `content_hash`. If it equals the stored hash, return without writing.
6. Write the strategy row. `mutation_type` is `init` when created and `edit` after that. There is no `-vN` copy, and `force_new_version` is removed.
7. Write a `StrategyRevision`.
8. Return `{ir_id, ir_content_hash, diagnostics, runnable, rules}`, where `rules` comes from `describe_rules`.

`edit_document(workspace, user, ir_id, expected_hash, operations, source)`:
1. Lock the row and check the hash, as in step 3.
2. Run `apply`. An `EditError` gives `invalid_edit` (400) with the failing index.
3. Save through steps 5–8 above, with the operations recorded.
4. Return the same result plus `touched`.

### 4.3 REST

| Endpoint | Change |
|---|---|
| `POST /api/backtests/specs` | Calls `save_document` with source `studio`, or `api` when the request isn't from a browser session. Returns diagnostics. Problems beyond the outline no longer refuse the save. |
| `POST /api/backtests/specs/<ir_id>/edit` | New. Body `{expected_hash, operations}`. Calls `edit_document` with source `api`. |
| `GET /api/backtests/specs/<ir_id>` and `/head` | Add `last_saved` with `source`, `user` and `at`, taken from the latest revision. |
| `POST /api/strategy/v3/validate` | Returns `diagnose` and `describe_rules`. |
| `POST /api/backtests/specs/<ir_id>/pipeline-ops` | Unchanged here. Removed with schema 2 (ADR 0025). |

### 4.4 Admission

- **Backtests:** unchanged. A version 3 document with any diagnostic is refused before a job record exists.
- **Optimization:** before forwarding `POST backtests/optimize`, apply the same check to the base strategy. Store `strategy_snapshot` on the optimizer record.
- **Deployment:**
  - A deployment needs an approval run.
  - It deploys that run's `strategy_snapshot` and stores the snapshot and hash on the deployment record.
  - The check that the run's hash equals the strategy's *current* hash is removed, because the document may have changed since the run.
  - Remote deployment starts stay disabled, as they are today.

## 5. MCP (PR 2)

| Tool | Change |
|---|---|
| `EditSigmaRailStrategy` | New mutation `sigmarailEditStrategy(tenantId, irId, expectedHash!, operations: GenericScalar!)`. Calls `edit_document` with source `mcp`. Added to `mutation-allowlist.txt`. Returns `ok`, `irContentHash`, `touched`, `diagnostics`, `runnable`, `rules`, or on failure `code`, `message` and `currentHash`. |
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

## 7. Tests

- **Spec:**
  - each operation, including every failure in the section 3.4 table;
  - `apply` is all or nothing;
  - `touched` matches the item keys;
  - `diagnose` on a blank document returns every empty-slot and allocation problem, and the model errors give located, ID-based paths;
  - `check_outline` catches duplicate rule IDs.
- **Fixtures:** `packages/sigmarail-spec/tests/fixtures/editing/*.json` holds documents with their expected item maps, and merge cases (base, mine, theirs, expected result and conflicts). Pytest checks `items` against them. Jest checks the TypeScript `items` and `mergeDocuments`.
- **Backend:**
  - save without a hash or with a stale hash gives 409;
  - two concurrent saves: the second gets 409;
  - no `-vN` copy appears;
  - each save writes a revision with the right source;
  - an incomplete document saves with diagnostics, and its backtest is refused;
  - edit success, conflict, and `invalid_edit`;
  - optimization admission;
  - deployment uses the approval run's copy.
- **Studio:** merge fixtures in jest. In a browser on the running stack: an agent edit through MCP appears while the editor is clean, and merges with an unsaved edit to a different rule.

## 8. Delivery

| PR | Contents | Depends on |
|---|---|---|
| 1 | Spec: outline check, `diagnose`, `describe_rules`, items, operations, fixtures. Regenerate artifacts and check whether the LEAN vendor subset changes. | — |
| 2 | Backend and MCP: migration `0012`, `strategy_store`, REST, admission, MCP tools and allowlist | 1 |
| 3 | Studio: save and merge flow, editor changes | 2 |

Deploying PR 2 runs migration `0012` on the workstation's Postgres. The rebuild and restart follow `docs/PRIMARY_DOCKER_RUNTIME.md`.

## 9. Not in scope

Named version labels; a history and undo screen; live push updates; recipes; removing the schema 2 endpoints and tools (ADR 0025).
