# 0134. The populate finds stale pieces by write time first, and confirms them by fingerprint

- **Status:** Proposed. Rules 3–5 redefine `built_at`, `code_fp` and the deletion of removed and orphaned pieces, so the owner's yes is needed before acceptance ([0066](0066-contract-changes-and-principles.md)).
- **Date:** 2026-12-20
- **Context doc:** [populate-lineage.md](../architecture/populate-lineage.md) sections 2, 4–6. Amends [0068](0068-lineage-fingerprints.md) rules 2, 5 and 7, and [0127](0127-lineage-work-table.md) rules 1, 2 and 6. Keeps 0068 rules 1, 3, 4, 6 and 8–11. Issue [#1326](https://github.com/SigmaRail/sigmarail/issues/1326): every number here comes from it, measured on staging on 2026-12-20 with `max_memory_usage` at 2 GB and 4 threads.
- **Need:** the owner asked for a stale-piece check "that is correct and compute optimized in the first place", checked with real queries. Today's check fails on memory for `screener_price_tech_daily` (134.6M rows read, 4.2 GB, code 241 three times). That blocks the nightly populate ([#1318](https://github.com/SigmaRail/sigmarail/issues/1318)).
- **Cost:** no new table or column. The issue's time-comparison query read 4.9M rows (0.55 GB) in 1.3 s on `screener_price_tech_daily`, 2.3M rows (0.12 GB) on `daily_metrics_derived`, and 2.9M rows (0.22 GB) on `relative_strength_base`. Its anti-join for new pieces read 4.5M rows in 0.6 s on `daily_metrics_derived`. Not measured: everything else (rule 7). One `lineage_work` row is added per pass-1 candidate, and those rows are never deleted.

## In short

Each night the populate finds the stored pieces that are out of date, and rebuilds only those. Today it compares every piece with every source piece it reads. On the largest table that runs out of memory. The new check first asks a cheap question: was anything this piece reads written since the piece read it? Only the pieces that answer yes get today's exact comparison. Removing a piece now leaves a mark, so removals are seen too. The work then follows the number of pieces and what changed.

## Decision

1. **Pass 1 finds candidates from `build_state` alone.** It never joins a piece against its source pieces. A removal mark (rule 4) counts as a row only in this pass.
   - `new`: an expected piece with no row, or with a removal mark (found by anti-join).
   - `orphan`: a recorded piece, not a removal mark, that is no longer expected.
   - `code`: `code_fp` differs (rule 5).
   - `written`: an input piece's `built_at` is at or after the piece's. Inputs come from 0068 rule 4's window (lookback and lookahead, bounded or `all`), as window maxima of write times. They are: the same ticker's pieces and each benchmark's pieces of a per-ticker source; the date pieces of a date or `by: date` source; and the latest write of a source read whole.
   - `self` (for `self_reach`): the recorded self input differs from the previous piece's fingerprint. This compares fingerprints within the target's own state, not times.
2. **Pass 2 checks the `written` candidates exactly.** It runs 0068 rule 5's comparison, with column-set fingerprints and causes, and reads source state only for the candidates' tickers, benchmarks and date windows. A candidate it finds current is restamped: its row is written again unchanged, with `built_at` set by rule 3. A restamp works like a rebuild whose result is identical, which happens today.
3. **`built_at` is the time taken just before the read that produced the row's inputs.** For a build, that is the read in step 1 (0068 rule 7). For a restamp, it is pass 2's read. For the rollover input rewrite, it is that rewrite's read. Rows with no inputs (source pieces, merged year pieces) keep the insert time. Any write that lands after the read is therefore at or after the reader's time, and pass 1 flags it. This holds whether or not the writer held the populate lock: the source-only fingerprint run, the plain populate path and the audit do not hold it today. A same-millisecond tie can cost one more confirm, but never a missed piece.
4. **A removal leaves a mark.** When a piece's rows are gone, its state row is kept with `fp` = 0. That value is not the empty fingerprint, which is still used for pieces built with no rows, and those keep counting as found and current.
   - The mark is written once: when a source piece vanishes outside any year piece, when a piece is orphaned, and when a date piece is no longer found. A key that already holds a mark is not written again. Before a chunk, the date pieces it may rewrite are marked, not deleted. The refresh treats a mark as missing.
   - Outside pass 1, a mark counts as absent: it is left out of expected pieces, input sums and the self previous piece. Absent is how today's check sees a deleted row, so recorded inputs do not change.
   - Rule 11 still deletes month pieces merged into a year piece, including the rows next to an orphan that overlap a merged year. The audit still deletes. A rollover is not a removal.
   - Bound: at most one mark per piece key that lost its rows. The mark is replaced when the key is built again.
5. **`code_fp` hashes the view's `SELECT` and its lineage declaration** (sources, `grain`, `lookback`, `lookahead_sessions`, `benchmarks`, `reads`, `by`). Today a declaration change is found only through changed input sums. Under this rule it rebuilds the whole table, which is never fewer pieces than today's check would rebuild. The build that ships this rule rewrites each current piece's `code_fp` to the new form, keeping its `built_at`.
6. **Callers.**
   - Planning, `stale_counts`, `all_current` and `--plan` use pass 1 and then pass 2. Pass 1 inserts a survey round into `lineage_work` (`chunk_no` 0). Pass 2 reads that round and inserts the next one. Self-reach rounds work the same way, on the previous round's tickers.
   - Step 1 and `_record_self_inputs` use pass 2's form, limited to the chunk's tickers.
   - `_rewrite_inputs` uses the same form in ticker slices numbered as chunks (0127 rule 9), after the year merge.
7. **Gates before the current check is removed.**
   - (a) CI `test_staleness_agreement`, on synthetic pieces. Both checks must give the same stale pieces and causes for: a removed source piece, a piece built empty, a `by: date` source, a bounded lookback, `lookahead` bounded and `all`, a benchmark, `self_reach` with its cascade, an identical rewrite, a source written during its reader's build with and without the lock, a stop after the pre-chunk mark, the date-piece refresh, year-end rollover, the audit, and `table` and `ticker` pieces. For a code or declaration change, the new check gives a superset. On the next run, a restamped piece is not a candidate, and a mark is not written again.
   - (b) On staging, for every transform, including `screener_price_tech_daily` once its rebuild is done: first, one current-check run in ticker slices clears the removals made before rule 4. Then no piece may differ between the checks, with orphans compared by anti-join.
   - (c) At 2 GB and 4 threads, pass 1 completes for every table. For the three measured tables, it reads no more than the figures in Cost.
   - Not measured, and each must be measured on staging before replacement: pass 1's `new`, `orphan`, `code`, window, benchmark, date and self parts on every table; pass 2, restamps and the readers' confirms that restamps cause, on a normal night; step 1; the rollover rewrite; the count of marks; and the growth of `lineage_work` rows. Each must read in proportion to its candidates or its chunk.

## Why

- **Time alone is not enough.** A rebuild writes its state row even when the content is the same, which would discard early cutoff and column-level reads (0068 rule 6).
- **The exact comparison alone is too costly.** It costs pieces times source pieces: 9.4M rows per quarter of tickers on `daily_metrics_derived`, where the time comparison read 2.3M for all tickers. On that table, the time comparison found 234 of the current check's 240 `input` pieces and no extra ones. The 6 it missed were removals, which leave no write today (rule 4).
- **Without restamps, work would creep back.** A candidate cleared without a restamp would recur every night until rebuilt, and identical upstream rewrites would keep adding to that set.
- **A checked-at column adds a column** and a second clock for each row.
- **The restamp is safe.** Its read-time stamp cannot hide a later write. Self inputs compared by fingerprint cannot chain along a ticker. Readers in later nodes confirm once, within the same run.
- **A distinct mark stays exact.** It keeps pieces that were built empty apart from removals, and it keeps recorded inputs as they are.

## Consequences

- 0068 rule 2: `build_state` keeps removal marks; `built_at` and `code_fp` are as rules 3 and 5 here. Rule 5: stale pieces are found by rules 1 and 2 here; orphans and vanished pieces get marks instead of being deleted. Rule 7: pre-chunk date pieces are marked. 0127 rules 1, 2 and 6 change as rule 6 here describes.
- The `built_at` and `code_fp` comments in `211-schema-build_state.sql` change with the build, with `build.py --write-lock` in the same commit.
- `--plan` keeps its causes, and counts the candidates that pass 2 cleared and the marks separately.
