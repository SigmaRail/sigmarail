# SigmaRail system architecture

- **Status:** Accepted, 2026-11-30, #92 ([ADR 0029](../adr/0029-application-boundaries.md))
- **Describes:** `main` at `3312aff`, 2026-11-30, and the target it moves to

This document covers the application: which components exist, what each owns, and how a request moves through them. Strategy semantics are in [strategy-expression-architecture.md](strategy-expression-architecture.md); saving and editing are in [strategy-editing.md](strategy-editing.md).

## 1. What runs

One host runs the Compose stack in `deploy/compose.primary.yml`, built from the primary checkout. ClickHouse runs natively on the host, and containers reach it at `host.docker.internal`.

| Service | Built from | Role |
|---|---|---|
| `backend` | `packages/backend` (AppTension Django) | Application service: GraphQL, REST, auth, tenants, strategy storage, run admission |
| `db` | Postgres 16 | Application records: users, tenants, strategies and revisions, run, optimizer and deployment references |
| `redis` | Redis 7 | Backend cache and channels |
| `mcp-server` | `packages/mcp-server` (Apollo MCP) | MCP tools, one GraphQL operation file each |
| `mcp-gateway` | `packages/mcp-gateway` | Public `/sigmarail/mcp` endpoint with OAuth through the Tailscale identity provider ([0019](../adr/0019-retire-vera-mcp.md)) |
| `frontend` | `packages/webapp` | AppTension web app; SigmaRail screens in `src/sigmaRail` |
| `backtest-worker` | `packages/backtest-worker` | Claims run jobs, builds run packages, starts LEAN containers |
| `data-updater` | `deploy/data-updater.Dockerfile` | Scheduled Sharadar load, transforms and populate into ClickHouse |
| LEAN | `ghcr.io/sigmarail/lean/lean-clickhouse:<sha12>` | Started per run by the worker; reads prices from ClickHouse |

ClickHouse holds market data, derived metrics, and run results and artifacts (`strategy_runs`, `strategy_run_artifacts`). Postgres holds what people and agents author.

## 2. Layers and owners

Each layer depends only on the layers above it.

| Layer | Home | Owns | Must not |
|---|---|---|---|
| Contract | `packages/sigmarail-spec` | Schemas, expression and strategy ASTs, compiler, diagnostics, edit operations | do I/O |
| Data library | `src/sigmarail` | ClickHouse schema, load and populate, transforms, query and screen execution, run capture | know about Django, users or runs' storage |
| Runtime library | `src/sigmarail_lab` | Run packages, the v3 LEAN algorithm, the worker's job logic | call the backend from inside LEAN |
| Application service | `packages/backend/apps/sigmarail_bridge` | Strategy storage and revisions, admission, run jobs, tenancy and auth (AppTension) | duplicate Spec semantics |
| Adapters | GraphQL in the backend; Apollo MCP; `packages/webapp` | Translating requests to service calls | hold validation, storage or run logic |

The rule that keeps people and agents in step ([0026](../adr/0026-shared-strategy-editing.md)): **every operation is one service function, reached through GraphQL by both MCP and the web UI.** A new MCP tool is added as a service function, then a GraphQL field, then an Apollo operation file.

## 3. Main flows

**Author and save.** Studio or an MCP client sends a GraphQL mutation → `strategy_store.save_document` or `edit_document` checks the outline with Spec, stores the strategy and a revision in Postgres, and returns diagnostics ([strategy-editing.md §4](strategy-editing.md)).

**Research.** Screen and query tools → GraphQL → `src/sigmarail.query` and the universe and screen functions → ClickHouse, read-only.

**Backtest.**

1. Submit → admission refuses a strategy with diagnostics ([0027](../adr/0027-save-incomplete-run-valid.md)) and records a job with the strategy snapshot.
2. The worker claims the job and builds the capture from ClickHouse (`sigmarail.v3_capture`) and the run package (`sigmarail_lab.v3.run_package`, [0014](../adr/0014-run-input-capture.md)).
3. The worker stages a LEAN project with the package and starts the LEAN container. The algorithm verifies the package hashes, reads members from the capture and prices from ClickHouse, and writes results.
4. The worker stores results and artifacts in ClickHouse; the backend serves them to MCP and the UI.

**Paper and live.** Same algorithm and package format; the data source, clock and broker differ ([strategy-expression-architecture.md §4.11](strategy-expression-architecture.md)). Hosting is decided in its own record at milestone M3.

Because LEAN reads only its package and price data, a run package file is enough to test the algorithm (`scripts/lean-smoke-local.sh`), without the backend.

## 4. Current state against the target

| Area | Today | Target ([0029](../adr/0029-application-boundaries.md)) |
|---|---|---|
| Studio views | `studio/api` and `studio/screens` copied into the backend image; `in_process_api.py` dispatches them through a request shim; `graphql.py` and `views.py` import `screens.*` | Service functions in `sigmarail_bridge`; data logic in `src/sigmarail` |
| Worker | `python -m sigmarail_studio_mcp.backtest_runner.worker` | Worker code in `src/sigmarail_lab` |
| Python MCP | `studio/sigmarail_studio_mcp` (domains, spec resources) | Retired; Spec resources served through GraphQL if still needed |
| Old UI | `studio/frontend` | Retired; `packages/webapp/src/sigmaRail` only |
| Run tables | ClickHouse schema in `studio/screens/sql/schema`, applied by `sigmarail-studio-schema` | Moved with the worker; home chosen when moved |
| Runtime | About 9,900 lines of schema 2 runtime in `src/sigmarail_lab/runtime` and one-off `*_ir.py` scripts beside about 1,700 lines in `v3/` | `v3/` only ([0025](../adr/0025-v3-only.md)) |
| Prices in LEAN | Read from ClickHouse at run time | Captured with the run, as ADR 0014 requires |
| Guidance | `AGENTS.md` and `studio/AGENTS.md` name `studio/` as owner of UI, API and MCP | Follow section 2 |

## 5. Migration order

Each step keeps CI green and the deployed stack working.

1. Stop adding SigmaRail code under `studio/`.
2. For each `screens.*` import in the backend, move the function: Django parts to `sigmarail_bridge`, pure logic to `src/sigmarail`. Schema 2 functions are deleted instead ([0025](../adr/0025-v3-only.md)).
3. Replace `in_process_api.py` routes with service functions, one route group at a time.
4. Move the worker and the v3 runner into `src/sigmarail_lab`; change the worker entrypoint.
5. Remove `studio/sigmarail_studio_mcp`, `studio/frontend` and the `studio/` Django project, then the `./studio` install in CI and the backend Dockerfile copies.
6. Delete the schema 2 runtime (milestone M4 in #33).
