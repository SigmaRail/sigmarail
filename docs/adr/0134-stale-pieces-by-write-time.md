# 0134. The populate finds stale pieces by write time first, and confirms them by fingerprint

- **Status:** Proposed. Rule 4 turns deletion of removed and orphaned pieces into empty pieces, so the owner's yes is needed before acceptance ([0066](0066-contract-changes-and-principles.md)).
- **Date:** 2026-12-20
- **Context doc:** [populate-lineage.md](../architecture/populate-lineage.md) sections 2, 4–6. Amends [0068](0068-lineage-fingerprints.md) rules 2, 5 and 7, and [0127](0127-lineage-work-table.md) rules 1, 2 and 6. Keeps 0068 rules 1, 3, 4, 6 and 8–11, and the meaning of `built_at` (the insert time). Issue [#1326](https://github.com/SigmaRail/sigmarail/issues/1326): every number here comes from it, measured on staging on 2026-12-20 with `max_memory_usage` at 2 GB and 4 threads.
- **Need:** the owner asked for a stale-piece check "that is correct and compute optimized in the first place", checked with real queries. Today's check fails on memory for `screener_price_tech_daily` (134.6M rows read, 4.2 GB, code 241 three times). That blocks the nightly populate ([#1318](https://github.com/SigmaRail/sigmarail/issues/1318)).
- **Cost:** no new table or column. Pass 1 as measured: `screener_price_tech_daily` read 4.9M rows (0.55 GB) in 1.3 s. `daily_metrics_derived` read 2.3M rows (0.12 GB), plus 4.5M rows in 0.6 s for new pieces. `relative_strength_base` read 2.9M rows (0.22 GB). Not measured: pass 2, restamps, the self comparison and empty pieces (rule 6).

## In short

Each night the populate finds the stored pieces that are out of date, and rebuilds only those. Today it compares every piece with every source piece it reads. On the largest table that runs out of memory. The new check first asks a cheap question: was anything this piece reads written since the piece was? Only the pieces that answer yes get today's exact comparison. Removing a piece now leaves a trace, so removals are seen too. The work then follows the number of pieces and what changed.

## Decision

1. **Pass 1 finds candidates from `build_state` alone.** It never joins a piece against its source pieces.
   - `new`: an expected piece with no row, or with an empty row (found by anti-join).
   - `orphan`: a recorded piece that is not empty and no longer expected.
   - `code`: `code_fp` differs.
   - `written`: an input piece's `built_at` is at or after the piece's. Inputs come from 0068 rule 4's window (lookback and lookahead, bounded or `all`), as window maxima of write times. They are: the same ticker's pieces and each benchmark's pieces of a per-ticker source; the date pieces of a date or `by: date` source; and the latest write of a source read whole.
   - `self`: for `self_reach`, the recorded self input differs from the previous piece's fingerprint. This is a comparison within the target's own state, not by time.
2. **Pass 2 checks the `written` candidates exactly.** It runs 0068 rule 5's comparison, with column-set fingerprints and causes, and reads source state only for the candidates' tickers, benchmarks and date windows. A candidate it finds current is restamped: its row is written again unchanged, with a `built_at` at least 1 ms after the newest input write that pass 1 saw. A restamp works like a rebuild whose result is identical, which happens today.
3. **Every write to `build_state` happens under the populate lock** (0068 rule 7). That includes the run that only fingerprints sources. A source that changes while its reader builds is fingerprinted at the next run, so its write is later than the reader's and pass 1 flags the reader.
4. **A removal is a write.** When a piece's rows are gone, its state row stays as an empty piece: `fp` and `fp_cols` are set to the existing empty fingerprint, written once.
   - Where: a vanished source piece outside any year piece, an orphan, and a date piece the refresh no longer finds. Before a chunk, the date pieces it may rewrite are written empty, not deleted. The refresh treats an empty date piece as missing.
   - An empty piece counts as absent: it is left out of expected pieces and of input sums. So pass 2 agrees with today's check, and recorded inputs don't change.
   - Rule 11 still deletes month pieces merged into a year piece, in source fingerprinting and in the merge, and the audit still deletes. A rollover is not a removal.
   - Bound: at most one empty row per piece key that lost its rows. It is replaced when the key is built again.
5. **Callers.**
   - Planning, `stale_counts`, `all_current` and `--plan` use pass 1 and then pass 2. Pass 1 inserts a survey round into `lineage_work`, and some of its pieces may never be built. Pass 2 reads that round and inserts the next one. Self-reach rounds work the same way, on the previous round's tickers.
   - Step 1 and `_record_self_inputs` use pass 2's form, limited to the chunk's tickers.
   - The rollover rewrite (`_rewrite_inputs`) uses the same form in ticker slices numbered as chunks (0127 rule 9).
6. **Gates before the current check is removed.**
   - (a) CI `test_staleness_agreement`, on synthetic pieces. Both checks must give the same stale pieces and causes for: a removed source piece, a `by: date` source, a bounded lookback, `lookahead` bounded and `all`, a benchmark, `self_reach` with its cascade, a code change, an identical rewrite, a source written while its reader builds, a stop after the pre-chunk date write, the date-piece refresh, year-end rollover, the audit, and `table` and `ticker` pieces. A restamped piece must not be a candidate on the next run.
   - (b) On staging, for every transform: first, one current-check run in ticker slices clears the removals made before rule 4. Then no piece may differ between the checks, with orphans compared by anti-join.
   - (c) At 2 GB and 4 threads, pass 1 completes for every table. For the three measured tables, it reads no more than the figures in Cost.
   - Not measured, and each must be measured on staging before the current check is replaced: pass 1's window, benchmark, date, orphan and self parts; pass 2, restamps and the readers' confirms that restamps cause, on a normal night; step 1; the rollover rewrite; and the count of empty pieces. Each must read in proportion to its candidates or its chunk.

## Why

- **Time alone is not enough.** A rebuild writes its state row even when the content is the same, which would discard early cutoff and column-level reads (0068 rule 6).
- **The exact comparison alone is too costly.** It costs pieces times source pieces: 9.4M rows per quarter of tickers on `daily_metrics_derived`, where pass 1 read 2.3M for all tickers. On that table, pass 1 found 234 of the current check's 240 `input` pieces and no extra ones. The 6 it missed were removals, which leave no write today (rule 4).
- **Not restamping would be worse.** A candidate cleared without a restamp is flagged again every night until it is rebuilt. Each identical upstream rewrite adds to that set, so the work would drift back toward today's cost.
- **A separate checked-at column would add a column,** and two clocks for each row to keep consistent.
- **The restamp is safe.** Its time is strictly later, so it cannot flag its own piece. Self inputs compared by fingerprint cannot chain along a ticker. Its readers in later nodes are confirmed once, within the same run.
- **The lock keeps `built_at` as it is.** The populate already takes it, so `built_at` needs no new meaning.

## Consequences

- 0068 rule 2: empty pieces stay, and a restamp rewrites a row unchanged. Rule 5: stale pieces are found by rules 1 and 2 here, and orphans become empty pieces. Rule 7: the lock covers every `build_state` writer, and pre-chunk date pieces are written empty. 0127 rules 1, 2 and 6 change as rule 5 here describes.
- `--plan` keeps its causes, and counts the candidates that pass 2 cleared and the empty pieces separately.
