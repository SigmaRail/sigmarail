# 0143. The backend streams a large query result as a file, through a signed five-minute link that only the person who asked can open

- **Status:** Accepted (2026-12-24), [the owner's decision](https://github.com/SigmaRail/sigmarail/issues/1435#issuecomment-8039157800). Not built; the build waits for the owner's word
- **Date:** 2026-12-24
- **Context doc:** [system-architecture.md](../architecture/system-architecture.md) §1–2. Applies [0029](0029-application-boundaries.md), [0066](0066-contract-changes-and-principles.md) and [principles](../architecture/principles.md) 6 and 8. Issue [#1435](https://github.com/SigmaRail/sigmarail/issues/1435); related [#1159](https://github.com/SigmaRail/sigmarail/issues/1159).
- **Need:** owner request, 2026-12-23, [quoted on #1435](https://github.com/SigmaRail/sigmarail/issues/1435#issuecomment-8039157800): "Parquet/CSV downloads through the SigmaRail MCP". It is not on the path to #33 M3, so accepting this record does not queue a build: that needs the owner's word, and before M3 an exception to [0066](0066-contract-changes-and-principles.md) rule 4.
- **Cost:** no new table and no stored files. One row of a few KB per download in the existing action log, and one new action type there (`EXPORT`). One MCP tool, one backend route and one gateway route to maintain. While it runs, an export shares ClickHouse with Studio, backtests and the nightly load.

## Decision

1. **No separate container.** The backend checks the request and streams the file. This is revisited only if a measured export slows Studio.
2. **The request is a GraphQL mutation and MCP tool**, `RequestSigmaRailQueryExport`: tenant, a `DataQueryV1` and a format (`parquet`, or `csv` as gzip). It accepts no SQL. The file's columns are the query's `select` and `computed` fields. The query's own `limit` (at most 1,000) is not applied, and the tool says so.
3. **It counts before it offers a link.** No rows, or more rows than the cap, is refused with a code and the count. Otherwise it returns the link, its expiry and the expected row count. A link over 8,000 characters is refused before the count, with its own code and advice to shorten the filter or split the fields; nothing is stored as a way round.
4. **The link is a signed token that carries the request, and expires 5 minutes after it is issued.** It holds the user, tenant, export number, format and compressed query. Django's own signer makes and checks it, with a key derived for exports only, so a login token is refused as a link and a link is refused as a login. It is signed, not encrypted: anyone holding it can read the query and the internal user and tenant numbers, but no data, email or secret.
5. **Only the person who asked can download.** The link is not enough by itself: the download also needs a sign-in, and it must be the same user the link names.
   - **In a browser,** the link goes through the Tailscale sign-in the MCP already uses. That sign-in page answers only devices on the owner's own Tailscale network, and recognises the person from the device, so there should be nothing to type. Anyone else is refused.
   - **A script or MCP client** sends its own SigmaRail MCP sign-in in the request header, never in the link. The gateway checks it as it checks every MCP call.
   - The sign-in is never put in the link, because links end up in chat history, browser history and server logs.
   - Nothing new is stored: the few minutes of sign-in state sit in a signed browser cookie.
6. **The download route does one thing:** check the signature and age, check the sign-in (rule 5), check again that the user is active, in the tenant and allowed to export, run the query from the link with the read-only account, and stream. The link uses the MCP's own public address, where `mcp-gateway` relays that one path. Both servers log full addresses today, so this path is logged without its token. A `HEAD` request runs nothing.
7. **Starting limits are server settings, not Spec fields:** 2,000,000 rows, 500 MB (a query can select 100 fields, so rows alone don't bound the size), 10 minutes, one export at a time across the server, and 2 threads and 2 GB of memory in ClickHouse. If the ClickHouse account can't set these limits, the export is refused. "One at a time" is a Postgres advisory lock on a connection opened for that download; a second download is told one is running. Postgres frees the lock when the connection closes, even after a crash.
8. **Who may export is a role permission, like every other right in a tenant.** One new permission code sits beside the existing ones. A tenant's owner role holds it automatically, and an administrator grants it to other roles in the existing roles settings. No person is named in code or in server settings.
9. **What is recorded:** one action log row, written before the first byte: user, tenant, query, format and start time, then rows, bytes and outcome at the end. It is written even where a tenant has action logging off (the default), and if it can't be written the download is refused. A row with no outcome means the download was cut off. Links that are never opened are not recorded.
10. **A client that can't sign in for the download,** such as an agent's sandbox, shows the link to the person, who opens it in a browser on one of their own devices. If neither can, the agent narrows the query and reads up to 1,000 rows at a time, as today. File bytes never go through an MCP result.
11. **Library code:** keep the encoder in `streaming_parquet.py`, without its Starlette responses and old names, and with tests. Remove `research_exports.py` (a local SQLite store with no tenant) and `signed_downloads.py`, which only it uses: that signer has no place for a query, and Django's does the same job, compresses, and is maintained for us.

## Why

| Option | For | Against |
|---|---|---|
| **Backend streams (chosen)** | Sign-in, tenants, the query compiler and Postgres are already there; nothing new to deploy | A download uses part of one of six web workers |
| Separate container | Isolates web memory and CPU | Another service, image and public route, with the same tenant checks repeated or shared. It does not reduce ClickHouse load, the scarcer resource |
| Stored file and signed link | Can resume; size and checksum known first | Needs a job queue, storage, cleanup and polling, and leaves copies of vendor data on disk |

**Why a signed link and not a ticket table.** The server keeps nothing between the request and the download, so there is no table, cleanup or stuck ticket, and a failed download can be retried with the same link. Two things are lost:

- **One use.** Until it expires, the person who asked can download the same result again. A leaked link is no use to anyone else (rule 5). A single link can't be withdrawn, but removing the user's permission stops all of theirs. If one use is wanted later, a five-minute marker in the Redis we already run gives it without a table.
- **A short link.** The query has to fit inside. Measured tokens: 332 characters for 5 fields, 947 for 20 fields with a join, 10 computed fields and a filter, 1,336 for 100 fields, 2,392 for 100 renamed fields with the same extras, and 3,064 for 100 fields with a 240-ticker list. A standard JWT was 37% to 84% longer, so it is not used. The gateway accepts about 64,000 characters and the backend more than 130,000.

0029 allows one application service. The request stays a GraphQL operation; only the bytes use a plain route, because GraphQL can't carry a file. With one export at a time, isolation buys little.

## Consequences

- Nothing is built by accepting this record.
- An agent whose program can't send its sign-in needs a person for the last step, which falls short of principle 8 for that client.
- Adds to the "GraphQL operations and SigmaRail MCP tools" surface; changes no Spec field. A Studio button is not included.
- The stream must be an async iterator. Under our server, Django reads a synchronous one fully into memory before sending it. The lock was tested with such a stream on three workers: it held across workers, and was freed after a finish, a client disconnect and a killed worker. It needs a direct Postgres connection, as now; a transaction-mode connection pooler would break it.
- A failure part-way leaves an incomplete file: Parquet won't open and gzip reports an early end. The expected row count is the other check. Downloads don't resume.
- **Assumed about licensing, not decided:** price and fundamental data come from paid vendors, and their terms may not allow passing files to other people. The platform does not enforce that: whoever grants the permission decides. Anyone who owns a tenant can export from it, as they can already query the same data 1,000 rows at a time.
- **Not verified:** that the browser sign-in passes without a prompt on each of the owner's devices, and how the gateway registers for it; which MCP clients can send their sign-in with a download; the vendors' terms; ClickHouse load, memory and file size for a real export (the limits are starting values, to measure before release); whether the live ClickHouse account may set limits; the longest link the public relay, chat clients and browsers accept, and whether an agent copies a long one exactly; how long the public relay holds a download open; whether a web worker's routine restart cuts a download; whether the owner wants downloads on devices outside their Tailscale network, which rule 5 refuses.
