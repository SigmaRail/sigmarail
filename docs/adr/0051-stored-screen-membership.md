# 0051. Screen membership is stored for every session, keyed by the query's mask hash

- **Status:** Accepted (2026-12-02, #258), by the Lead (ADR 0048); partly deferred by 0064; the read-only exception for two schema 2 screens ended by [0113](0113-one-v3-query-for-screener-and-universe.md)
- **Date:** 2026-12-02
- **Amended:** 2026-12-05 (#339), rule 3: references move from the registry row to `screen_refs`
- **Context doc:** [strategy-expression-architecture.md §4.4 Queries](../architecture/strategy-expression-architecture.md#44-queries). Builds on 0002, 0003, 0014, 0018, 0031, 0032, 0034, 0039 and 0047. Issue #257.

## Decision

1. **A screen is a mask over the screener.** For each session, a version 3 query's `where`, `order_by` and `limit` select a set of tickers from `screener_price_tech_daily`. A saved screen and a strategy's Universe query are the same object (§4.4), so they share one mask.
2. **Identity.** `screen_hash` is the sha256 of the canonical JSON (sorted keys, compact) of `from`, `where`, `order_by` and `limit`. Before hashing:
   - `defs` are inlined, `metric` refs are resolved to their screener field, and each `param` is replaced by its value;
   - the compiler's implicit `ticker asc` tie-break is appended when the last key isn't `ticker`.

   `fields` are left out, because they don't decide membership. The order of `all`/`any` operands is not normalised, so equal masks written differently don't share rows.
3. **Storage.** `screen_membership (screen_hash, date, ticker, position)` stores the rows kept after `limit`. `position` is each row's 1-based place under `order_by`, including the tie-break. `screen_registry` holds one row per hash, with these columns:
   - the normalised mask;
   - the `sql_hash` of the range statement that built it;
   - its refresh grain (rule 6);
   - its first and last stored session, the span of valid rows.

   `screen_refs (screen_hash, ref, run, referenced)` holds one row per reference: each saved screen, strategy revision and run that uses the mask (rule 5). Only the backend writes reference rows, and it writes nothing else. Only populate writes the registry's spans. A writer that rewrote the whole registry row could otherwise put back a span that populate had just shrunk before a screener rewrite, or drop a reference added meanwhile.

   Feature values are not copied. Readers join the screener row of the same date and ticker.
4. **One statement per range, defined by the per-date statement.** SigmaRail core lowers the mask over a date range (0018). On every date, its result must equal what `query_to_sql` returns for that `as_of`:
   - `rank` is partitioned by date over the rows that pass `where` (0034);
   - `limit` becomes `row_number()` over each date;
   - a history node is unknown wherever the per-date warm-up window (`history_from`) holds too few sessions (0039).

   Tests compare the two statements on every date of a synthetic fixture, and on sampled production dates.
5. **Registration.** A hash is registered for each saved screen, for the current revision of each saved strategy, and for every revision that has run. A hash that no saved screen or current revision references is dropped 30 days after the last one stopped referencing it. A hash that a run references is never dropped.
6. **Backfill, append and refresh.** A newly registered hash queues one backfill over the screener's full history. Updates then follow the screener's own rows:
   - **New sessions:** the nightly populate appends them for every registered hash.
   - **Screener rewrites:** any refresh, rebuild or schema change that rewrites screener rows recomputes every mask on the dates it rewrote, plus the following 504 sessions for masks with history nodes.
   - **Restatements:** the compiler gives each mask a grain (0032).
     - A mask is `ticker` grain when a value with a price basis reaches one of these:
       - a comparison with a constant;
       - an arithmetic step with a constant;
       - a `rank`;
       - an `order_by` key.
     - Comparisons and ratios between values of the same basis are scale-invariant.
     - A `date` grain mask refreshes from the earliest action date.
     - A `ticker` grain mask refreshes its full history.
   - **Compiler changes:** a mask whose range `sql_hash` changes is rebuilt.
   - **Timings:** the nightly run logs each mask's refresh time, so the cost of full-history masks shows. A cap can follow if those timings call for one.
7. **Runs are unchanged.** A run's capture still executes its own query and keeps its own copy (0014). Universe rules and held non-members (0041) belong to the run, not to the mask.

## Why

`universe_history` re-runs the whole query for each of 60 sessions by default, evenly spaced by index (`universe_v3_results.py:27`, `:69-75`, `:168-212`). On a 29-year window, 60 single days stand in for about 7,300 sessions, and sector shares change with whichever days happen to be picked. The schema 2 path grouped every session in one scan (`universe.py:405-452`), but it compiled without `limit` or ordering, so its members were not the members a run captures. A stored mask computes every session once, with the run's own semantics, and every chart, comparison and metric reads the same rows.

The key is the mask, not the SQL text. `sql_hash` leaves out parameter values and changes whenever lowering changes. Hashing the mask lets equal filters share history, and `sql_hash` records which compiler built the rows.

## Consequences

- Spec gains the canonical mask, its hash and the grain classification. Core gains range lowering. The warehouse gains two tables and a populate step after the screener. The backend registers hashes on save.
- `WorkspaceScreen.spec` is unversioned today (`models.py:22-52`). It gains a spec version, and only version 3 queries are registered. The two schema 2 screens stay read-only history (0025).
- Each backfill, and the first deployment, writes to production ClickHouse and needs the owner's approval ([`working-rules.md`](../architecture/working-rules.md), "Development cycle", moved from `AGENTS.md`).
