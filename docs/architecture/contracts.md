# SigmaRail contract map

- **Status:** Accepted ([ADR 0066](../adr/0066-contract-changes-and-principles.md))
- **Describes:** `main` at `a0e220e`, 2026-12-05

This is the current contract: each surface other code, documents or agents depend on, where its source of truth lives, the records that govern it, and how it may change. The source of truth wins over any document, this one included. Principles are in [principles.md](principles.md). Whether each record is built is in the **Built** column of the [ADR index](../adr/README.md).

## Change rules (ADR 0066)

- **Add** to a surface: an accepted record whose Need is on the `mvp-path` toward #33 M3, the current target ([0063](../adr/0063-scope-gate.md)).
- **Remove, rename or redefine** an existing part of a surface: the owner's yes, quoted with its link in the record. Redefining means an existing field, node, operation or column changes meaning, for example [0042](../adr/0042-unpriced-symbols.md) moving an unpriced holding from a runtime skip to the author's rule.
- **Carry out a removal an accepted record already decided** (for example [0038](../adr/0038-v3-validate-in-mcp.md)'s schema 2 tools): no further approval.
- A build never reopens an accepted record. It stops and reports.

## Surfaces

| Surface | Source of truth | Records |
|---|---|---|
| Strategy document version 3: top-level fields, params, schedule, regime block | `packages/sigmarail-spec/src/sigmarail_spec/document.py` | [0009](../adr/0009-strategy-document-v3.md), [0025](../adr/0025-v3-only.md), [0033](../adr/0033-market-regime-and-drawdown-pause.md), [0102](../adr/0102-parameter-unit.md) |
| The five slots and what no match means | `sigmarail_spec/rules/slots.py`, `document.py` | [0006](../adr/0006-slot-no-match.md), [0009](../adr/0009-strategy-document-v3.md); [0081](../adr/0081-slot-fixed-behaviours.md) rule 2 (what each slot does on its own); [0090](../adr/0090-slot-profile.md) (slot profile, `slot_profiles.py`; replaces the served `fixed` list); [0094](../adr/0094-portfolio-first-target-wins.md) (Portfolio first target wins) |
| Rules, actions and effects | `sigmarail_spec/rules/` | [0005](../adr/0005-rules-return-effects.md), [0040](../adr/0040-named-setups.md); [0072](../adr/0072-execution-covers-every-side.md), [0093](../adr/0093-position-mark.md), [0094](../adr/0094-portfolio-first-target-wins.md) |
| Expression nodes and evaluation | `sigmarail_spec/expr.py`, `lang/nodes.py`, `evaluate.py`, `authoring_v3.py` (`nodes`) | [0003](../adr/0003-three-valued-logic.md), [0004](../adr/0004-one-expression-grammar.md), [0034](../adr/0034-factor-sizing-and-rank.md), [0043](../adr/0043-as-raw-conversion.md); [0088](../adr/0088-expression-node-text.md) (node text) |
| Universe queries and history nodes | `sigmarail_spec/universe_query.py`; SQL lowering in `src/sigmarail/` | [0010](../adr/0010-sql-lowering-with-sqlglot.md), [0018](../adr/0018-sql-lowering-location.md), [0039](../adr/0039-history-functions.md), [0041](../adr/0041-holding-ranks.md), [0049](../adr/0049-raw-history-inputs.md); [0071](../adr/0071-screener-source-reads-sibling-tables.md) |
| Rule namespaces and state fields (`pos`, `cand`, `acct`, `order`, `mkt`, `regime`, `grp`) | Spec field catalogs, `document.py` | [0012](../adr/0012-strategy-state.md), [0042](../adr/0042-unpriced-symbols.md), [0044](../adr/0044-pyramid-fields.md), [0045](../adr/0045-group-limits.md), [0050](../adr/0050-order-side.md), [0058](../adr/0058-entry-values.md), [0075](../adr/0075-insight-age.md), [0091](../adr/0091-account-risk-and-results-facts.md); [0092](../adr/0092-position-trade-history-facts.md), [0093](../adr/0093-position-mark.md); [0082](../adr/0082-field-and-action-text.md) (field text) |
| Portfolio allocation | `document.py` (`Allocation`, `GroupLimit`) | [0013](../adr/0013-portfolio-allocation.md), [0034](../adr/0034-factor-sizing-and-rank.md), [0045](../adr/0045-group-limits.md); [0073](../adr/0073-max-weight-overflow.md); [0095](../adr/0095-allocation-limits-read-market.md) (supersedes the proposed 0076), [0077](../adr/0077-allocation-tie-break.md) |
| Timing, price basis, stops and order types | Spec, `src/sigmarail_lab/` runtime | [0015](../adr/0015-timing-price-basis-stops.md), [0028](../adr/0028-resting-session-orders.md), [0042](../adr/0042-unpriced-symbols.md), [0043](../adr/0043-as-raw-conversion.md); [0087](../adr/0087-limit-fills-capped-at-the-limit.md); [0101](../adr/0101-decision-timeline.md) |
| Run settings, costs and input capture | `sigmarail_spec/run_costs.py`, `src/sigmarail/v3_capture.py` | [0007](../adr/0007-explicit-run-settings.md), [0014](../adr/0014-run-input-capture.md), [0046](../adr/0046-cost-expressions.md); [0087](../adr/0087-limit-fills-capped-at-the-limit.md) (limit fills capped); [0099](../adr/0099-live-session-inputs.md) (live session inputs, live run spec) |
| Run report metrics (`total_return`, `max_drawdown`, win rates) | `src/sigmarail_lab/models/strategy_runs.py`, `src/sigmarail/features/backtest_report.py` (`RATE_DEFINITIONS`) | [0089](../adr/0089-report-metrics.md) |
| Strategy saving, editing and run admission | `sigmarail_spec/edits.py`, `apps/sigmarail_bridge/strategy_store.py` | [0026](../adr/0026-shared-strategy-editing.md), [0027](../adr/0027-save-incomplete-run-valid.md), [0036](../adr/0036-risk-sign-off.md), [0037](../adr/0037-validator-gate.md); [0086](../adr/0086-coverage-requirements-served.md) |
| GraphQL operations and SigmaRail MCP tools | `apps/sigmarail_bridge/graphql.py`, `packages/mcp-server/operations/` | [0019](../adr/0019-retire-vera-mcp.md), [0029](../adr/0029-application-boundaries.md), [0038](../adr/0038-v3-validate-in-mcp.md), [0061](../adr/0061-run-facts-and-tab-readers.md); [0074](../adr/0074-serve-v3-examples.md), [0083](../adr/0083-served-glossary.md), [0084](../adr/0084-orders-name-their-rules.md); [0069](../adr/0069-stock-summary-reader.md) proposed; [0100](../adr/0100-paper-deployment-hosting.md) (paper deployments); [0101](../adr/0101-decision-timeline.md); [0103](../adr/0103-served-deployment-states-and-checks.md) (served deployment states and promotion checks); [0104](../adr/0104-query-preview.md) (version 3 query preview) |
| ClickHouse tables and transforms | `src/sigmarail/schema.py`, `src/sigmarail/sql/` | [0002](../adr/0002-sql-first-metrics.md), [0024](../adr/0024-price-history-renames.md), [0031](../adr/0031-ticker-scoped-refresh.md), [0032](../adr/0032-refresh-from-action-date.md), [0068](../adr/0068-lineage-fingerprints.md), [0051](../adr/0051-stored-screen-membership.md)–[0053](../adr/0053-bucket-aggregation.md), [0070](../adr/0070-cap-weight-screen-return.md) (proposed), [0059](../adr/0059-technical-fact-tables.md), [0060](../adr/0060-folds-and-confirmed-facts.md); [0105](../adr/0105-fundamentals-on-their-filing-date.md) (fundamentals tables keyed on the filing date); [0106](../adr/0106-fundamental-ratings-read-point-in-time-inputs.md) (`screener_ratings` inputs) |
| Screener and catalog fields | `src/sigmarail/universe.py`, Spec field registry | [0016](../adr/0016-security-type-universe.md), [0017](../adr/0017-rs-rating-pool.md), [0020](../adr/0020-membership-floors.md), [0021](../adr/0021-source-field-names.md), [0022](../adr/0022-structure-bands-and-extension.md), [0023](../adr/0023-breadth-by-universe.md), [0047](../adr/0047-pit-classification.md), [0057](../adr/0057-stored-ema50d.md); [0071](../adr/0071-screener-source-reads-sibling-tables.md); [0105](../adr/0105-fundamentals-on-their-filing-date.md) (fundamentals on their filing date); [0106](../adr/0106-fundamental-ratings-read-point-in-time-inputs.md) (ratings' inputs) |
| Version 1 scope | — | [0011](../adr/0011-version-1-scope.md); [0056](../adr/0056-v1-scope-intraday-timing-and-snaptrade.md) proposed |

## Generated and copied files (#928)

Every file that is generated from another, or copied from it, has a CI check that fails when it drifts, or a reason it needs none. A new generated or copied file is added here with its check, in the same pull request.

| File | Made from | Check |
|---|---|---|
| `packages/sigmarail-spec/src/sigmarail_spec/data/**` (field and expression catalogs, slot and authoring documents, MCP index, capability and glossary copies) | Spec sources, `glossary.json`, SigmaRail SQL and lineage | `build.py --check` (CI `spec` job) |
| `packages/sigmarail-spec/spec/sources.lock.json` | hashes of the paths in `SOURCES` | `build.py --check` |
| `trading_lab/sigmarail_spec/**` | the Spec runtime subset | `sync_lean_vendor.py --destination trading_lab/sigmarail_spec` (CI `spec` job) |
| `packages/sigmarail-spec/tests/fixtures/editing/**` | `tools/editing_fixtures.py` | `test_edits.py` (stale or missing fixture fails) |
| `packages/webapp-libs/webapp-api-client/graphql/schema/api.graphql` (also bundled into the MCP image) | the backend's GraphQL schema | `test_mcp_schema.py` (backend job, #911) |
| `packages/webapp-libs/webapp-api-client/src/graphql/__generated/**` | `api.graphql` and the webapp's operations | regenerate and `git status` (CI `webapp` job, ce90428e) |
| `spec/lineage-manifest.json`, `spec/module-manifest.json` and their `src/sigmarail/spec/` copies | `tools/generate_lineage_manifest.py` over `src/sigmarail/sql/schema` | "Lineage and module manifests match the SQL schema" (CI unit job, 4d08a967): regenerate, then `git diff --exit-code`. `test_core_lineage.py` also checks that the two lineage copies are equal. |
| `src/sigmarail/sql/extensions/<module>/contract.json` | `tools/generate_extension_contracts.py` over each module's `manifest.json` and SQL | "Extension contracts match their SQL manifests" (CI unit job, 4d08a967): `--check` |
| `packages/backend/apps/sigmarail_bridge/migrations/**` | the bridge's Django models | `test_migrations_match_models.py` (`makemigrations --check`) |
| `pnpm-lock.yaml`, `packages/backend/uv.lock` | package manifests | `pnpm install --frozen-lockfile`, `uv sync --frozen` |
| `packages/mcp-server/mutation-allowlist.txt` | written by hand, checked against the operations | `test_mcp_tool_list.py`, `test_evidence.py` |
| LEAN image pin in `deploy/compose.primary.yml` | a deliberate choice of `SigmaRail/Lean` image | None needed: the pin is chosen, not derived ([working-rules.md](working-rules.md), "Production and LEAN"). |
| Storybook mockup pages | `packages/webapp` stories | None needed: built by `mockups-pages.yml` and not committed. |

## Known gaps between records and code

Accepted decisions the code does not yet follow. Each is an issue for the Lead's queue, not a reason to redesign.

| Record | Gap | Issue |
|---|---|---|
| [0025](../adr/0025-v3-only.md), [0038](../adr/0038-v3-validate-in-mcp.md) | The schema 2 MCP tools and `sigmarail_spec/strategy/` pipeline code are still served; there is no version 3 validate tool. The MCP's own instructions still point agents to the pipeline and portfolio schemas. | [#123](https://github.com/SigmaRail/sigmarail/issues/123) |
| [0036](../adr/0036-risk-sign-off.md), [0037](../adr/0037-validator-gate.md) | Built (#904): the sign-off, Validator decision and override tables, each run's evidence status fixed at admission, the promotion gate reading them (amended by 0d6f6f65: paper needs the Validator's standing `accept` on the run's exact hash or an owner override of its rejection, and a rejection stands over a later `accept`, per 0037 as amended 2026-12-11), and the MCP's record and read tools. The owner's override is a GraphQL mutation with no Apollo operation (0037 rule 4). Not built: the override as a Studio action, and Studio showing a version's sign-offs, decisions and overrides (0037). | [#934](https://github.com/SigmaRail/sigmarail/issues/934) |
| [0061](../adr/0061-run-facts-and-tab-readers.md) | Rule 1 is built (#327). Rule 4's `runFacts` reads the session record (#329) without the capture row join of rule 2, which 0064 defers (the capture is kept only in the run's LEAN project), and Studio's view does not use it yet (#330). Rule 6 is not built. | [#330](https://github.com/SigmaRail/sigmarail/issues/330), [#331](https://github.com/SigmaRail/sigmarail/issues/331) |
| [0022](../adr/0022-structure-bands-and-extension.md), [0023](../adr/0023-breadth-by-universe.md) | Partly built: `ema21d` is computed in code (#337), production fill pending; the bands, extension metrics and per-universe breadth are not. | [#77](https://github.com/SigmaRail/sigmarail/issues/77) |
| [0058](../adr/0058-entry-values.md) | Not built. | [#271](https://github.com/SigmaRail/sigmarail/issues/271) |
| [0017](../adr/0017-rs-rating-pool.md) | `rs_rating` is still one percentile over stocks and funds together (`49-schema-relative_strength_ranks.sql`); the per-pool ranking is not built, and `pool` is only on `relative_strength_base`. | none yet |
| [0045](../adr/0045-group-limits.md) | Studio has no allocation editor for group limits. | [#230](https://github.com/SigmaRail/sigmarail/issues/230) |
| [0099](../adr/0099-live-session-inputs.md), [0100](../adr/0100-paper-deployment-hosting.md) | Being built. Built: the deployment record's requested action, runner status, container name and heartbeat, the `sigmarailRequestDeployment` mutation (a start passes the version 3 promotion gate), and version 3 no longer writing ClickHouse `live_deployments`. Not yet: the per-date producer, the live run spec, the harness's live read, the open-ended session record and its run-facts reader, the `paper-runner` service, and the MCP operation. | [#883](https://github.com/SigmaRail/sigmarail/issues/883) |
