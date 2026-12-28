#!/bin/sh
# Entrypoint script for Apollo MCP Server
# Generates config from environment variables at runtime

set -e

# Default values
GRAPHQL_ENDPOINT="${GRAPHQL_ENDPOINT:-http://backend:5001/api/graphql/}"
# Mutation mode: none (default), explicit (the named mutations in mutation-allowlist.txt), all (those,
# and mutations an app writes itself; the backend checks each field against what the app may do, ADR 0146)
MUTATION_MODE="${MUTATION_MODE:-none}"

# Each chat panel saves through a mutation, and the server does not start with a panel whose
# mutation it may not publish. In none mode no panel is served.
if [ "$MUTATION_MODE" = "none" ]; then
  rm -rf /app/apps
fi

# Configure individual operation files so source-only/demo mutations are never
# published accidentally. Only names in mutation-allowlist.txt are eligible.
OPERATIONS_YAML=""
for operation_file in /app/operations/*.graphql; do
  operation_name="$(awk '$1 == "mutation" { name=$2; sub(/\(.*/, "", name); print name; exit }' "$operation_file")"
  if [ -n "$operation_name" ]; then
    if [ "$MUTATION_MODE" != "none" ] && grep -Fxq "$operation_name" /app/mutation-allowlist.txt; then
      OPERATIONS_YAML="${OPERATIONS_YAML}    - ${operation_file}\n"
    fi
  else
    OPERATIONS_YAML="${OPERATIONS_YAML}    - ${operation_file}\n"
  fi
done

# Generate config file from template
cat > /app/runtime-config.yaml << EOF
# Apollo MCP Server - Runtime Configuration
# Auto-generated from environment variables

# GraphQL endpoint to execute queries against
endpoint: ${GRAPHQL_ENDPOINT}

# Forward authentication headers from MCP client to GraphQL endpoint
forward_headers:
  - Authorization
  - X-Tenant-ID

# Transport configuration for HTTP server
transport:
  type: streamable_http
  address: 0.0.0.0
  port: 4000
  host_validation:
    enabled: true
    allowed_hosts:
      - mcp-server:4000

health_check:
  enabled: true
  path: /health

# Schema configuration - use local file
schema:
  source: local
  path: /app/schema/api.graphql

# JSON Schema is used to describe custom scalar arguments in MCP tool schemas.
# GenericScalar is the input carrier for canonical SigmaRail AST documents;
# their operation descriptions and schema tools provide the versioned shape.
custom_scalars: /app/custom-scalars.json

