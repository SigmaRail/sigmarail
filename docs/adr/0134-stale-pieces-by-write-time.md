# 0134. The populate finds stale pieces by write time first, and confirms them by fingerprint

- **Status:** Superseded by [0141](0141-input-fingerprints-by-running-sums.md) (2026-12-22); never accepted or built. It would have added the `build_log` table; nothing in `build_state` is removed, renamed or redefined ([0066](0066-contract-changes-and-principles.md)).
- **Date:** 2026-12-20
- **Context doc:** [populate-lineage.md](../architecture/populate-lineage.md) sections 2, 4–6. Amends [0068](0068-lineage-fingerprints.md) rules 5 and 7, and [0127](0127-lineage-work-table.md) rules 1, 2 and 6. Keeps 0068 rules 1–4, 6 and 8–11, `build_state`, `built_at` (the insert time) and `code_fp` as they are. Issue [#1326](https://github.com/SigmaRail/sigmarail/issues/1326): every number here comes from it, measured on staging on 2026-12-20 with `max_memory_usage` at 2 GB and 4 threads.
- **Need:** the owner asked for a stale-piece check "that is correct and compute optimized in the first place", checked with real queries. Today's check fails on memory for `screener_price_tech_daily` (134.6M rows read, 4.2 GB, code 241 three times). That blocks the nightly populate ([#1318](https://github.com/SigmaRail/sigmarail/issues/1318)).
- **Cost:** one new table, `build_log`. It holds at most one row per piece and kind of entry, plus one row per target. The issue's time comparison on `build_state.built_at` read 4.9M rows (0.55 GB) in 1.3 s on `screener_price_tech_daily`, 2.3M rows (0.12 GB) on `daily_metrics_derived`, and 2.9M rows (0.22 GB) on `relative_strength_base`. Its anti-join for new pieces read 4.5M rows in 0.6 s. Not measured: reads of `build_log`, pass 2, and the rest (rule 6).

## In short

Each night the populate finds the stored pieces that are out of date, and rebuilds only those. Today it compares every piece with every source piece it reads. On the largest table that runs out of memory. The new check first asks a cheap question: was anything this piece reads written or removed since the piece last looked at its inputs? Only the pieces that answer yes get today's exact comparison. A small log records when each piece last looked, and every removal. The work then follows the number of pieces and what changed.

## Decision

1. **`build_log`** holds one row per (table, kind, ticker, period, entry): `checked` (when a piece's inputs were last read, by a build or a confirm), `removed` (when a state row was deleted), and `declared` (one row per target, holding a hash of the lineage declaration). Later entries replace earlier ones.
   - A `removed` entry is written just before each delete of a `build_state` row: `_delete_pieces`, `drop_unscheduled_state`, the pre-chunk date delete, orphans, the rebuild swap and the audit. A `checked` entry is written after the state row; its time is ClickHouse's `now64(3)`, taken just before the read. A crash between the two writes leaves only extra candidates, except for a new piece, which relies on the lock.
   - Every writer of `build_state` holds the populate lock (0068 rule 7). That adds the source-only fingerprint run, the plain populate path and the audit, which do not take it today.
2. **Pass 1 finds candidates without joining pieces against source pieces.**
   - `new`, `orphan` and `code` are found as today.
   - `written`: an input's `built_at` or `removed` time is at or after the piece's `checked` time. Before a piece has a `checked` entry, its `built_at` stands in. Inputs come from 0068 rule 4's window (lookback and lookahead, bounded or `all`), as window maxima. They are: the same ticker's and each benchmark's pieces of a per-ticker source; the date pieces of a date or `by: date` source; and the latest write of a source read whole.
   - `self` (for `self_reach`): the recorded self input differs from the previous piece's fingerprint. This compares fingerprints in `build_state`.
   - `declared`: when the view's declaration hash differs from its `declared` entry, every piece of the table is a candidate once, checked in ticker slices.
3. **Pass 2 checks the candidates exactly.** It runs 0068 rule 5's comparison, with column-set fingerprints and causes, and reads source state only for the candidates' tickers, benchmarks and date windows. A candidate it finds current gets a `checked` entry. Readers ignore `checked` entries, so a confirm sends nothing downstream.
4. **Callers.**
   - Planning, `stale_counts`, `all_current` and `--plan` use pass 1, then pass 2. Pass 1 inserts a survey round into `lineage_work` (`chunk_no` 0). Pass 2 reads that round and inserts the next one. Self-reach rounds work the same way, on the previous round's tickers.
   - Step 1 and `_record_self_inputs` use pass 2's form, limited to the chunk's tickers.
   - `_rewrite_inputs` runs after the year merge, in ticker slices numbered as chunks (0127 rule 3). It writes a `checked` entry for every reader piece, so the merge's deletes do not flag readers.
   - Only a run that holds the lock writes `checked` entries. `--plan` runs both passes and writes none.
5. **Start.** `build_log` starts empty, once a current-check run in ticker slices leaves nothing stale. Each target's `declared` entry is then written without flagging any piece.
6. **Gates before the current check is removed.**
   - (a) CI `test_staleness_agreement`, on synthetic pieces. Both checks must give the same stale pieces and causes for: a removed source piece, a piece built empty, a `by: date` source, a bounded lookback, `lookahead` bounded and `all`, a benchmark, `self_reach` with its cascade, a code change, a `reads` or `lookback` edit, an identical rewrite, a source written during its reader's build, a stop between a log entry and its state write, a stop between the year merge and the input rewrite, a manual run, the pre-chunk date delete and the refresh, year-end rollover, the audit, and `table` and `ticker` pieces. On the next run, a confirmed piece is not a candidate.
   - (b) On staging, for every transform, including `screener_price_tech_daily` once its rebuild is done: no piece may differ between the checks, with orphans compared by anti-join.
   - (c) At 2 GB and 4 threads, pass 1 completes for every table. For the three measured tables, its `build_state` part reads no more than the figures in Cost.
   - Not measured, and each must be measured on staging before replacement: the `build_log` reads and its size; pass 1's `new`, `orphan`, `code`, window, benchmark, date and self parts on every table; pass 2 on a normal night; a `declared` pass; step 1; the rollover rewrite; and the growth of `lineage_work`.

## Why

- **Time alone is not enough.** A rebuild writes its state row even when the content is the same, so only a fingerprint keeps early cutoff and column-level reads (0068 rule 6).
- **The exact comparison alone is too costly.** It costs pieces times source pieces: 9.4M rows per quarter of tickers on `daily_metrics_derived`, where the time comparison read 2.3M for all tickers. On that table, the time comparison found 234 of the current check's 240 `input` pieces and no extra ones. The 6 it missed were removals, which `removed` entries now record.
- **The 234 of 240 still applies.** The `checked` time is never later than `built_at`, so pass 1 flags at least what the measured query flagged. That holds by reasoning; the log's reads are not measured.
- **The rejected design (A)** redefined `built_at` and kept removal marks in `build_state`. Its spec-check found five gaps:
  - the row version order and equal stamps;
  - a `code_fp` migration that needs today's failing check;
  - whole-table rebuilds on a declaration edit, against 0068 rules 4 and 6;
  - empty year pieces built from marked months;
  - marks never cleaned up.
- **Design B touches none of these.** `build_state` keeps its meaning. `built_at` already records the latest write. The log adds only what `build_state` cannot hold: when a piece looked, what was removed, and the declaration. It changes two fewer 0068 rules and has three special cases: confirms are ignored by readers, the `declared` pass, and the start.
- **Its price** is a new table, the lock taken by three more writers, and log reads that have not been measured.

## Consequences

- 0068 rule 5: stale pieces are found by rules 2 and 3 here. Rule 7: each build writes its `checked` entry after the state row, deletes log first, and every `build_state` writer takes the lock. 0127 rules 1, 2 and 6 change as rule 4 here describes.
- The `build_log` schema is added to the `SOURCES` of `build.py`, with `--write-lock` in the same commit.
- `--plan` keeps its causes, and counts the candidates that pass 2 cleared separately.
