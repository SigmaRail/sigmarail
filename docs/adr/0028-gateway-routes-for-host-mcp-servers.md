# 0028. Serve the DeepVue and ChartMill MCP servers through direct gateway routes

- **Status:** Proposed
- **Date:** 2026-11-30
- **Context doc:** [docs/SIGMARAIL_CHATGPT_MCP.md](../SIGMARAIL_CHATGPT_MCP.md)

## Decision

`mcp-gateway` proxies `/deepvue/mcp` and `/chartmill/mcp` directly to owner-run MCP
servers on the host, as ADR 0019 requires for bringing DeepVue back:

| Route | Upstream (env) | Host service |
|---|---|---|
| `/deepvue/mcp` | `SIGMARAIL_MCP_DEEPVUE_UPSTREAM` = `http://host.docker.internal:8765/mcp` | launch agent `com.mdiggory.deepvue-mcp`, `~/OtherTools/DeepvueMCP` |
| `/chartmill/mcp` | `SIGMARAIL_MCP_CHARTMILL_UPSTREAM` = `http://host.docker.internal:8766/mcp` | launch agent `com.mdiggory.chartmill-mcp`, `~/OtherTools/ChartMillMCP` |

Each route requires the same Tailscale identity-provider bearer token as
`/sigmarail/mcp` and publishes its own protected-resource metadata. It accepts
`POST`, `GET` and `DELETE` for streamable HTTP. The AppTension identity assertion
is not forwarded. A route with no upstream configured answers `404`.

## Why

The owner uses these research tools from ChatGPT and Claude (web, desktop and
mobile), which reach MCP servers only over public HTTPS with OAuth. The gateway
already provides that on the Funnel host, with dynamic client registration and
token checks. A direct route reuses it without restoring the retired Vera
gateway, supergateway, or `~/.vera`.

The servers are not SigmaRail code and do not feed SigmaRail data; they stay in
their own repositories. Each listens on `127.0.0.1` only, keeps FastMCP's
DNS-rebinding protection on and adds only `host.docker.internal` to its allowed hosts.

## Consequences

- `/deepvue/mcp` no longer answers `410`; `/mcp` stays retired.
- The gateway now depends on two host services. When one is down, its route answers `502` and other routes are unaffected.
- A new host MCP route needs its own record, environment variable and tests.
