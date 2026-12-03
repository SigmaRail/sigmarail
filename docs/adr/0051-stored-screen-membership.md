# 0051. Screen membership is stored for every session, keyed by the query's mask hash

- **Status:** Proposed
- **Date:** 2026-12-02
- **Context doc:** [strategy-expression-architecture.md §4.4 Queries](../architecture/strategy-expression-architecture.md#44-queries). Builds on 0002, 0003, 0014, 0031, 0032, 0034, 0039 and 0047. Issue #257.

## Decision

1. **A screen is a mask over the screener.** For each session, a version 3 query's `where`, `order_by` and `limit` select a set of tickers from `screener_price_tech_daily`. A saved screen and a strategy's Universe query are the same object (§4.4), so they share one mask.
2. **Identity.** `screen_hash` is the sha256 of the canonical JSON of `from`, `where`, `order_by` and `limit`. Before hashing, `defs` are inlined and each `param` is replaced by its value. `fields` are left out, because they don't change who is a member. Two documents whose masks are equal share stored rows.
3. **Storage.** `screen_membership (screen_hash, date, ticker, position)`, where `position` is the ticker's 1-based place under `order_by` on that date. `screen_registry` holds one row per hash: the normalised mask, the `sql_hash` it was built with, the first and last stored session, and the saved screens and strategy revisions that use it. Feature values are not copied. Readers join the screener row of the same date and ticker.
4. **One statement per range.** SigmaRail core lowers the mask for a date range with the semantics of the per-date statement (0018): `rank` is partitioned by date, `limit` becomes `row_number()` over each date, and history nodes keep their per-ticker windows (0039). A test checks that the range statement and the per-date statement return the same members on sampled dates.
5. **Backfill, append and refresh.** Saving a screen or strategy revision with a new hash queues one backfill over the screener's full history. The nightly populate then appends the new sessions for every registered hash. Membership is a date-scoped transform (0032): restatements refresh it from the earliest action date. When the compiled `sql_hash` for a stored hash changes, its rows are rebuilt.
6. **Runs are unchanged.** A run's capture still executes its own query and keeps its own copy (0014). Universe rules and held non-members (0041) belong to the run, not the mask.

## Why

`universe_history` re-runs the whole query once per sampled session: by default 60 sessions, evenly spaced by index (`universe_v3_results.py:69-75`, `:168-212`). On a 29-year window, 60 single days stand in for about 7,300 sessions, and sector shares change with whichever days happen to be picked. The schema 2 path grouped every session in one scan (`universe.py:415-452`), but it dropped `limit`, so its members were not the members a run captures. A stored mask computes every session once, with the run's exact semantics, and every chart, comparison and metric reads the same rows.

The key is the mask, not the compiled SQL text. `sql_hash` leaves out parameter values and changes when lowering changes. Hashing the mask means two strategies with equal filters share their history, and `sql_hash` records which compiler built the rows.

## Consequences

- Spec gains the canonical mask and its hash. Core gains range lowering. The warehouse gains two tables and a populate step. The backend registers hashes when a screen or revision is saved.
- Saved screens are stored as version 3 queries. The two schema 2 screens stay read-only history (0025).
- A query that compares an adjusted price level with a constant is not scale-invariant. 0032 rule 4 applies to it, so a restated ticker refreshes that mask's full history.
- Backfills and the first deployment write to production ClickHouse, and each one needs the owner's approval (AGENTS.md).
