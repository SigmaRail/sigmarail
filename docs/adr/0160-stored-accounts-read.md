# 0160. One owner-only read serves the stored brokerage accounts, and it says nothing about strategies

- **Status:** Proposed ([#1659](https://github.com/SigmaRail/sigmarail/issues/1659), pull request [#1663](https://github.com/SigmaRail/sigmarail/pull/1663))
- **Date:** 2026-12-29
- **Context doc:** [contracts.md](../architecture/contracts.md), "GraphQL operations and SigmaRail MCP tools". This is the record [0019](0019-retire-vera-mcp.md) and the proposed [0056](0056-v1-scope-intraday-timing-and-snaptrade.md) ask for before broker data is served.
- **Need:** the owner, 2026-12-29: "Lets keep the Accounts as a separate page without the strategies deployed, we will maintain the Dashboard as the running strategies" ([#1659](https://github.com/SigmaRail/sigmarail/issues/1659#issuecomment-8202230775), [#1654](https://github.com/SigmaRail/sigmarail/issues/1654#issuecomment-8202231302)). This is not on the path to [#33](https://github.com/SigmaRail/sigmarail/issues/33) M3; that [quoted decision](https://github.com/SigmaRail/sigmarail/issues/1659#issuecomment-8202230775) is the owner's exception to [0066](0066-contract-changes-and-principles.md) rule 4 for this read. Nothing existing is removed, renamed or redefined.
- **Cost:** no new table. Each request makes up to seven ClickHouse reads under a 20-second limit. One backend setting, one line in `app_access.py`, and the sync command, which the Lead runs by hand.

## Decision

1. **One read.** `sigmarailAccounts(tenantId)` returns the stored accounts with their value at each market session, their cash and their holdings, and when each was last read from the brokerage. `accountId` is made for Studio and is never the brokerage's number.
2. **A stored copy.** The rows are the existing ClickHouse `broker_*` tables, a copy of what the brokerages report, brought up to date by `python -m sigmarail.broker_sync`. The read calls no account provider and writes nothing. It reads the base tables, not the older views over them, which turn a missing figure into 0.
3. **Nothing about strategies.** One strategy trades one account, and a strategy's performance comes from its own run records, never from these tables. The read has no deployment, strategy or run field. The Accounts page shows accounts and holdings only; the Dashboard shows the running strategies and reads no account row.
4. **Unknown reads unknown.** A figure that isn't stored or can't be worked out from what is stored is null, never 0. An account not in US dollars has no sessions and no cash figure. An option, a holding in another currency and a holding with no price have no value.
5. **Names** ([0021](0021-reuse-source-field-names.md)). A field that carries a stored column has the column's name, in the schema's spelling; a worked-out field has its own name and its formula in its description.

   | Field | Is | Was |
   |---|---|---|
   | `name`, `symbol`, `paper` | `broker_accounts.name`; the position's symbol; `is_paper`, or a paper tier | same |
   | `institutionName` | `broker_accounts.institution_name` | `broker` |
   | `snapshotAt` (answer and account) | the newest `snapshot_at` of the positions and balances read | `syncedAt` |
   | `sessions.totalEquity` | `broker_equity_daily.total_equity` | `sessions.value` |
   | `cashOutsideHoldings` | `broker_balances.cash` minus the value of the holdings the brokerage marks `cash_equivalent`, which that figure already contains | `cash` |
   | `holdings.ret1d` | the existing `ret_1d`: adjusted close on `priceDate` over the session before, minus 1; null unless `priceSource` is `closeunadj` | `today` |
   | `holdings.value`, `cost` | `units` times the price `priceSource` names; `units` times `average_purchase_price` | same |
   | `sessions.netDeposits`, `spyClose`, `supported`; `pricedOn`; `boughtOn`, `spyCloseAtBuy`, `yearlyDividends` | worked out, as their descriptions say; the last three are null until stored | same |
6. **Each holding says which price valued it.** `priceSource` is `closeunadj` (SigmaRail's stored unadjusted close) or `brokerage` (`broker_positions.price`, used only when no close is stored), and null when the holding has no value. `priceDate` is the session of that close, or the New York date of the snapshot the brokerage's price came with.
7. **`supported`** says whether a session's `totalEquity` is within 1% of the value rebuilt from the account's own activities and holdings. The page shows no return across a session that is not supported or whose `netDeposits` is null.
8. **Who may read.** The rows have no person or workspace, so they belong to the one workspace named in `SIGMARAIL_ACCOUNTS_TENANT_ID`, and only an owner of that workspace is served them. Anyone else gets a `refusal` sentence and no accounts. With the setting empty, nobody is served. A failed read is an error, not an empty list.
9. **0019 stays in force; two parts are not built.** The Apollo MCP operation is not built ([#1667](https://github.com/SigmaRail/sigmarail/issues/1667)): until it is, the field is closed to connected apps, one more field in [0146](0146-connected-app-permissions.md) rule 6's list. The sync is a command the Lead runs by hand, not yet the scheduled Compose service 0019 requires ([#1668](https://github.com/SigmaRail/sigmarail/issues/1668)).

## Why

The owner separated the two questions: what the accounts hold, and how each strategy is doing. Serving account rows with no strategy field keeps a strategy's result from ever being read off an account that also holds positions bought by hand. Serving only stored rows, with their time, means the page never claims a figure is current.

Rejected: a deployment field on a holding, which no stored row can fill; and a combined total of accounts and strategies on the Dashboard.

## Consequences

- The fields are renamed to rule 5's list, and rule 6's two fields added, before this pull request merges. The holding field `deploymentId` is gone.
- A person's accounts and settings of their own, and an account for anyone but that one owner, wait for [#1664](https://github.com/SigmaRail/sigmarail/issues/1664).
- Studio's Private setting, which hides amounts on the page, is kept in the browser. It is not part of this contract: the read always serves the figures to the person allowed to see them.
- Both unbuilt parts are listed in [contracts.md](../architecture/contracts.md#known-gaps-between-records-and-code). A new field of this read is an addition under 0066. Linking an account to a strategy needs its own record.
