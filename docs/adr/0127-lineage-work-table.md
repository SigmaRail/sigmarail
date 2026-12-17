# 0127. The populate's work set lives in a ClickHouse table, and Python names chunks by number

- **Status:** Proposed
- **Date:** 2026-12-17
- **Context doc:** [populate-lineage.md](../architecture/populate-lineage.md) sections 4–5, edited by this PR to match. Amends [0068](0068-lineage-fingerprints.md) rule 9 (who plans chunks); keeps rules 1–8 and 10–11.
- **Need:** owner, 2026-12-17, after the `ema_daily` rebuild for [0126](0126-emas-leave-daily-and-weekly-metrics.md) failed with `TOO_BIG_AST` on a staleness re-check that inlined about 7,000 pieces: "i definitly do not want pytohn building huge queries of 7000+values and trying to send that to clickhouse. this should be part of the x_form itself or some sort of clickhouse tooling". Asked whether a 2,000-ticker `scope_tickers` parameter is acceptable: "No it is not, I want to go with C". On the open questions: "chunk planning move fully into SQL", work rows kept "indefinitely", and "the plain populate path should switch in the same change".
- **Cost:** one `lineage_work` table, about one row per stale piece a run builds (the 0126 rebuild: about 550k rows; a normal night: tens of thousands), kept indefinitely, a few hundred MB a year compressed. Twelve scoped transform views change about 55 `scope_all`/`scope_tickers` filters (`screener_price_tech_daily` alone has 10). The populate driver is rewritten around chunk numbers: planning (`plan_chunks`, all three paths), the transform call, delete, fingerprint, re-checks, self-input record, self-reach rounds, the memory retry's first step and the plain path, which today scopes its own ticker batches and becomes a new design on the same table. Estimate: about a week, with a parity test. Populate time is not expected to change; measured on `ema_daily` before merge.

## Decision

1. **Work table.** `lineage_work` holds one row per piece a run will build: `build_id`, `target`, `round`, `ticker`, `period_start`, `period_end`, `cause`, `chunk_no`, `chunk_start`, `chunk_end`, `planned_at`, and `done_at` (set when the piece's state row is written). It is ordered by `(build_id, target, round, chunk_no, ticker)`. Rows are never deleted by the populate.
2. **Planning is SQL.** The staleness query's result goes into `lineage_work` with `INSERT … SELECT`, and chunk numbers are computed in that statement with window functions: scoped per-ticker targets group tickers by stale span, cut each span into the target's `chunk_size` and batch tickers by `ticker_batch`; unscoped per-ticker targets merge spans with no gap and run every ticker; date-grain targets merge ranges across gaps of up to `DATE_GAP_DAYS`. These are today's `plan_chunks` rules, unchanged. Python reads back one summary row per chunk (number, dates, piece and ticker count) and nothing else.
3. **Python passes numbers, never lists.** Every query that acts on a chunk reads its scope from the table by `(build_id, target, round, chunk_no)`: the transform, the delete of keys no longer produced, the fingerprint, the post-chunk staleness re-check and the self-input record. A parameterized view `lineage_chunk(build_id, target, round, chunk_no, parts, part)` returns the chunk's tickers and pieces, so each consumer reads it the same way.
4. **Transforms read their scope from the work table.** The `scope_tickers` and `scope_all` parameters are removed. A scoped view filters `ticker IN (SELECT ticker FROM lineage_chunk(…))`.
5. **Memory retries split by hash.** The first retry step, halving a chunk's tickers, becomes `parts` = 2, 4, … with `cityHash64(ticker) % parts = part`, so a retry adds no list. The later steps stay as they are: shorter date ranges down to one day, then waits of 30, 60 and 120 seconds, and the same waits for the driver's own reads, deletes and state writes.
6. **Self-reach rounds** (`self_reach`, 0126 rule 6) insert the next round's pieces with `INSERT … SELECT`: the staleness query, restricted to tickers in the previous round's rows, decides which are stale by fingerprint as today. `done_at` is never used to decide staleness.
7. **The plain populate path uses the same table.** A run without `--lineage` inserts its pieces into `lineage_work` from the source tickers and dates, and runs through the same chunk path. One way to scope a transform remains.
8. **No query text grows with the work.** A query the populate sends carries at most a fixed number of values; a CI test fails a query above a fixed size.

## Why

The plan lives where the data is. Sending the work set back as SQL text or parameters made query size grow with the stale set, and the 0126 rebuild hit ClickHouse's AST limit at about 7,000 pieces. Raising the limit or encoding the list more compactly (#1276) moves the ceiling without removing it. Deriving a chunk from the rows it wrote misses pieces that produced no rows, and still leaves the transform's ticker list. Keeping the rows indefinitely makes each run's plan inspectable after the fact: which pieces were stale, why, and when each finished.

## Consequences

- 0068 rule 9 reads: detection, planning and computation are SQL; Python orders transforms, runs chunks by number and retries.
- #1276, still open, is closed unmerged when this record is accepted. The `keys=` argument of `query_staleness` is removed when the build lands.
- `plan_chunks` tests become ClickHouse tests; a parity test checks the SQL plan against the Python plan on synthetic pieces before the Python code is deleted.
- A crash leaves `done_at` empty on unfinished pieces; the next run plans afresh from `build_state` (0068 rule 7), so the table is a record, not a source of truth.
- The 0126 `ema_daily` and `ema_weekly` rebuild waits for this change.
