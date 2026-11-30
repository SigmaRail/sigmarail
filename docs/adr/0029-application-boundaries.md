# 0029. One application service, one MCP, one library per layer

- **Status:** Accepted (2026-11-30, #92)
- **Date:** 2026-11-30
- **Context doc:** [system-architecture.md](../architecture/system-architecture.md), sections 2 and 4

## Decision

| Layer | Single owner | Retired |
|---|---|---|
| Application service | The AppTension backend `packages/backend`; SigmaRail code lives in `apps/sigmarail_bridge` | `studio/` Django (`studio/api`, `studio/config`, `manage.py`) and its in-process view shim |
| Agent interface | Apollo MCP (`packages/mcp-server`) over the backend's GraphQL, behind `mcp-gateway` | `studio/sigmarail_studio_mcp` as an MCP server |
| Web UI | `packages/webapp/src/sigmaRail` | `studio/frontend` |
| Data and query library | `src/sigmarail` | data, query and screen logic in `studio/screens` |
| Runtime library and worker | `src/sigmarail_lab` and `packages/backtest-worker` | `studio/sigmarail_studio_mcp/backtest_runner` |

AppTension's own apps, multi-tenancy included, stay as they are.

Every SigmaRail operation is one function in the application service. The GraphQL resolver calls that function; MCP tools and the web UI reach it only through GraphQL. Neither adapter holds validation, storage or run logic.

The backtest worker turns an admitted run into a run package ([0014](0014-run-input-capture.md)) and runs LEAN from it. The LEAN algorithm reads only the package and LEAN's price data; it never calls the backend. Paper and live use the same algorithm and package format; how they are hosted is decided in its own record at milestone M3.

## Why

The deployed stack already runs the AppTension backend, Apollo MCP and the AppTension webapp, but the backend copies `studio/` into its image and dispatches Studio's views through a fake request. `AGENTS.md` still names `studio/` as the owner. Two homes for the same logic let the MCP and the UI drift, which breaks shared editing ([0026](0026-shared-strategy-editing.md)). A worker that depends only on its package can be tested in CI without the backend.

## Consequences

- `studio/` code moves by module: Django-specific parts to `sigmarail_bridge`, pure data and query logic to `src/sigmarail`, runner code to `src/sigmarail_lab`; schema 2 code is deleted, not moved ([0025](0025-v3-only.md)). `studio/` is removed when empty.
- New SigmaRail code must not be added under `studio/`.
- A new MCP tool is a service function, a GraphQL field and an Apollo operation file, in that order.
- `AGENTS.md` ownership and the component guidance follow this record.
