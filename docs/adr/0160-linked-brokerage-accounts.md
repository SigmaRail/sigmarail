# 0160. Linked brokerage accounts are read each night and kept in Postgres

- **Status:** Proposed (#1659)
- **Date:** 2026-12-29
- **Context doc:** [contracts.md](../architecture/contracts.md), "Surfaces". This is the record [0019](0019-retire-vera-mcp.md) asks for before broker data has code here.
- **Need:** a person sees every linked account's value and holdings, held through a strategy or not ([#1659](https://github.com/SigmaRail/sigmarail/issues/1659), [owner's decision](https://github.com/SigmaRail/sigmarail/issues/1659) of 2026-12-29: every holding is tracked).
- **Cost:** four Postgres tables: per account, one row a day, one per position a day and one per transaction. One Compose service, off by default. No ClickHouse table and no populate time.

## Decision

1. **Storage.** Accounts, account days, positions and transactions are four tables in `apps/sigmarail_bridge`, in Postgres. Nothing is written to ClickHouse. The old `broker_*` tables stay as they are, unserved.
2. **Who can read a row.** Every row has a tenant and an `owner_user`. Only that person, in that tenant, is served it. Every read goes through `visible_to(tenant, user)`.
3. **The nightly read.** A backend command tries in the evening and again the next morning before the open, on market sessions. Alpaca's market calendar gives the session, its close and the next open.
   - A day is saved only when the broker data's `as_of` is at or after that session's close and before the next open. Its value, cash and positions are saved together or not at all.
   - The first saved day is kept; a later try never changes it.
   - A day is `missing`, with a reason code and no values, only when the morning try fails too. A missing day may still be filled before the next open.
   - Each account is read on its own. The command exits non-zero when any account is not saved, and prints counts and reason codes only.
4. **Transactions** are saved beside the day, not as part of it, because they arrive a day late and can be read again. If they fail, the day's values are still saved; the account keeps the reason, and the command exits non-zero.
5. **Source fields.** SnapTrade's own names and values are kept, a transaction's `type` and signed `amount` included. One parser reads them. A response with an unexpected shape saves nothing from it, and is never logged.
6. **Read only.** The client is a small signed HTTP client with four fixed reads: accounts, balances, positions and transactions. SigmaRail has no code that orders, connects or refreshes through SnapTrade.
7. **Credentials.** The SnapTrade settings file stays where it is on the host. Compose mounts it read-only, as a secret, into this one service; an environment variable gives its host path. Its values never reach the database, a log or an error text.
8. **How it will be served.** The backend's GraphQL, and one Apollo MCP operation on it, in the next pull request of #1659. Studio reads the same field.

## Why

The rows are one person's private data. Postgres already holds tenant and owner for everything a person has; the ClickHouse tables have no tenant and sit in the shared market database. A service apart from `data-updater` keeps running while staging loads are on hold.

Rejected: SnapTrade's SDK, a new dependency that includes the order and connection calls; and the calendar in ClickHouse, which stops when the nightly load does.

## Consequences

- SnapTrade gives a new account `id` when a connection is deleted and made again, so that account starts a new history.
- Account numbers are not saved. The accounts read doesn't give the institution's name, only its id.
- A day with no row at all (the service was off) reads as missing. It can't be read later.
