# 0104. One GraphQL field and MCP tool preview a version 3 Universe query at one session

- **Status:** Accepted (2026-12-11, #990), by the Lead (ADR 0065 rule 8); rule 5 superseded by [0113](0113-one-v3-query-for-screener-and-universe.md)
- **Date:** 2026-12-11
- **Context doc:** [contracts.md](../architecture/contracts.md), GraphQL operations and SigmaRail MCP tools, and Universe queries. Applies 0029 (each MCP tool is a GraphQL operation), 0025 (version 3 only) and principle 8 (Studio and MCP read one answer). Builds on 0051 rule 1 (a screen and a Universe query are one mask), 0071 (the `screener` source) and 0054 rule 3 (the Universe funnel). Issue #973.
- **Need:** #33 M3, the all-slots MVP (#267). Its Universe is a version 3 query: the trend template over the screener and its sibling tables (0071). An agent writing it can't see the query's members through the product. `PreviewSigmaRailScreen` takes a schema 1 or 2 `spec`, or a whole version 3 strategy `document`. For a document it returns 0054 rule 3's funnel: counts for each line of the `where`, `matched` and the members count. It returns no rows, no `sql_hash`, and nothing for a bare query. The only way to see a version 3 query's rows is `sigmarail.universe_v3`, run outside the product (#973). Without a preview, a Universe that passes 3 stocks or 3,000 is found only by running a backtest.
- **Cost:** none stored. One service function, one GraphQL field, one MCP operation and their tests. The count adds a second statement, `SELECT count()` over the same one. Each statement runs under the screen query time limit (#420), so a preview can take up to twice that limit.

## Decision

1. **One read operation.** The backend adds `sigmarailQueryPreview(tenantId: ID!, query: GenericScalar!, asOf: String!, params: GenericScalar)`. It returns a `GenericScalar`, applies the tenant check that every SigmaRail field applies, and never writes. Its one service function is `apps/sigmarail_bridge/query_preview.py` `query_preview`. Apollo MCP serves it as `PreviewSigmaRailQuery` (`operations/preview-sigmarail-query.graphql`).
2. **It runs the query as a run does.** The query runs through SigmaRail core's `sigmarail.universe_v3` on `asOf`, the data date (0015, 0096), with the given `params`. A date with no screener rows returns no rows. It is not moved to another session.
3. **The answer is `{as_of, rows, count, total, sql_hash}`.**
   - `rows` holds the query's members on `as_of`, with exactly its `fields`, after its `order_by` and `limit`.
   - `count` is the number of `rows`.
   - `total` is the number of rows that pass its `where` on `as_of` before the `limit`. It is the same statement, with the limit lifted. So `count` is `total` or the limit, whichever is smaller, and totals compare across sessions without paging.
   - `sql_hash` is the hash of the compiled statement (`sha256:` of its SQL text). It is the value a run's capture records as `query_sql_hash` (`sigmarail/v3_capture.py`). `as_of`, the limit and parameter values are bound, not part of the text, so the hash is the same on every session. It matches a run's when the params are the run's resolved ones.
4. **A query that can't run is refused with a code** (principle 8; clients switch on codes, as in 0103 rule 5).
   - An invalid query answers `{error, code: "invalid_universe_query", diagnostics}`, where each diagnostic is `{code, path, message}`. It reads nothing.
   - A query past the screen time limit answers `{error, code: "query_time_limit", time_limit_seconds}`.
   - Arguments of the wrong shape are GraphQL errors, as on every SigmaRail field: an `asOf` that isn't an ISO date, or a `query` or `params` that isn't an object. Any other database failure is an error too, not a code.
5. **The two previews answer different questions, and the legacy form stays read-only.**
   - `PreviewSigmaRailScreen` with a `document` keeps 0054 rule 3's funnel: which line of a strategy's Universe `where` binds. It is unchanged.
   - `PreviewSigmaRailQuery` answers which stocks a query returns on a session, and how many pass before its limit. Each tool's description names the other.
   - The `spec` form (`universe_query_v1`/`v2`) is unchanged and described as legacy and read-only (0025 rule 3), with no version 3 input. Removing it stays with #123.

## Why

An author previews a Universe before spending a backtest on it, and since 0025 version 3 is the only format, so the preview has to run version 3 queries. `total` before the limit is what an agent compares across sessions: is the Universe stable, and is it too wide? `count` alone is capped by the limit.

Alternatives rejected:
- **Rows and `sql_hash` added to the `document` funnel.** The funnel needs a whole strategy document and answers per line of the `where`. Adding rows to it would redefine an existing operation's answer, which needs the owner (0066 rule 5). A bare query needs no document.
- **`POST /v3/universe/query` for agents.** MCP tools are GraphQL operations (0029), and that endpoint is the runtime's, with no tenant check of its own.
- **A `total` found by paging.** A wide Universe takes thousands of rows per session to count.

## Consequences

- Built in #985: the backend field (caed6d63), the regenerated webapp types (9a03cb98) and the MCP tool (851276a5).
- #986 moves the count into `sigmarail.universe_v3`, so the backend no longer rebuilds core's SQL and the query compiles once. The answer's shape doesn't change.
- Studio may read the same field for a query preview. Any such screen is its own issue.