# Self-documenting workflow guidance is included in MCP initialize results.
# Keep this focused on tool discovery, query composition, and safety boundaries.
instructions: |
  SigmaRail MCP is a tenant-scoped interface to the SigmaRail data and strategy APIs.
  Start by calling GetUserTenants when the account's tenant is not already known. For tenant-scoped tools, pass tenantContext only when the user has multiple tenants; use an ID returned by GetUserTenants, never ask the user to find an ID. The authenticated proxy validates membership on every call and selects the sole tenant automatically. Call GetSigmaRailReadiness before research to check the selected tenant's effective permission codes and the latest price and market-context coverage.

  Prefer the named SigmaRail operations: each describes its workflow and limits. When none fits, send your own GraphQL request with execute; find fields and argument types with search and introspect first, and send one operation per request. The person decides what each connected app may do, and SigmaRail checks every field of every request, named or your own. A refusal says which permission is off or that connected apps can't do it; tell the person and don't try another way to the same result. For flexible data retrieval, use the bounded DataQueryV1 path: GetSigmaRailCoreDatasets -> GetSigmaRailCoreDataset -> GetSigmaRailCoreQuerySchema -> RunSigmaRailCoreQuery. Select the exact stable field IDs needed in query.select; the returned columns follow that selection. The canonical schema returned by GetSigmaRailCoreQuerySchema is authoritative for filters, joins, date bounds, expressions, and limits.

  To preview a version 3 Universe query on a session, use PreviewSigmaRailQuery: its rows, the total that pass where before the limit, or its diagnostics. To count each of its conditions on every session of a range, use GetSigmaRailQueryConditionCounts. For legacy schema 1 and 2 screens, use GetSigmaRailScreenSchema before authoring a UniverseQueryV1 AST; use CompileSigmaRailScreen to validate/compile without running it, then PreviewSigmaRailScreen for a bounded result. Use GetSigmaRailScreenSectorRange or ProbeSigmaRailScreen for historical membership analysis. For a version 3 strategy, pass PreviewSigmaRailScreen a document instead of a spec to get its Universe funnel on asOf: for each line of the where, the rows left, the rows it alone removes and whether it is redundant.

  Strategies are version 3 documents (kind sigmarail.strategy, version 3) with five fixed slots. Read GetSigmaRailStrategyAuthoring for the slots, actions, expression nodes and fields before writing rules (its decision_timeline says when a strategy decides and fills in a backtest, on paper and live; quote it for timing instead of restating it), then check a draft with ValidateSigmaRailStrategy, which returns the same diagnostics as a save without saving. To write one condition or Universe expression as text, read it with PrintSigmaRailExpression and check your text with ParseSigmaRailExpression, which returns its tree and diagnostics at that place. The version 3 tools, in order: GetSigmaRailStrategyAuthoring -> ValidateSigmaRailStrategy -> SaveSigmaRailStrategy (or EditSigmaRailStrategy) -> SubmitSigmaRailBacktest -> GetSigmaRailBacktestJob -> GetSigmaRailBacktestReport and GetSigmaRailRunFacts -> CompareSigmaRailBacktests. GetSigmaRailGlossary defines concepts such as insight, target, R and data date. To fill a slot from a ready-made method, read GetSigmaRailStrategyMethods and insert it with EditSigmaRailStrategy. Schema 2 documents cannot be saved or run; the few remaining tools that read them (DiffSigmaRailStrategies, GetSigmaRailStrategyFactors, strategy templates) say so in their descriptions.

  For backtests, list tenant-owned runs or jobs before requesting a report. Reports are read only after ownership is checked. Read what a version 3 run decided, session by session and slot by slot, with GetSigmaRailRunFacts, the same reader Studio uses. Use the regime tools for date-scoped market context and candidate analysis.

  For deeper implementation and AST semantics, consult the public contracts: https://github.com/SigmaRail/sigmarail/blob/main/docs/QUERY_API.md, https://github.com/SigmaRail/sigmarail/blob/main/packages/sigmarail-spec/README.md, https://github.com/SigmaRail/sigmarail/blob/main/packages/sigmarail-spec/docs/EXPRESSIONS.md, and https://github.com/SigmaRail/sigmarail/blob/main/docs/DECISION_EVIDENCE.md. These links explain the design; the schemas and tool results returned by this running MCP are authoritative. The public main branch can be newer than the deployed revision.

  Ten writes have their own named tool: SaveSigmaRailScreen, SaveSigmaRailStrategy, EditSigmaRailStrategy, SubmitSigmaRailBacktest, RecordSigmaRailExperimentDecision, RecordSigmaRailRiskSignOff, WithdrawSigmaRailRiskSignOff, RecordSigmaRailValidatorDecision, CancelSigmaRailBacktest, and StopSigmaRailDeployment. Use save and edit mutations only when the user explicitly asks to persist the artifact. Strategies are version 3 documents: read one with GetSigmaRailSavedStrategy, change it with EditSigmaRailStrategy using its ir_content_hash as expectedHash, and on a conflict re-read and retry. Before you save a change, try it with TrySigmaRailStrategyEdit, show the person what would change, and tell them that nothing is saved until they ask. Validate strategies and compile or preview screens first. SubmitSigmaRailBacktest requires a stable idempotencyKey; repeating the same key and request returns the original job. costAssumptions and outOfSamplePeriod are recorded metadata only and do not change LEAN execution settings. Record a decision only after a completed run has been reviewed. Risk records a sign-off on a version's limits before its runs (RecordSigmaRailRiskSignOff); a run is evidence only if a sign-off stood when it was admitted. A Validator review records accept or reject on a version (RecordSigmaRailValidatorDecision); GetSigmaRailStrategyEvidence shows what stands. These record; none promotes: a paper deployment is started in Studio, and only the owner overrides a rejection. CancelSigmaRailBacktest can cancel only a tenant-owned pending/running historical backtest; it cannot affect a live deployment or broker order. Live deployment tools provide tenant-scoped status and daily performance reporting, and StopSigmaRailDeployment asks the paper runner to stop a deployment without liquidating; starting a deployment or liquidating it is done in Studio by the owner. With execute the same rules hold for every write: only when the user explicitly asks for that change. No connected app can start paper trading, sell positions, override a Validator rejection, or change app permissions, sign-in, security, billing or the organization.

# Operations to expose as MCP tools
operations:
  source: local
  paths:
$(printf '%b' "$OPERATIONS_YAML")

# An app may send its own GraphQL. The backend checks every field against what the
# person allows that app to do, and refuses a field nobody placed (ADR 0146).
introspection:
  execute:
    enabled: true
    hint: >-
      Send one GraphQL query or mutation of your own when no named operation fits.
      Prefer the named operations. Put the tenant ID in the variables as tenantId.
      SigmaRail checks each field against what the person lets this app do. Change
      something only when the person explicitly asks for that change.
  introspect:
    enabled: true
    hint: >-
      Use only when a named operation's GraphQL field/argument shape is unclear.
      Prefer predefined SigmaRail operations and their per-tool descriptions. Use it
      before you write a request for execute.
  search:
    enabled: true
    hint: >-
      Search for a specific schema type only when an operation description or the
      canonical SigmaRail AST schema does not answer the question, or to find the
      fields for a request you send with execute. Prefer named operations.

# In every mode but none, a named mutation is a tool only if mutation-allowlist.txt lists it.
# Only all mode lets execute send a mutation.
overrides:
  mutation_mode: ${MUTATION_MODE}
EOF

echo "Generated config with endpoint: ${GRAPHQL_ENDPOINT}, mutation_mode: ${MUTATION_MODE}"

if [ -n "${CHAMBER_SERVICE_NAME}" ]; then
  exec /bin/chamber exec "${CHAMBER_SERVICE_NAME}" -- apollo-mcp-server /app/runtime-config.yaml
else
  # The image's previous Compose definition passed /app/config.yaml as a
  # command argument. The Apollo binary accepts exactly one config path, so
  # use the config generated above and ignore any stale command override.
  exec apollo-mcp-server /app/runtime-config.yaml
fi
