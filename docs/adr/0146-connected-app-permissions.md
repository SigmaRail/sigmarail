# 0146. A person chooses what each connected app may do, and SigmaRail checks every field an app asks for

- **Status:** Accepted (2026-12-24, #1475)
- **Date:** 2026-12-24
- **Context doc:** [contracts.md](../architecture/contracts.md), "GraphQL operations and SigmaRail MCP tools". Builds on [0029](0029-application-boundaries.md), [0036](0036-risk-sign-off.md) rule 6, [0037](0037-validator-gate.md) rule 4, [0100](0100-paper-deployment-hosting.md) and [principle](../architecture/principles.md) 8. Issue [#1472](https://github.com/SigmaRail/sigmarail/issues/1472).
- **Need:** owner request, 2026-12-24, [quoted on #1472](https://github.com/SigmaRail/sigmarail/issues/1472): "Turn on reads and writes and make it so we have more granular control over what Claude can and cannot do from within SigmaRail itself", for "any user of the MCP", seen and controlled "in the Sigma rail account settings in the UI".
- **Cost:** one small Postgres table, one row per person and app. One indexed read per app request, a last-used write at most once a minute, and one activity-log row per app write. Each new GraphQL root field must be placed in a permission, and a test fails until it is. One-off: the field map, the profile card and the MCP server settings.

## Decision

1. **An app is known by its sign-in.** The gateway passes the OAuth client ID the sign-in service returns, inside its signed assertion. The backend keeps one `ConnectedApp` per person and client ID. With no client ID, the calls share one row, "Unidentified app", with the same controls. The name is what the app calls itself at `initialize`; it is a label and decides nothing.
2. **The backend's token for the app names that row.** The token minted for Apollo carries the row's ID as a signed claim. A GraphQL middleware reads the row on each request, so a change applies to the next one. A claim with no matching row is refused everything. Only the GraphQL endpoint accepts such a token; the REST and websocket endpoints refuse it.
3. **Every field is checked, however it was asked for.** Each query and mutation root field is in one permission, always allowed, or closed to apps. Account types (organization, membership, person) are checked field by field, since other data nests under them. An unlisted field is refused. Named tools, an app's own requests, aliases and fragments meet the same check.
4. **An app can never do more than the person.** The membership and role checks run as before; the app's permissions only take away.
5. **Permissions.** On at first: market data, strategies and backtests, paper trading results, saving strategies and screens, running backtests, recording decisions, stopping paper trading. These are what every app can do today. Off at first: organization settings. The account fields the named tools already return stay open with that off. A permission added later is off for existing apps.
6. **Closed to every app:** the app permissions themselves; sign-in, passwords, one-time codes, passkeys, sessions and devices; billing; organization, SSO, backup and translation changes; the Validator override (0037 rule 4 stands); starting paper trading or selling its positions (0100 stands: done in Studio); and schema 2 fields no named tool uses ([0038](0038-v3-validate-in-mcp.md) rule 4). The served `can_start` and `can_sell` ([0103](0103-served-deployment-states-and-checks.md) rule 2) describe the deployment, not the app; an app is refused separately, with its own text.
7. **Apps may send their own GraphQL.** Apollo's `execute` tool is on and `mutation_mode` is `all`. Rule 3 is the limit, not the tool list. The operation files and `mutation-allowlist.txt` still define the named tools.
8. **The person sees and changes it in their profile**, under Connected apps, and can disconnect an app and allow it again. Each app write is stored in the activity log with the app's name; the log's screen shows it once the organization turns activity logging on. The entry is written after the change: if storing it fails, the change stands and the failure goes to the server's error log.

The assistant inside SigmaRail Studio uses the person's own session, so it is not a connected app. It gets the named tools and not `execute`.

## Why

Leaving `execute` off kept an app from working beyond the prepared tools, and still let every app use all ten writes. A check at the field covers both. A tool-name filter in the proxy would miss free-form requests. AppTension's permissions belong to a person's role, so using them would limit the person too; they stay as the outer limit. Tokens per role (0036 rule 6) are a different question: an app may still declare any role.

## Consequences

- The gateway, backend and MCP server deploy in that order; `execute` never runs ahead of the check.
- An app that registers again gets a new row with the first settings; the person signs in to allow that.
- The download route in [0143](0143-bulk-downloads-by-signed-link.md) must check the same row when it is built.
- A new root field, or a new type an app can reach, needs a line in `apps/integrations/ai_assistant/app_access.py`.
