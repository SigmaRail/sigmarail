# 0141. The stale-piece check computes the same input fingerprints from running sums

- **Status:** Accepted (Lead for the owner, 2026-12-22). Nothing in `build_state` or `lineage_work` is added, removed, renamed or redefined ([0066](0066-contract-changes-and-principles.md)). It replaces [0134](0134-stale-pieces-by-write-time.md), which was proposed and never accepted.
- **Date:** 2026-12-22
- **Context doc:** [populate-lineage.md](../architecture/populate-lineage.md) section 4. Amends [0068](0068-lineage-fingerprints.md) rule 5: how the inputs are recomputed, and its "one SQL query per transform", which becomes one query per slice. Amends [0127](0127-lineage-work-table.md) rules 3 and 5. Issue [#1326](https://github.com/SigmaRail/sigmarail/issues/1326).
- **Need:** [#1326](https://github.com/SigmaRail/sigmarail/issues/1326) asks for this record under "Done when". It records the failure: today's check runs out of memory on staging for the largest per-ticker table, so the nightly populate, held by the switch of [#1318](https://github.com/SigmaRail/sigmarail/issues/1318) (closed), cannot be turned back on.
- **Cost:** none in tables, rows or stored values. One query builder in `src/sigmarail/lineage.py` is rewritten.

## In short

A piece is stale when the fingerprint of what it reads has changed. Today the check joins each piece to every source piece of its ticker, and then keeps the ones in its window, so its cost is pieces times source pieces. An input fingerprint is a sum of per-piece hashes, so the sum over a window is one running total minus another. The new check computes the same number that way, at a cost of pieces plus source pieces. Because the number is the same, nothing else about staleness changes.

## Decision

1. **Same value, new computation.** The input fingerprint stays what `staleness_sql` computes today: the `UInt64` sum, which wraps at 2^64, of the hashes of the source pieces that overlap the piece's window. Every read of `build_state` keeps `FINAL`, as today. The check computes it as A(window end) − B(window start). A is the running sum of hashes over a source's pieces ordered by their start, up to pieces starting on or before the window end. B is the running sum ordered by their end, up to pieces ending before the window start. Each piece finds its two totals with an `ASOF` join. An unbounded lookback needs no B.
2. **Each case, decided.**

   | Case | Decision |
   | --- | --- |
   | Removed source piece | Found as today: its hash leaves the sum. No removal log. |
   | Source read whole | No window and no running sum, as today. A source with one piece per ticker (`tickers`) is joined on the ticker, and on each benchmark. A source read as a whole (`security_type_map`, or a `ticker` source of a date target) is one sum of all its pieces. Their 1970 period never meets A − B. |
   | Shell days (0135 rule 11) | An input like any per-ticker or date source. A recorded piece with no entry for them still reads as recorded with none. |
   | Source read by date | The same running sum over the date pieces, joined on the window. |
   | Bounded lookback and lookahead | The window bounds of 0068 rule 4, unchanged, as the two lookups. `lookahead: all` uses the last total. |
   | Benchmarks | The benchmark ticker's totals are looked up the same way and added, except on the benchmark's own pieces. |
   | `self` inputs | Unchanged: the previous piece's fingerprint, by `ASOF` join. |
   | Code change | Unchanged: the recorded SQL hash is compared first. |
   | Identical rewrite | Not stale, as today (0068 rule 6), because fingerprints are compared and not times. No second, exact pass is needed: the first pass is exact. |
   | Source written while its reader builds | Unchanged (0068 rule 7): inputs are read before the build, so the next check sees a different sum and rebuilds. |
3. **Slices.** A check of a per-ticker target runs in slices, `cityHash64(ticker) % parts = part`, applied to the target's pieces, its recorded state and its per-ticker source pieces (benchmark tickers stay in every slice). `parts` is the piece count divided by 70,000, rounded up, computed in SQL by one query over every ticker of the target (on staging at most 0.43 GB and 0.7 s for a transform, 3.3 s for all 13 per-ticker transforms; see Why). A slice whose query passes its own memory limit is cut in two, with `parts` doubled for its tickers, and both halves run; a slice is cut at most six times (`SLICE_SPLITS`), so one slice becomes at most 64 queries, and then its failure stands. A failure on the server's memory limit is another query's doing and is not cut: the slice waits and runs again, as every other statement of a run does. The two are told apart by ClickHouse's words: "Query memory limit exceeded" is the query's own limit, and any other memory failure is read as the server's.
4. **A scoped chunk's re-check reads only its tickers.** Step 1, the written-pieces lookup and the self-input record filter target state with `ticker IN (SELECT ticker FROM lineage_chunk(…))`, and per-ticker source state with the same condition or a benchmark ticker. The `build_state` key serves both. An unscoped chunk rewrites every ticker of its period (0127 rule 2), so it gets no ticker filter: every piece of the period is re-checked and recorded (0068 rule 7), in rule 3's slices.
5. **Limit on staging,** with `max_memory_usage` 2 GB and 4 threads: no check query peaks above 1 GB, and a check of every transform, with nothing stale, finishes within 60 seconds. The time was measured with 4.06M pieces stale (see Why), so the check with nothing stale is still to be measured before the nightly restarts.
6. **Agreement before the current query is deleted.** Both queries must return, for every piece and not only the stale ones, the same cause and the same full input map.
   - CI, on synthetic pieces: windows unbounded, zero, bounded and with lookahead bounded and `all`; source pieces with gaps; overlapping month and year pieces; tickers with no source piece; a removed source piece; a benchmark, on its own pieces and others; a scoped chunk of a benchmark reader, and an unscoped chunk; a source with one piece per ticker and one read whole; shell days, and a recorded piece with no entry for them; a date source; `self`; a code change; sums that wrap past 2^64.
   - Staging: every transform, per-ticker targets in slices. One piece that differs blocks the replacement.

## Why

- **A false "fresh" cannot come from this change.** Rule 5's comparison and every recorded value stay as they are. A comparison by write time needs a log of removals and of when each piece last looked, more lock holders, and an exact pass to keep early cutoff (0134). This needs none of them.
- **Measured on staging,** 2026-12-22, read-only, 2 GB, 4 threads.
  - Agreement: 62 transforms, 7,606,940 pieces, input maps and causes identical on every piece, including 7,436 stale ones (`input:actions` and `new`) and one real chunk of `screener_price_tech_daily`.
  - `screener_price_tech_daily` (556,222 pieces, 13 inputs), one sixteenth of tickers, every piece: today's query read 103.1M rows and peaked at 1.25 GB; the new one read 9.8M and peaked at 0.18 GB. Whole, the planning form failed at 2 GB, as today's does. That is why rule 3 slices; the peaks in slices are under "70,000 pieces a slice" below.
  - Every other transform's planning form ran whole: 27.5 s for all 61, at most 1.42 GB (`relative_strength_base`; 0.37 GB in eighths) and 13.5M rows. Today's query failed whole on `relative_strength_base` and `ema_daily`.
  - A chunk re-check of 2,168 tickers: 0.21 GB with rule 4, against 0.80 GB and 103.2M rows today. A scoped chunk of `relative_strength_base` (benchmark kept) and one-month unscoped chunks of it and of `screener_price_tech_daily` agreed on every piece; the last peaked at 0.88 GB unsliced.
  - The run covered every shape of input on staging: 7 per-ticker targets reading a one-piece-per-ticker source, 47 inputs read whole, and 27 shell-day inputs.
- **70,000 pieces a slice** (rule 3, amended 2026-12-23). The planning form of all 62 transforms in rule 3's slices, same settings, with 4.06M pieces stale: at 35,000 a slice (16 slices of a 550,000-piece transform) the worst query peaked at 0.24 GB and the check took 66.7, 77.6 and 97.6 s in three runs; at 70,000 (8 slices) 0.42 GB, and 43.7 and 52.1 s in two. Time grows with the slice count, because each slice reads the transform's whole state and keeps its share.
- **The slice count** (rule 3), measured 2026-12-23, same settings, three runs each: the one query that counts a target's pieces over every ticker peaked at 0.43 GB (`stage_analysis`, 550,336 pieces) and 0.39 GB (`screener_price_tech_daily`, 556,222), and at 0.20 to 0.24 GB on the other 11 per-ticker transforms; each run took 0.15 to 0.70 s, and all 13 together 3.3 s.
- **Which memory failure cuts a slice** (rule 3). ClickHouse 26.6 on staging answers a query that passes its own limit with "Code: 241 … Query memory limit exceeded: would use …, maximum: …"; 26.5, the test server, sends the same words. A 26.5 server held to a small limit of its own answers "Code: 241 … (total) memory limit exceeded: would use …, current RSS: …, maximum: …. OvercommitTracker decision: Query was selected to stop by OvercommitTracker", whatever the query's own limit; staging's limit of 10.2 GB was not provoked, so the 26.6 words for it are not read from a server, and any memory failure without the first words waits. Only the first is helped by a smaller query.
- **Not measured.** Before the nightly restarts: the planning form in rule 3's slices on every table with nothing stale, against rule 5's 60 seconds. Before the first year-end rollover: the input rewrite after a year merge. Neither gates the restart: a self-reach round, and a night with many stale pieces.

## Consequences

- 0068 rule 5 keeps its meaning; its inputs are "recomputed" by rule 1 here, and its "one SQL query per transform" becomes one query per slice. Rules 4, 6, 7 and 9 are unchanged.
- 0127 rule 3: a chunk's re-check also reads source state by the chunk's tickers. Rule 5: the hash split also sizes planning and `stale_counts`, where it is not a retry. Rules 1, 2, 6 and 9 are unchanged.
- No migration, no `build_log`, no change to the populate lock.
- A later pull request, after the staging agreement, deletes today's query and corrects the context doc: section 4, and section 3, which calls the input fingerprint "the hash of the sorted" pairs where the code sums.
