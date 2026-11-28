# 0019. Retire the Vera MCP stack; SigmaRail MCP is the only MCP

- **Status:** Accepted
- **Date:** 2026-11-28
- **Context doc:** [docs/SIGMARAIL_CHATGPT_MCP.md](../SIGMARAIL_CHATGPT_MCP.md)

## Decision

SigmaRail MCP is the only MCP for SigmaRail data and actions: `https://turnip.tail850cb1.ts.net/sigmarail/mcp`, served by the `mcp-gateway` Compose service in front of the AppTension adapter and Apollo, with OAuth through the Tailscale identity provider. The old Vera stack is retired, not restored:

| Retired | Today |
|---|---|
| Vera ClickHouse MCP `vera.mcp_clickhouse` | launchd `com.mdiggory.vera-mcp-backend`, port 8004, running from the deleted VeraBase |
| Vera OAuth gateway | launchd `com.mdiggory.vera-mcp-oauth-gateway`, port 8002, serving Funnel `/`, `/mcp` and `/deepvue/mcp` |
| supergateway | launchd `com.mdiggory.supergateway`, port 8000, routing `/vera` and `/deepvue` |
| `~/.vera` configuration, including `mcp.env` | its ClickHouse password is no longer accepted |
| Vera broker sync | launchd `com.vera.broker-daily-sync`, stopped and archived on 2026-11-28 |

Capabilities that only Vera had are ported into SigmaRail instead of kept alive:

- Broker and account data (`broker_sync`, `broker_trades`, `account_books`) move into SigmaRail-owned code and tables, run as a scheduled Compose service like `data-updater`, and are exposed through Apollo MCP operations. Where the data lives and how it is exposed needs its own record before code.
- SigmaRail modules that still import the deleted `vera` package are rewritten against SigmaRail code.

## Why

Vera's source and virtual environment are deleted, so its services cannot restart, and their credentials are already stale. SigmaRail MCP already authenticates independently of the Vera gateway: its protected-resource metadata names the Tailscale identity provider, and its registration relay is in `mcp-gateway`. Keeping two MCPs splits data access, credentials and routing.

## Consequences

Retirement order, each step checked before the next:

1. Decide DeepVue (port 8765, now reached through `/deepvue/mcp` via ports 8002 and 8000): route it from `mcp-gateway` directly, or retire it.
2. `mcp-gateway`: stop proxying `/mcp` to the legacy gateway, answering with a message that points to `/sigmarail/mcp`, and drop `LEGACY_MCP_GATEWAY`.
3. Tailscale Funnel: point `/` at `mcp-gateway` instead of port 8002.
4. Unload and archive the Vera launch agents for ports 8004, 8002 and 8000, then archive and remove `~/.vera`.
5. Update `docs/SIGMARAIL_CHATGPT_MCP.md` and any client still configured with `/mcp`.

The identity provider keeps its `vera-idp` host name and `vera-tsidp` container name for now; renaming it changes every client's OAuth issuer and is a separate change.
