# Apollo MCP Server Configuration

This directory contains the configuration for the Apollo MCP Server, which exposes GraphQL operations as MCP (Model Context Protocol) tools for AI assistants.

## Overview

This server is SigmaRail MCP. It connects AI agents (OpenAI, Claude, etc.) to SigmaRail's GraphQL API, so they can research stocks and write, backtest, and review strategies in the user's own workspace. Access is authenticated and scoped to the user's tenant.

## Directory Structure

```
mcp-server/
├── docker-entrypoint.sh  # Generates the runtime config and the MCP instructions
├── mutation-allowlist.txt # The only mutations served
├── Dockerfile            # Production Dockerfile for cloud deployments
├── operations/           # One GraphQL operation per MCP tool (SigmaRail, plus tenant and user lookup)
└── README.md
```

## Configuration

### Environment Variables

| Variable                | Description                                                 | Default                            |
| ----------------------- | ----------------------------------------------------------- | ---------------------------------- |
| `GRAPHQL_ENDPOINT`      | Backend GraphQL endpoint                                    | `http://backend:5001/api/graphql/` |
| `MCP_LLM_PROVIDER`      | LLM provider (openai/anthropic)                             | `openai`                           |
| `MCP_LLM_MODEL`         | Model to use                                                | `gpt-4o`                           |
| `OPENAI_API_KEY`        | OpenAI API key                                              | Required                           |
| `MCP_TELEMETRY_ENABLED` | Enable OpenTelemetry                                        | `false`                            |
| `MCP_LOG_LEVEL`         | Log level                                                   | `info`                             |
| `MUTATION_MODE`         | Mutation mode: `none`, `explicit` or `all` (see below)       | `all` in primary Compose          |

### SigmaRail AST tools

The MCP is designed to teach its workflow through the `initialize` instructions, each
tool's description, and canonical schema-discovery operations. When the server is behind
AppTension, the authenticated proxy must preserve Apollo's `initialize` instructions while
adding its tenant-selection guidance. This mirrors the useful Vera MCP pattern: discover
the supported interface, fetch the authoritative schema, compose a bounded request, inspect
validation output, then execute or preview.

#### Data-query workflow

1. Call `GetUserTenants` when the active tenant is not known, then call
   `GetSigmaRailReadiness` before research. It reports effective permission codes and latest
   observed dates and row coverage for price and market-context data.
2. Call `GetSigmaRailCoreDatasets` to discover registered datasets and their time semantics.
3. Call `GetSigmaRailCoreDataset` for the chosen dataset to inspect stable field IDs and
   declared relationships.
4. Call `GetSigmaRailCoreQuerySchema` before constructing a `DataQueryV1` AST. Treat its
   result as the authority for supported AST fields and constraints.
5. Call `RunSigmaRailCoreQuery` with only the required fields in `query.select`, explicit
   date bounds for historical work, and a bounded row limit. The selected IDs determine
   the returned columns; there is no fixed result-column allowlist.
6. Read coverage and result metadata before interpreting empty or sparse output as a real
   zero. Schema validity does not establish source-data completeness.

`GetSigmaRailReadiness` returns stable codes such as `DATA_BACKEND_DISABLED`,
`DATA_NOT_AVAILABLE`, `DATA_SOURCE_UNAVAILABLE`, and `PERMISSIONS_UNAVAILABLE`, with a
recovery action. Keep the actual available date and counts attached to any analysis; never
interpret unavailable or empty data as a zero-valued market observation.

#### Screener workflow

