# 0160. One owner-only read serves the stored brokerage accounts, and it says nothing about strategies

- **Status:** Proposed ([#1659](https://github.com/SigmaRail/sigmarail/issues/1659), pull request [#1663](https://github.com/SigmaRail/sigmarail/pull/1663))
- **Date:** 2026-12-29
- **Context doc:** [contracts.md](../architecture/contracts.md), "GraphQL operations and SigmaRail MCP tools". This is the record [0019](0019-retire-vera-mcp.md) and the proposed [0056](0056-v1-scope-intraday-timing-and-snaptrade.md) ask for before broker data is served.
- **Need:** the owner, 2026-12-29: "Lets keep the Accounts as a separate page without the strategies deployed, we will maintain the Dashboard as the running strategies" ([#1659](https://github.com/SigmaRail/sigmarail/issues/1659#issuecomment-8202230775), [#1654](https://github.com/SigmaRail/sigmarail/issues/1654#issuecomment-8202231302)). This is not on the path to [#33](https://github.com/SigmaRail/sigmarail/issues/33) M3, so accepting it is the owner's exception to [0066](0066-contract-changes-and-principles.md) rule 4. Nothing existing is removed, renamed or redefined.
- **Cost:** no new table. Each request makes up to seven ClickHouse reads under a 20-second limit. One backend setting, one line in `app_access.py`, and the sync command, which the Lead runs by hand.

## Decision

1. **One read.** `sigmarailAccounts(tenantId)` returns the stored accounts: per account an ID made for Studio (never the brokerage's number), its name, brokerage, whether it is a paper account, its value at each market session, its cash and its holdings. It returns `syncedAt` for the whole answer and for each account, and `pricedOn`, the session whose stored closes value the holdings.
2. **A stored copy.** The rows are the existing ClickHouse `broker_*` tables, a copy of what the brokerages report, brought up to date by `python -m sigmarail.broker_sync`. The read calls no account provider and writes nothing. It reads the base tables, not the older views over them, which turn a missing figure into 0.
3. **Nothing about strategies.** One strategy trades one account, and a strategy's performance comes from its own run records, never from these tables. The read has no deployment, strategy or run field. The Accounts page shows accounts and holdings only; the Dashboard shows the running strategies and reads no account row.
4. **Unknown reads unknown.** A figure that isn't stored or can't be worked out from what is stored is null, never 0. An account not in US dollars has no sessions and no cash figure. An option, a holding in another currency and a holding with no price have no value.
5. **What the read works out,** from stored rows only: a holding's value (shares at the last sync times the stored close of `pricedOn`, or the brokerage's own price when no close is stored), its return on `pricedOn`, cash outside cash-like funds, each session's deposits minus withdrawals, and `supported`: whether the stored value is within 1% of the value rebuilt from the account's own activities and holdings. The page shows no return across a session that is not supported or whose deposits are unknown.
6. **Who may read.** The rows have no person or workspace, so they belong to the one workspace named in `SIGMARAIL_ACCOUNTS_TENANT_ID`, and only an owner of that workspace is served them. Anyone else gets a `refusal` sentence and no accounts. With the setting empty, nobody is served. A failed read is an error, not an empty list.
7. **Closed to connected apps, as built.** The field is in `CLOSED_QUERY_FIELDS` ([0146](0146-connected-app-permissions.md)) and has no Apollo operation. 0019 says broker data is exposed through Apollo MCP operations, and [principle](../architecture/principles.md) 8 says a capability the MCP can't reach isn't done. This record does not decide that: it is one question for the owner before acceptance.

## Why

The owner separated the two questions: what the accounts hold, and how each strategy is doing. Serving account rows with no strategy field keeps a strategy's result from ever being read off an account that also holds positions bought by hand. Serving only stored rows, with their time, means the page never claims a figure is current.

Rejected: a deployment field on a holding, which no stored row can fill; and a combined total of accounts and strategies on the Dashboard.

## Consequences

- The holding field `deploymentId`, always null and asked for by no client, is removed before this pull request merges.
- A person's accounts and settings of their own, and an account for anyone but that one owner, wait for [#1664](https://github.com/SigmaRail/sigmarail/issues/1664). The sync has no schedule yet.
- Studio's Private setting, which hides amounts on the page, is kept in the browser. It is not part of this contract: the read always serves the figures to the person allowed to see them.
- A new field of this read is an addition under 0066. Linking an account to a strategy needs its own record.
