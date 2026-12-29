# SigmaRail system architecture

- **Status:** Accepted, 2026-11-30, #92 ([ADR 0029](../adr/0029-application-boundaries.md))
- **Describes:** `main` at `3312aff`, 2026-11-30, and the target it moves to; §1 and §3's paper path updated to `main` at `6dbc785`, 2026-12-10 (#932)

This document covers the application: which components exist, what each owns, and how a request moves through them. Strategy semantics are in [strategy-expression-architecture.md](strategy-expression-architecture.md); saving and editing are in [strategy-editing.md](strategy-editing.md).

## 1. What runs

One host runs the Compose stack in `deploy/compose.primary.yml`, built from the primary checkout. ClickHouse runs on a separate machine, and containers reach it at the address `SIGMARAIL_CLICKHOUSE_ADDR` gives (the compose file's header lists the routes).

| Service | Built from | Role |
|---|---|---|
| `backend` | `packages/backend` (AppTension Django) | Application service: GraphQL, REST, auth, tenants, strategy storage, run admission |
| `db` | Postgres 16 | Application records: users, tenants, strategies and revisions, run, optimizer and deployment references |
| `redis` | Redis 7 | Backend cache and channels |
| `mcp-server` | `packages/mcp-server` (Apollo MCP) | MCP tools, one GraphQL operation file each |
| `mcp-gateway` | `packages/mcp-gateway` | Public `/sigmarail/mcp` endpoint with OAuth through the Tailscale identity provider ([0019](../adr/0019-retire-vera-mcp.md)) |
| `backtest-worker` | `packages/backtest-worker` | Claims run jobs, builds run packages, starts LEAN containers |
| `paper-runner` | the `backtest-worker` image (Compose profile `paper`) | Starts, supervises and stops paper deployments, one LEAN live container each, and runs their nightly capture ([0100](../adr/0100-paper-deployment-hosting.md), [0099](../adr/0099-live-session-inputs.md)) |
| `linked-accounts` | the `backend` image (Compose profile `linked-accounts`, off by default) | Reads linked brokerage accounts each evening and morning into Postgres ([0160](../adr/0160-linked-brokerage-accounts.md)) |
| `data-updater` | `deploy/data-updater.Dockerfile` | The nightly container: scheduled Sharadar load, transforms and populate into ClickHouse, always built from `main` |
| `data-dev` | the `data-updater` image (Compose profile `data-dev`) | The Lead's development container: no scheduler, the work folder's data code mounted, run by hand against staging ([0133](../adr/0133-work-folder-staging-channel.md)) |
| LEAN | `ghcr.io/sigmarail/lean/lean-clickhouse:<sha12>` | Started per run by the worker, and per paper deployment by `paper-runner` (`sigmarail-live-<id8>`, labelled `org.sigmarail.purpose=live`); reads prices from ClickHouse |

Studio (`packages/webapp`, SigmaRail screens in `src/sigmaRail`) is the Compose service `frontend-dev`: a Vite dev server that mounts the work folder read-only and serves it on port 4300 against the staging backend, with Storybook on 5002 ([0085](../adr/0085-standing-team-and-live-review.md)).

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
2. The worker claims the job and builds the capture from ClickHouse (`sigmarail.v3_capture`) and the run package (`sigmarail_lab.v3.run_package`, [0014](../adr/0014-run-input-capture.md)), and writes the captured rows as one file per date ([0159](../adr/0159-a-backtest-reads-one-file-per-date.md)).
3. The worker stages a LEAN project with the package and starts the LEAN container. The algorithm verifies the package hashes, reads members from the capture and prices from ClickHouse, and writes results.
4. The worker stores results and artifacts in ClickHouse; the backend serves them to MCP and the UI.

**Paper.** Same algorithm and package format; the data source, clock and broker differ ([strategy-expression-architecture.md §4.11](strategy-expression-architecture.md)).

1. A person requests a start in Studio (Deploy). The promotion gate checks the approval run, and the request is recorded on the deployment in Postgres ([0100](../adr/0100-paper-deployment-hosting.md) rules 1 and 6).
2. `paper-runner` acts on the request and starts the deployment's LEAN live container with LEAN's own paper broker and the cash the person stated ([0150](../adr/0150-always-on-paper-container.md) rule 2). It needs no broker account. The container's one key is the data updater's Alpaca key, for prices, in its own mode-600 file. The host clock is checked against a time server (`SIGMARAIL_PAPER_TIME_SERVER`).
3. After each daily load, the runner writes the date's capture file for each deployment, and the algorithm decides from it alone ([0099](../adr/0099-live-session-inputs.md)).
4. The algorithm writes its session record after every decision and fill. The Monitor reads the runner's status and `runFacts` reads the sessions ([0061](../adr/0061-run-facts-and-tab-readers.md)).

Live trading with real money isn't built and has no record yet. How backtest, paper and live line up session by session is [0101](../adr/0101-decision-timeline.md).

Because LEAN reads only its package and price data, a run package file is enough to test the algorithm (`scripts/lean-smoke-local.sh`), without the backend.

## 4. Current state against the target

| Area | Today | Target ([0029](../adr/0029-application-boundaries.md)) |
|---|---|---|
| Studio views | `studio/api` and `studio/screens` copied into the backend image; `in_process_api.py` dispatches them through a request shim; `graphql.py` and `views.py` import `screens.*` | Service functions in `sigmarail_bridge`; data logic in `src/sigmarail` |
| Worker | `python -m sigmarail_studio_mcp.backtest_runner.worker` | Worker code in `src/sigmarail_lab` |
| Python MCP | `studio/sigmarail_studio_mcp` (domains, spec resources) | Retired; Spec resources served through GraphQL if still needed |
| Old UI | `studio/frontend` | Retired; `packages/webapp/src/sigmaRail` only |
| Run tables | ClickHouse schema in `studio/screens/sql/schema`, applied by `sigmarail-studio-schema` | Moved with the worker; home chosen when moved |
| Runtime | `v3/` only; the schema 2 runtime, its `ir`, `lean` and one-off `*_ir.py` modules were deleted (#1007) | Done ([0025](../adr/0025-v3-only.md)) |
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