To preview a version 3 Universe query (`type: query`, `version: 3`) on a session, call `PreviewSigmaRailQuery`
with the query, `asOf` and any `params`. It runs the query alone, before the Universe's rules. `asOf` is a
session date: a weekend or holiday returns no rows and `total` 0, and is not moved to the session before. It returns `rows` (the query's fields, after its limit), `count`, `total`
(the rows that pass `where` before the limit, to compare member counts across sessions) and `sql_hash`, or
`invalid_universe_query` with `diagnostics` ([#973](https://github.com/SigmaRail/sigmarail/issues/973)).

To count a version 3 query's conditions on every session of a range, call `GetSigmaRailQueryConditionCounts`
with the query, `start`, `end` and any `params`, `bucket`, `base` or `groupBy: sector`. Every session is
counted in ClickHouse, in chunks; a session with no screener rows is `null`, never 0. A range past the time or
memory limit answers `query_time_limit` or `query_memory_limit` and returns nothing partial
([ADR 0114](../../docs/adr/0114-condition-counts-every-session.md)).

The schema 1 and 2 screen tools below are legacy and read-only ([ADR 0025](../../docs/adr/0025-v3-only.md)).
Fetch `GetSigmaRailScreenSchema` before authoring a `UniverseQueryV1` AST. Use catalog field
IDs, call `CompileSigmaRailScreen` to validate/compile without execution, then call
`PreviewSigmaRailScreen` with an explicit `asOf` date and bounded `spec.select`/limit.
Use `GetSigmaRailScreenSectorRange` or `ProbeSigmaRailScreen` for historical membership
and stage-prefix analysis. Named preset discovery/preview is preferable when a suitable
canonical preset already exists.

For a version 3 strategy, call `PreviewSigmaRailScreen` with `document` instead of `spec`. It returns
the Universe funnel on `asOf` from one live screener scan ([ADR 0054](../../docs/adr/0054-slot-authoring-facts.md)
rule 3): for each line of the `where`, the rows left after it, the rows it alone removes, whether
it is redundant, and its true, false and unknown counts.

#### Strategy and backtest-review workflow

Strategies are version 3 documents. The tools, in order: `GetSigmaRailStrategyAuthoring` →
`ValidateSigmaRailStrategy` → `SaveSigmaRailStrategy` (or `EditSigmaRailStrategy`) →
`SubmitSigmaRailBacktest` → `GetSigmaRailBacktestJob` → `GetSigmaRailBacktestReport` and
`GetSigmaRailRunFacts` → `CompareSigmaRailBacktests`. The schema 2 authoring tools are not served
([ADR 0038](../../docs/adr/0038-v3-validate-in-mcp.md)); `DiffSigmaRailStrategies`,
`GetSigmaRailStrategyFactors` and strategy templates still read schema 2 and say so.
Read `GetSigmaRailStrategyAuthoring` for the five slots, the
actions each allows, expression nodes and fields, then check a draft with `ValidateSigmaRailStrategy`:
it returns the same diagnostics as a save and whether the document is runnable, without saving. Its
`decision_timeline` says, for each `schedule.decide` value, when a strategy decides and when its orders fill in a
backtest, on paper and live, and names every difference from the backtest with its record
([ADR 0101](../../docs/adr/0101-decision-timeline.md)); quote it for timing rather than restating it. To
persist a screen or strategy, call `SaveSigmaRailScreen` or `SaveSigmaRailStrategy` only after the
user asks to save it. These write only tenant-owned AppTension PostgreSQL records. To change a saved
strategy, read it with `GetSigmaRailSavedStrategy`, then send `EditSigmaRailStrategy` operations
addressed by rule ID with its `ir_content_hash` as `expectedHash`; on `conflict`, read it again and
retry. To see what operations would do before saving them, send them to `TrySigmaRailStrategyEdit`
first: it saves nothing, lists each part that would change with its value before and after, and gives
the checks for the strategy as it is and as it would be. To fill a slot from a ready-made method, read `GetSigmaRailStrategyMethods` and send an
`insert_method` operation with `EditSigmaRailStrategy`: it is refused when it would replace a rule, setting or definition of the same name, a Universe query, a market regime or an allocation setting the strategy already has, or when a method it requires is not inserted yet. If the strategy's Risk is none, a method that adds Risk rules switches it to Risk rules; no rule or setting is lost ([ADR 0054](../../docs/adr/0054-slot-authoring-facts.md) rule 5). Saves and edits return the strategy's diagnostics and whether it is runnable. Validate, save and
edit also return `requirements`, which never block; their texts are in `GetSigmaRailStrategyAuthoring`.
For backtests, use
`SubmitSigmaRailBacktest` with an explicit date range and stable idempotency key; the strategy
content hash is pinned at queue time, and retries with the same key/request return the same job.
Every backtest states its costs in `costAssumptions` as
`{commission_per_share, commission_minimum, slippage_bps}`; there are no defaults, and zero is a
valid stated value. A version 3 strategy may instead state `{schema_version: 2, max_fill_quantity,
slippage_bps, commission, fees}`, four expressions evaluated per fill over `fill.*` and the
captured `row.*` fields ([ADR 0046](../../docs/adr/0046-cost-expressions.md)); a capped fill's rest
expires with `order.last_status` `partial`. The run report's `costs` section shows the effective
model and, for expression costs, each term's totals. Poll jobs and inspect tenant-owned reports before reaching
a conclusion. `outOfSamplePeriod` is recorded as request metadata only; it does not run a second
period. Regime tools provide
date-scoped context. After a completed run has been reviewed, `RecordSigmaRailExperimentDecision`
can append a tenant-owned retain/revise/discard/defer verdict with rationale and evidence.

GraphQL's `GenericScalar` is used to transport versioned AST documents. Apollo maps that
scalar to an object-shaped JSON Schema so agents know to submit structured input; this is
tool-call guidance, not semantic validation. SigmaRail Spec remains authoritative for AST
shape and meaning. Apollo's generic ad hoc GraphQL `execute` tool is disabled. Only reviewed
mutation operations in `mutation-allowlist.txt` are configured. `CancelSigmaRailBacktest`
cancels only a pending or running backtest owned by the selected tenant. Live deployment listing
status and daily performance history are tenant-scoped read operations. `StopSigmaRailDeployment`
asks the paper runner to stop a version 3 deployment and leaves its positions and orders at the
broker (ADR 0100). Starting a deployment, liquidation and order cancellation are not exposed:
they are Studio actions for the owner.

Read-only market context also exposes the date-scoped regime, per-ticker allocation
explanations, entry-gate evaluation, transition weighting, candidate ranking, and comparisons
between two bounded periods. These resolve through the existing SigmaRail feature functions;
they do not write strategy state or orders.

Apollo's `execute` tool sends a GraphQL request the app writes itself, a query or a mutation. The
backend checks each field of every request, named or not, against what the person allows that app
to do in their profile under **Connected apps** ([ADR 0146](../../docs/adr/0146-connected-app-permissions.md)).
A new GraphQL field is refused to every app until `apps/integrations/ai_assistant/app_access.py`
places it, and a test fails while a field has no place. The assistant inside SigmaRail Studio is not
a connected app and does not get `execute`.

### Adding New Operations

To expose new GraphQL queries as MCP tools:

1. Create a new `.graphql` file in the `operations/` directory.
2. Give the GraphQL operation its stable public MCP tool name in `PascalCase`. Apollo uses the
   GraphQL operation name as the exposed tool name and the leading comment as its description:

```graphql
# Describe when an agent should use this tool, its required workflow, and important safety or coverage limits.
query MyToolName($tenantId: ID!, $otherParam: String) {
  myQuery(tenantId: $tenantId, otherParam: $otherParam) {
    field1
    field2
  }
}
```

3. Validate the tool name and description with MCP `tools/list`, then restart the MCP server
   to pick up the new operation.

### Security

- All requests go through the Django proxy which validates tenant access
- Every SigmaRail operation requires a tenant ID and checks the authenticated user's
  accepted membership on the backend. A supplied tenant ID is never trusted without that
  membership check.
- Every GraphQL field a connected app uses is checked against the permissions the person gave it
- Rate limiting is configured at both proxy and MCP server levels
- Mutation mode defaults to `none`; primary Compose sets `all`
- To change mutation behavior, set `MUTATION_MODE` environment variable or update `config.yaml`

### Mutation Modes

| Mode       | Description                             | Recommended For            |
| ---------- | --------------------------------------- | -------------------------- |
| `none`     | Mutations disabled                      | High security environments |
| `explicit` | Only the named writes in `mutation-allowlist.txt`; `execute` can only read | Turning off writes an app makes up itself |
| `all`      | The same named writes, and `execute` can also change data | Primary Compose |

## Deployment

### Local Development

The MCP server is automatically started with `pnpm saas up`:

```bash
# Start all services including MCP server
pnpm saas up

# Or start MCP server individually
docker compose up mcp-server
```

### VPS / Self-Hosted (docker-compose.prod.yml)

The MCP server is included in the production docker-compose configuration:

```bash
# Deploy with all services
docker compose -f docker-compose.prod.yml up -d
```

Required environment variables in `.env.prod`:

- `OPENAI_API_KEY` - Your OpenAI API key
- `MCP_LLM_MODEL` - Model to use (default: gpt-4o)

### Render.com

The MCP server is defined in `render.yaml` but commented out by default to save costs.
To enable it:

1. Uncomment the `mcp-server` service in `render.yaml`
2. Deploy to Render
3. Set environment variables in Render Dashboard:
   - `GRAPHQL_ENDPOINT`: Your backend API URL (e.g., `https://backend-api-xxxx.onrender.com/api/graphql/`)
   - `OPENAI_API_KEY`: Your OpenAI API key
4. Update `MCP_SERVER_URL` in backend-api to point to the MCP server URL

### AWS (ECS Fargate)

For AWS deployments, you'll need to:

1. Create an ECS task definition for the MCP server
2. Add the service to your ECS cluster
3. Configure the security group to allow traffic from the backend service
4. Set the `MCP_SERVER_URL` environment variable in the backend task

## Backend Integration

The Django backend includes a proxy endpoint at `/api/ai-assistant/` that:

- Validates user authentication and tenant access
- Injects `tenantId` into all GraphQL operations
- Forwards requests to the MCP server
- Handles errors gracefully when MCP is unavailable

Required backend environment variable:

- `MCP_SERVER_URL` - URL of the MCP server (e.g., `http://mcp-server:4000`)

If `MCP_SERVER_URL` is not set, the AI Assistant will be disabled with a helpful message.

## Testing

You can test the MCP server using the MCP Inspector:

```bash
# Install MCP Inspector
npm install -g @modelcontextprotocol/inspector

# Connect to the server
mcp-inspector http://localhost:4000
```

Or test the AI Assistant directly via the API:

```bash
curl -X POST http://localhost:5001/api/ai-assistant/tenants/{tenant_id}/chat/ \
  -H "Authorization: Bearer {your_token}" \
  -H "Content-Type: application/json" \
  -d '{"message": "How many active projects do we have?"}'
```

## Identity, tenant access, and permissions

Start with `GetUserTenants` when the user's tenant is not already known. The authenticated
proxy discovers accepted memberships and enforces tenant access on every call; for a single
tenant it selects that tenant automatically. For multiple tenants, ask which tenant by name
and pass only an ID returned by `GetUserTenants` as `tenantContext`. Never ask the user to
look up an ID. `GetUserPermissions` is supplementary when the authorization requirements
of a particular operation are unclear; it is not a prerequisite for every tool call.

### Permission System

Users are assigned organization roles that grant specific permissions. The system supports:

- **OWNER**: Full access to all data and operations
- **ADMIN**: Administrative access to most data (excluding delete operations)
- **MEMBER**: Limited access based on assigned permissions

### Deeper reference

The live MCP schemas and results are authoritative for the running deployment. For explanatory
detail, use the public [SigmaRail repository](https://github.com/SigmaRail/sigmarail), especially
the [query contract](https://github.com/SigmaRail/sigmarail/blob/main/docs/QUERY_API.md),
[SigmaRail Spec and AST](https://github.com/SigmaRail/sigmarail/blob/main/packages/sigmarail-spec/README.md),
[expression semantics](https://github.com/SigmaRail/sigmarail/blob/main/packages/sigmarail-spec/docs/EXPRESSIONS.md),
and [decision evidence](https://github.com/SigmaRail/sigmarail/blob/main/docs/DECISION_EVIDENCE.md).
The public `main` branch may be newer than a running deployment; use schemas returned by the
authenticated MCP for exact field names and supported constraints.

Example response when user lacks access:

> "You don't have access to financial data (requires `management.financial.view` permission). Please contact your organization admin to request access."

## Available Tools

### Tenant and permission tools

| Tool | Use |
| --- | --- |
| `GetUserTenants` | Discover accepted tenants when the user's tenant is not already known; choose by name if multiple are available. |
| `GetUserPermissions` | Inspect a tenant's permission codes when a specific tool's authorization needs clarification. It is supplementary, not a required first call. |

## Troubleshooting

### MCP server not starting

1. Check if the backend is running: `docker compose ps backend`
2. Check MCP server logs: `docker compose logs mcp-server`
3. Verify `OPENAI_API_KEY` is set in your environment

### AI Assistant returns "unavailable" error

1. Check if `MCP_SERVER_URL` is set in backend environment
2. Verify MCP server is reachable: `curl http://localhost:4000/health`
3. Check backend logs for connection errors

### GraphQL operations not being recognized

1. Verify the `.graphql` files are in the `operations/` directory
2. Check that each query has a descriptive leading comment and the intended stable GraphQL operation name
3. Restart the MCP server after adding new operations
4. Send `initialize` and `tools/list` through the configured gateway. Confirm named tools such
   as `GetSigmaRailCoreDatasets`, `GetSigmaRailCoreQuerySchema`, `GetSigmaRailScreenSchema`, and
   `ValidateSigmaRailStrategy` are present. If the client only shows a generic GraphQL
   executor or an older AppTension tool set, check the configured server URL and refresh/recreate
   the client's cached tool catalog; do not assume a successful OAuth login means tool discovery
   succeeded.

## Chat panels

`apps/` holds the panels a chat app can draw (ADR 0144). Each folder is one panel: its manifest
(`.application-manifest.json`) names the tools it may call, and `index.html` is the whole panel in
one file that loads nothing else. The server serves a panel only at an address that names it,
`/mcp?app=<folder name>`, one panel per address; the plain `/mcp` address is unchanged. Only the
panel's own tools can be called at that address, so a person's connector keeps the plain one: the
backend's proxy adds each panel's opening tool and page to what it lists there, and sends their
calls to the panel's address. A new panel needs a row in `PANEL_OPENING_TOOLS`
(`packages/backend/apps/integrations/ai_assistant/views.py`).

Do not edit `apps/*/index.html` or a manifest's `hash` by hand. They are built from
`packages/webapp/src/sigmaRail/chatPanels/` by `node scripts/build-chat-panels.mjs`, run in
`packages/webapp`; `--check` fails when a committed file is not what the source builds.

`apps/panel-test` is a throwaway test: it draws, one button calls a read tool, one calls a save
tool that names a strategy that does not exist, and one asks the chat app to post a message into the
chat. It also draws two charts of made-up lines, and says whether the chat app gave it the field its
opening query marks `@private`. The server leaves such a field out of the answer the model reads and
puts the whole answer in the result's `_meta.structuredContent`.

`apps/strategy-change` is the strategy change panel. The assistant opens it with
`TrySigmaRailStrategyEdit`, and the panel can call only that tool and `EditSigmaRailStrategy`.

Each panel saves through a mutation, so with `MUTATION_MODE=none` the server serves no panel.
