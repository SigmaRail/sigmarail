# Populate lineage: fingerprints and `build_state`

- **Status:** Accepted ([ADR 0068](../adr/0068-lineage-fingerprints.md), [#407](https://github.com/SigmaRail/sigmarail/issues/407)). It describes a design that isn't built yet. Until it is, [data-sources.md](data-sources.md#prices-sep-stocks-and-sfp-funds) describes the running populate.
- **Revision:** 2026-12-07, against `main` at 46f6351.

## 1. Pieces and periods

| Table kind | Piece key | Example |
|---|---|---|
| Per-ticker, dated (`grain: ticker`, and sources such as `sep`) | (table, ticker, period) | (`daily_metrics`, AAPL, 2026-11) or (`daily_metrics`, AAPL, 2019) |
| Date-grain (`grain: date`) | (table, date) | (`rs_rating_daily`, 2026-12-04) |
| Read by a date-grain transform | the above, plus (table, date) | `daily_metrics` also has one piece per date |
| Keyed by ticker, without a date (`tickers`) | (table, ticker) | |
| Neither | (table) | |

A period is a calendar month in the current and previous year and a calendar year before that. Fundamentals tables are dated by their `datekey`.

Measured in production on 2026-12-07, with `max_threads` = 2:

- `sep` has 47.7M rows and 22,877 tickers. It makes 157,344 month pieces (from 2025) and 197,984 year pieces. `sfp` makes 192,356 pieces.
- Fingerprinting every source a transform reads, with floats rounded to 9 significant digits, took 109 s on 2026-12-07 (#409, 2 threads). `sep` (with its date pieces and two column sets) took 33 s, `sf1` 26 s, `daily` 18 s, `sf2` 14 s, `sfp` 10 s, and the rest under 6 s each. Without the rounding, `sep` alone hashed in 1.4 s and `sfp` in 0.4 s. One year of `daily_metrics_derived` (2.27M rows, all columns) takes under a second.
- `daily_metrics` holds 125M rows before merges, against 47.7M in `sep`, so `FINAL` is required.
- The source step merges `FINAL` per partition (`do_not_merge_across_partitions_select_final`) when no key has rows in two partitions. That always holds when the partition key reads only key columns. Otherwise the step checks it on each run; `sf1`, partitioned by `calendardate` but keyed on `date`, passes today. If a key ever spans partitions, the step falls back to a whole-table `FINAL`. For `sf1` that needs over 2 GB on two threads, so the step then splits slices by ticker after a memory error, and fails the run if it still doesn't fit.
- There are 70 registered `xform_*` views, and 43 of them declare `grain`.

## 2. `build_state`

The build issue fixes the exact types. Logically:

| Column | Meaning |
|---|---|
| `table`, `kind`, `ticker`, `period_start`, `period_end` | The piece key. `kind` is `ticker_period`, `date`, `ticker` or `table`. |
| `fp` | Fingerprint of the piece over every value column |
| `fp_cols` Map(UInt64, UInt64) | One fingerprint per column set a reader declares, keyed by the set's hash. Written when the piece is written, for each set its readers declare. A new set (after a view change) is filled in by one pass over the table. |
| `code_fp` | Hash of the view's normalised `SELECT`, without its `COMMENT`. For a view that reads the ticker gate, the hash also covers the gate's definition and mapping seed (ADR 0135 rule 12). Empty for sources. |
| `input_fp` Map(String, UInt64) | One combined input fingerprint per source table. Empty for sources. |
| `build_id`, `built_at` | The run that wrote the piece |

The engine is a `ReplacingMergeTree(built_at)` ordered by the piece key, so a row is replaced in place. Readers use `FINAL`.

**Fingerprint of a piece:** `cityHash64(arraySort(groupUniqArray(cityHash64(key…, rounded values…))))`, read with `FINAL` and without `lastupdated` or `build_id`. A `Float*` value is rounded to 9 significant digits, and NULL and NaN hash as distinct markers. Integers, dates and strings hash exactly.

## 3. Input sets

Each view's `COMMENT` declares `sources`, `grain`, `lookback`, `lookahead_sessions`, `benchmarks` and `reads` (`{source: [columns]}`). For a piece P of transform T and each source S:

| T's grain | S's grain | Input pieces of S |
|---|---|---|
| ticker | ticker | P's ticker, plus each benchmark, over P's period widened by `lookback` before and `lookahead_sessions` after. `lookback: all` means every earlier period. |
| ticker | date | Every (S, date) piece over the same widened range |
| date | ticker | Every (S, date) piece in [P's date − `lookback`, P's date + `lookahead_sessions`] |
| date | date | The same range over S's date pieces |

A source read declared `by: date` in `reads` uses the date-grain rows of this table for a per-ticker T. A per-ticker transform that computes a cross-sectional column needs this, because its piece depends on other tickers' rows on the same dates.

**Self reach (ADR 0126 rule 6, proposed in 0124):** a per-ticker view that continues each ticker from its own stored previous row declares `"self_reach": 1` with `lookback` covering only its sources (the EMA tables declare their seed windows: `ema_daily` 60 sessions, `ema_weekly` `406d`). Its target is then one more input of P: the ticker's stored piece just before P, hashed on `fp_cols[reads of T from T]`. A rebuilt piece whose stored values changed stales the next piece, and the driver rebuilds it in the same run, round by round, until a rebuilt piece's values did not change. The driver re-records the input of each piece whose predecessor was rebuilt in the same chunk.

**Shell days (ADR 0135 rule 11):** a view whose SQL reads `admitted_tickers` takes one more input that it does not declare: the gate's shell days. With the sources, each run records one (ticker, day) for every day inside a shell window as `build_state` pieces named `admitted_tickers`, cut by ticker and period and by date like a dated per-ticker source; a piece's fingerprint is the hash of its (ticker, day) pairs. The driver adds them to the view's inputs through the windows above, so a merger row loaded later rebuilds the earlier pieces its window now covers, and those whose lookback or lookahead reaches them. They are an input only: they make no piece expected, so their calendar days add no weekend piece. A piece recorded without the entry reads as having no shell days. The weekly audit (§6) leaves these pieces alone: like source pieces they carry no `build_id` and are read again at the start of every run.

The input fingerprint for S is the hash of the sorted (piece key, `fp_cols[reads of T from S]`) pairs. A period at the year boundary mixes month and year pieces; that is fine, because the input set is computed from the keys that exist.

**CI check for `reads`:** for each view, build its sources on the test ClickHouse with only the declared columns plus the keys, and run `EXPLAIN` on the view. A view that reads an undeclared column fails.

## 4. Staleness query

The query reads only `build_state`, one transform at a time, after the transforms before it in the run have finished:

1. **Expected pieces:** the piece keys T should have, taken from its sources' keys. For a per-ticker T, this is the (ticker, period) pairs of its main source.
2. **Expected inputs:** for each expected piece, the input fingerprints from section 3.
3. **Compare** with T's recorded rows. The result has one cause per piece:
   - `new`: the piece is expected and has no row;
   - `code`: `code_fp` differs;
   - `input:<source>`: an input fingerprint differs;
   - `orphan`: the piece has a row but is no longer expected.

The stale pieces are written to `lineage_work` and numbered into chunks in the same SQL statement (ADR 0127): tickers × period ranges for per-ticker transforms, date ranges for date-grain ones, using the view's chunk settings. The driver runs `INSERT INTO target SELECT …, {build_id} FROM xform_…` for each chunk by number; the view reads the chunk's tickers from `lineage_chunk(…)`, with the lookback rows the view already reads. For orphans, it deletes the piece's rows in the transform's target and its state row. Source tables have no orphans: their rows are never deleted by the populate (ADR 0024).

## 5. Write order and crashes

| Stop after | State left | Next run |
|---|---|---|
| Reading inputs | Nothing written | Same pieces stale |
| Part of a chunk's insert | Some new rows; old state row | Stale (input or `new`); rebuilt whole |
| The insert, before deleting dropped keys | Extra old keys; old state row | Stale; rebuilt and keys deleted |
| Fingerprinting the stored rows | Old state row | Stale; rebuilt |
| Writing state for some of a chunk's pieces | Those pieces current, the rest stale | Only the rest rebuilt |
| A transform finishes; a later transform has not run | Upstream state new | The downstream input fingerprints differ, so it is stale. This is the #404 case. |

The recorded input fingerprints are the ones read before the computation. If a source changed after they were read, the piece shows as stale on the next run. A populate lock (one writer) prevents two runs from writing data and state in opposite orders.

A second populate that finds the lock held writes nothing and exits with code 75, naming when the holder started. The nightly script reports that as skipped, not failed.

**Memory failures.** ClickHouse's server-wide memory cap (Code 241, or Code 341 for a delete or update whose mutation failed on it) can stop any statement. A chunk's insert is retried smaller: hash halves of its tickers (`cityHash64(ticker) % parts`, ADR 0127), then shorter date ranges down to one day, then the same day after waits of 30, 60 and 120 seconds. The driver's own reads, deletes, stamps and state inserts wait and run again on the same schedule. A delete or update is never sent again while a mutation it started is unfinished. One still running without a failure reason is waited for, up to three hours, and the statement is sent again once it is done. One whose failure reason lasts three minutes of those waits is stopped, and the run fails with ClickHouse's reason. When ClickHouse's clock or its list of mutations cannot be read, nothing is stopped: an unreadable list is read again after the next wait, and an unreadable clock fails the statement without sending it again. A target written by one unranged insert is run again only after this run's rows are removed by `build_id`, or when it is a ReplacingMergeTree, and never when another transform of the same run writes that target. A chunk that still fails stops the run before its state is written, so its pieces stay stale. Each failure logs ClickHouse's message, the table, the chunk's dates and ticker count, and what the retry changed. Each run that writes appends one line to `populate-runs.jsonl` in the log folder: start, end, outcome and, per transform, the pieces, stale causes, chunks, retries and seconds. A history run also appends a line with the outcome `started` before it rebuilds anything. A line cut short stays on its own line and does not swallow the next. The file is not rotated: a few short lines a night stay small.

## 6. Manual runs, orphans and the audit

- `--force-refresh`, `--start-date` and `--tickers` rebuild the requested pieces whether they are stale or not, widened to whole pieces, and record state. The transforms downstream are then stale by fingerprint. A run that continues to the end of the schedule rebuilds them; a run that stops leaves them for the next night (#406 item 1).
- **The nightly update populates twice: recent dates first, history second** (owner, 2026-12-30). This amends [ADR 0068](../adr/0068-lineage-fingerprints.md) rule 9, where one run rebuilt every stale piece.
  - `--recent` builds, in every table, only the stale pieces that reach a start date or later. The start is the first of the latest 15 sessions that some table has not completed, moved back to its week's Monday. A per-ticker table is judged by its latest row of any ticker: a session only some tickers lack does not move the start, and when it is in a month before the start's, its piece waits for the history run. A table that has not completed even the oldest of the 15 is named in the log and does not set the start. A piece is a whole month in the current and previous year, so the run rebuilds whole recent months.
  - The audit, the rates and the minute bars follow the recent run. If it fails or finds the lock held, the history run does not start.
  - `--history` then counts the pieces that are still stale, by cause, and rebuilds them if there are no more than `SIGMARAIL_HISTORY_PIECE_LIMIT` (100,000 unless set). Above that it rebuilds nothing. The limit also holds while it runs: before each transform, and before each round of a cascade through a table's own previous rows, it stops if the pieces rebuilt so far and the ones about to be rebuilt would pass the limit. The pieces it finished stay, with their state, and the rest stay stale. The limit covers more than one run: pieces that history runs without the owner's reason rebuilt or deleted since the last completed history run of the whole schedule count too, so a run that fails or is killed every night cannot rebuild up to the limit each time. A killed run writes no last line, so those runs are found by their `started` lines, and their finished pieces are counted in `lineage_work` (`done_at`); a chunk killed between its state and that mark is not counted. A run that cannot record its start, and has no reason, rebuilds nothing and fails. Held at its start or partway, the run exits with code 76, which the nightly script reports as held, not failed, and the run record shows what was rebuilt. The owner's yes for that run ([ADR 0163](../adr/0163-staging-branch-two-stage.md) rule 6) is given as its reason in `SIGMARAIL_OWNER_APPROVED_REBUILD`. The count before the start is no bound on the run: a rebuilt piece makes its readers stale, about as many again in the one run measured (2026-12-29), and most of history when every ticker reads the piece, as with a benchmark. A held rebuild stays held: until a history run of the whole schedule given that reason completes, every later history run without one exits 76 and rebuilds nothing, however few pieces are stale. An approved run that fails partway, or covers only some tables, leaves the hold. If nothing is stale there is nothing to approve, and a run of the whole schedule completes and clears it. The hold is recorded under the populate lock, before the stored screens are refreshed; if it cannot be recorded, the run ends as failed. The hold is read from the run records of the same mode (`populate-runs.jsonl`); if they cannot be read, the history run is held too. `--recent` and manual runs ignore it.
  - A manual run with `--start-date` or `--end-date` keeps to those dates throughout, the cascade through a table's own previous rows included. Stale pieces outside them stay stale. `--force-refresh --tickers` without a start date covers the tickers' whole history.
  - The ticker gate check ([ADR 0135](../adr/0135-warrants-and-rights-held-out.md) rule 8) fails `--recent`, and a manual run with `--start-date` or `--tickers`, only for excluded rows that run wrote, whatever their date. Rows of a newly held-out ticker from earlier runs are reported in the log and stay until the history run removes them; until then, or while history is held, readers of those tables still see them. The history run fails on any it leaves, except in a snapshot table (`ticker_classification_daily`), whose rows cannot be rebuilt. There every run fails only for excluded rows it wrote and reports the older ones, which stay until the owner approves removing them (rule 7).
  - A view may write rows into a piece before its chunk. That piece keeps the inputs and code recorded for it, so one that was stale stays queued for the history run.
  - After a split, a ticker's recent pieces are rebuilt the same night and its older ones wait. Until the history run finishes, a recent value that reads an upstream table's older rows can mix prices from before and after the split.
- `build_state` rows of a table that is no longer in the schedule are deleted at the start of a run, with a log line (#406 item 2). There is no state file to corrupt (item 3), and the populate lock covers item 4.
- **Weekly audit:** for each target, recompute every piece's fingerprint and check that its rows carry exactly the `build_id` in `build_state`. A piece written partly, or by anything other than the populate, fails the check. Its state row is deleted, the next run rebuilds it, and the audit logs it.

## 7. Bootstrap and year-end rollover

- **Bootstrap (Operator):** create `build_state` and the `build_id` columns, fingerprint every source, then run the populate. With no state rows, every piece is `new`, so this is one full rebuild in schedule order. It can stop and resume at any piece and take more than one night. The old detection is not used from then on.
- **Rollover:** after the first run in January that leaves nothing stale, each table's month pieces of the year that has just aged out are merged into one year piece, and the fingerprints of the merged pieces are computed from the data. Readers' `input_fp` is rewritten from the merged keys, without a rebuild. If anything is stale, the rollover waits for a later night.

## 8. What it replaces

| Today | With lineage |
|---|---|
| `restatement_query`, the action date, ratio breaks (0032 rules 1–3) | Source fingerprints and input fingerprints |
| `price_coverage_query`, `stale_rows_query`, `target_stale_query` | `new` and `orphan` pieces |
| `refresh-plan-unfinished-<db>.json` (#403) | `build_state`, written per piece |
| "All tickers from the earliest action date" (0032 rule 5) | Early cutoff on column-set fingerprints |
| Freshness against declared inputs, and rebuilds that change nothing don't spread (0031) | Kept, and now exact |
