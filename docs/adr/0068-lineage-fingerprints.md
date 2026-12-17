# 0068. The populate rebuilds a piece when its inputs' fingerprints change

- **Status:** Accepted (2026-12-07, #407); rule 4 gains the `self_reach` declaration, accepted in [0126](0126-emas-leave-daily-and-weekly-metrics.md) rule 6 (first proposed in [0124](0124-ema-state-tables.md) rule 3)
- **Date:** 2026-12-07
- **Context doc:** [populate-lineage.md](../architecture/populate-lineage.md)
- **Supersedes:** in [0031](0031-ticker-scoped-refresh.md), the detection table and "full history" refresh; in [0032](0032-refresh-from-action-date.md), rules 1, 2, 3 and 5. What stays: 0031's two grains; from 0032 rule 4, the test for which transforms are per-ticker and the `benchmarks` declaration; and 0032's price floors.
- **Need:** owner decision on [#407](https://github.com/SigmaRail/sigmarail/issues/407), 2026-12-07: "Replace that detection with content fingerprints and recorded lineage". Nightlies took 10+ hours for a week (#402), and partial runs left tables stale (#404, #406).
- **Cost:**
  - One `build_state` table of about 10M rows and 200 MB. SEP and SFP make 548k pieces (measured), there are about 15 per-ticker tables of similar size, and each date-grain or date-read table adds about 7k date pieces.
  - A `build_id` column on each transform target, a populate lock, and a weekly audit.
  - Lineage keys on all 70 views (27 declare no `grain` today), with a CI check of `reads`.
  - About 2 minutes a night to fingerprint every source a transform reads: 109 s on 2 threads in production on 2026-12-07 (#409), with `sep` 33 s and `sfp` 10 s. This replaces an earlier estimate of about 2 s, which measured only SEP and SFP and hashed floats without rounding them. The Lead accepted the cost on #425.
  - Each night, per-ticker targets rewrite every ticker's current month: about 10 sessions on average, roughly 125k rows per target instead of about 12k. The lookback reads, which dominate the cost today, don't change.
  - Bootstrap: one full rebuild, about as long as one of the 10-hour nights, resumable over nights.

## Decision

1. **Pieces.** Per-ticker tables are tracked as (table, ticker, period) pieces: months in the current and previous year, years before that. Date-grain tables are tracked as (table, date) pieces. A table without a date has one piece per ticker, and a table with neither has one piece. Any table that a date-grain transform reads also records a (table, date) piece for each date.
2. **`build_state`** has one row per piece, replaced in place. The row holds the piece's fingerprint and one fingerprint per column set its readers declare. For a built piece, it also holds a hash of the view's SQL, one input fingerprint per source, and its `build_id`.
3. **Fingerprint.** Rows are read with `FINAL`, without `lastupdated` or `build_id`. Floats are rounded to 9 significant digits. Each row is hashed with its key, and the piece's fingerprint is the hash of its sorted distinct row hashes. Restamps, row order, duplicate rows and noise from parallel sums don't change it.
4. **Lineage comes from the view's `COMMENT`.** Each transform declares `sources` and `grain`. It also declares `lookback` (periods or sessions, or `all`), `lookahead_sessions`, `benchmarks`, and the columns it reads from each source (`reads`). A CI test runs every view against its sources narrowed to the declared columns, so an undeclared read fails. The input set of a piece follows from these declarations: for a per-ticker source, the same ticker plus any benchmarks, over the period widened by the lookback and lookahead; for a date-grain source, every date in that range. A per-ticker transform that also computes a cross-sectional column (0032 rule 4's sector percentile) declares that source read `by: date`, so its pieces take the source's date pieces for every ticker as inputs.
5. **Stale.** A piece is stale when it has no row, when its view's SQL hash changed, or when the input fingerprints recomputed from its sources' rows in `build_state` differ from the recorded ones. A recorded piece that its sources no longer produce, such as an old symbol after a rename, is an orphan: its rows in that transform's target and its state row are deleted. Orphans exist only for transform targets. Source rows are never deleted ([0024](0024-price-history-renames.md)). One SQL query per transform finds all three cases from `build_state` alone, without scanning data.
6. **Early cutoff.** A rebuilt piece whose fingerprint is unchanged leaves its readers current, so the rebuild stops there. Readers compare only the columns they read, so a dividend that rewrites `closeadj` doesn't touch a rank built on returns.
7. **Write order.** A run reads a piece's input fingerprints, writes the piece's rows whole (insert, then delete the piece's keys it no longer produces), fingerprints what it stored, and only then writes the state row. A crash at any step leaves the piece stale, so the cost is repeated work and never wrong data marked current. One populate writes at a time, under a lock.
8. **Sources** have no inputs. Every run first fingerprints every piece of each loaded source a transform reads (`sep`, `sfp`, `sf1`, `sf2`, `sf3a`, `daily`, `tickers`, `sp500`, the analyst tables), whoever wrote them: the load, the splice, renames or a repair.
9. **Driver.** Detection, planning and the computation are SQL: the staleness query and the existing `xform_*` views. The Python driver only orders transforms, groups stale pieces into chunks, runs them and retries. Manual runs (`--force-refresh`, `--start-date`, `--tickers`) widen their range to whole pieces and record state the same way, so what they leave downstream is stale and the next run picks it up.
10. **Audit.** Each target row carries the `build_id` that wrote it. A weekly check recomputes the fingerprints and compares each piece's `build_id`s with `build_state`. A mismatch deletes the piece's state row, which makes the piece stale, and the check logs it.
11. **Bootstrap and rollover.** The bootstrap fingerprints every source, then runs the populate with an empty `build_state`, which rebuilds every piece in order. It is an Operator step and can resume after a stop. At each year-end, once a run leaves nothing stale, the previous year's month pieces are merged into one year piece. Readers' input fingerprints are rewritten from the merged pieces, and nothing is rebuilt.

## Why

Today's plan compares SEP/SFP with `daily_metrics` once and guesses how far a change reaches from an action date. It misses work that a partial run left downstream (#404), and it hides work after a manual run (#406). A single wrong guess cost a week of 10-hour nights (#402). Recording what each piece was built from answers "what changed" for every table, after any kind of stop. Column-level reads and early cutoff keep 0032's point, that scale-invariant readers don't rebuild after a dividend, without an action-date estimate. The pending-plan file from #403 becomes unnecessary: `build_state` is that record, written per piece.

## Consequences

- `refresh_scope`'s restatement, action-date, coverage and stale-key queries are retired, along with `refresh-plan-unfinished-*.json`. #406 items 1–4 close with them. Item 5, the unexplained 12-03 plan, is a question about the old detection and lapses when that detection is removed. `--plan` prints the stale-piece counts by cause (no row, SQL changed, input changed, orphan).
- Every one of the 70 registered views must declare its lineage keys; 27 have no `grain` today. A view without them fails CI.
- A view's SQL change rebuilds its whole history. Early cutoff limits how far the rebuild spreads.
- CI tests: a split, a no-change restamp, a crash and rerun at each write step and each transform, a manual run, a rename orphan, and early cutoff on a date-grain table.
