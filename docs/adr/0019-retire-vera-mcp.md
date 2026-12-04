# 0019. Retire the Vera MCP stack; SigmaRail MCP is the only MCP

- **Status:** Accepted
- **Date:** 2026-11-28
- **Context doc:** [docs/SIGMARAIL_CHATGPT_MCP.md](../SIGMARAIL_CHATGPT_MCP.md)

## Decision

SigmaRail MCP is the only MCP for SigmaRail data and actions: `https://turnip.tail850cb1.ts.net/sigmarail/mcp`, served by the `mcp-gateway` Compose service in front of the AppTension adapter and Apollo, with OAuth through the Tailscale identity provider. The old Vera stack is retired, not restored:

| Retired | Today |
|---|---|
| Vera ClickHouse MCP `vera.mcp_clickhouse` | launchd `com.mdiggory.vera-mcp-backend`, port 8004, running from the deleted VeraBase |
| Vera OAuth gateway | launchd `com.mdiggory.vera-mcp-oauth-gateway`, port 8002, serving Funnel `/`, `/mcp` and the legacy screener's MCP route |
| supergateway | launchd `com.mdiggory.supergateway`, port 8000, routing `/vera` and the legacy screener |
| `~/.vera` configuration, including `mcp.env` | its ClickHouse password is no longer accepted |
| Legacy screener MCP | the launch agent serving port 8765 (find it with `launchctl list` on the Mac), reached through the gateway; retired for now |
| Vera broker sync | launchd `com.vera.broker-daily-sync`, stopped and archived on 2026-11-28 |

Capabilities that only Vera had are ported into SigmaRail instead of kept alive:

- Broker and account data (`broker_sync`, `broker_trades`, `account_books`) move into SigmaRail-owned code and tables, run as a scheduled Compose service like `data-updater`, and are exposed through Apollo MCP operations. Where the data lives and how it is exposed needs its own record before code.
- SigmaRail modules that still import the deleted `vera` package are rewritten against SigmaRail code.

## Why

Vera's source and virtual environment are deleted, so its services cannot restart, and their credentials are already stale. SigmaRail MCP already authenticates independently of the Vera gateway: its protected-resource metadata names the Tailscale identity provider, and its registration relay is in `mcp-gateway`. Keeping two MCPs splits data access, credentials and routing.

## Consequences

Retirement order, each step checked before the next:

1. `mcp-gateway`: answer `/mcp` and the legacy screener's route with `410 Gone` and a pointer to `/sigmarail/mcp` instead of proxying them, and drop `LEGACY_MCP_GATEWAY`. Done in the PR that adds this record. Since #281 the legacy screener's route is no longer listed, so it answers `404`; `/mcp` still answers `410`.
2. Tailscale Funnel: point `/` at `mcp-gateway` instead of port 8002.
3. Unload and archive the launch agents for ports 8004, 8002, 8000 and 8765, then archive and remove `~/.vera`.
4. Update any client still configured with `/mcp` or the legacy screener's route.

The legacy screener is retired for now; bringing it back needs a new record and a direct `mcp-gateway` route.

The identity provider keeps its `vera-idp` host name and `vera-tsidp` container name for now; renaming it changes every client's OAuth issuer and is a separate change.
