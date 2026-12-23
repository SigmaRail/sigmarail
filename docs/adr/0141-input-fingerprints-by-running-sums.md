# 0141. The stale-piece check computes the same input fingerprints from running sums

- **Status:** Proposed. Nothing in `build_state` or `lineage_work` is added, removed, renamed or redefined ([0066](0066-contract-changes-and-principles.md)). It replaces the proposed [0134](0134-stale-pieces-by-write-time.md), which was never accepted.
- **Date:** 2026-12-22
- **Context doc:** [populate-lineage.md](../architecture/populate-lineage.md) section 4. Amends how [0068](0068-lineage-fingerprints.md) rule 5 is computed, and [0127](0127-lineage-work-table.md) rules 3 and 5. Issue [#1326](https://github.com/SigmaRail/sigmarail/issues/1326).
- **Need:** the owner asked for a stale-piece check "that is correct and compute optimized in the first place", checked with real queries. Today's check fails on memory on the largest table, which keeps the nightly populate off ([#1318](https://github.com/SigmaRail/sigmarail/issues/1318)).
- **Cost:** none in tables, rows or stored values. One query builder in `src/sigmarail/lineage.py` is rewritten.

## In short

A piece is stale when the fingerprint of what it reads has changed. Today the check joins each piece to every source piece of its ticker, and then keeps the ones in its window, so its cost is pieces times source pieces. An input fingerprint is a sum of per-piece hashes, so the sum over a window is one running total minus another. The new check computes the same number that way, at a cost of pieces plus source pieces. Because the number is the same, nothing else about staleness changes.

## Decision

1. **Same value, new computation.** The input fingerprint stays the sum, modulo 2^64, of the hashes of the source pieces that overlap the piece's window (0068 rule 4). The check computes it as A(window end) − B(window start). A is the running sum of hashes over a source's pieces ordered by their start, up to pieces starting on or before the window end. B is the running sum ordered by their end, up to pieces ending before the window start. Each piece finds its two totals with an `ASOF` join. An unbounded lookback needs no B.
2. **Each case, decided.**

   | Case | Decision |
   | --- | --- |
   | Removed source piece | Found as today: its hash leaves the sum. No removal log. |
   | Source read by date | The same running sum over the date pieces, joined on the window. |
   | Bounded lookback and lookahead | The window bounds of 0068 rule 4, unchanged, as the two lookups. `lookahead: all` uses the last total. |
   | Benchmarks | The benchmark ticker's totals are looked up the same way and added, except on the benchmark's own pieces. |
   | `self` inputs | Unchanged: the previous piece's fingerprint, by `ASOF` join. |
   | Code change | Unchanged: the recorded SQL hash is compared first. |
   | Identical rewrite | Not stale, as today (0068 rule 6), because fingerprints are compared and not times. No second, exact pass is needed: the first pass is exact. |
   | Source written while its reader builds | Unchanged (0068 rule 7): inputs are read before the build, so the next check sees a different sum and rebuilds. |
3. **Slices.** A check of a per-ticker target runs in slices, `cityHash64(ticker) % parts = part`, applied to the target's pieces, its recorded state and its per-ticker source pieces (benchmark tickers stay in every slice). `parts` is the piece count divided by 35,000, rounded up, computed in SQL. A memory failure doubles `parts` and repeats the slice.
4. **A chunk's re-check reads only its tickers.** Step 1, the written-pieces lookup and the self-input record filter target state and per-ticker source state with `ticker IN (SELECT ticker FROM lineage_chunk(…))`, which the `build_state` key serves.
5. **Limit on staging,** with `max_memory_usage` 2 GB and 4 threads: no check query peaks above 1 GB, and a check of every transform, with nothing stale, finishes within 60 seconds.
6. **Agreement before the current query is deleted.** Both queries must return, for every piece and not only the stale ones, the same cause and the same full input map.
   - CI, on synthetic pieces: windows unbounded, zero, bounded and with lookahead bounded and `all`; source pieces with gaps; overlapping month and year pieces; tickers with no source piece; a removed source piece; a benchmark, on its own pieces and others; a date source; `self`; a code change; sums that wrap past 2^64.
   - Staging: every transform, per-ticker targets in slices. One piece that differs blocks the replacement.

## Why

- **A false "fresh" cannot come from this change.** Rule 5's comparison and every recorded value stay as they are. A comparison by write time needs a log of removals and of when each piece last looked, more lock holders, and an exact pass to keep early cutoff (0134). This needs none of them.
- **Measured on staging,** 2026-12-22, read-only, 2 GB, 4 threads.
  - Agreement: 62 transforms, 7,606,940 pieces, input maps and causes identical on every piece, including 7,436 stale ones (`input:actions` and `new`) and one real chunk of `screener_price_tech_daily`.
  - `screener_price_tech_daily` (556,222 pieces, 13 inputs), one sixteenth of tickers, every piece: today's query read 103.1M rows and peaked at 1.25 GB; the new one read 9.8M and peaked at 0.18 GB. The planning form in sixteenths peaked at 0.49 GB in 0.6 s per slice, and at 0.99 GB in eighths. Whole, it failed at 2 GB, as today's does. That is why rule 3 slices.
  - Every other transform's planning form ran whole: 27.5 s for all 61, at most 1.42 GB (`relative_strength_base`; 0.37 GB in eighths) and 13.5M rows. Today's query failed whole on `relative_strength_base` and `ema_daily`.
  - A chunk re-check of 2,168 tickers: 0.21 GB with rule 4, against 0.80 GB and 103.2M rows today.
- **Not measured:** the planning form in rule 3's slices on every table against rule 5's limit; a self-reach round; the input rewrite after a year merge; a night with many stale pieces.

## Consequences

- 0068 rule 5 keeps its meaning; its inputs are "recomputed" by rule 1 here. Rules 4, 6 and 7 are unchanged. Rule 9's "one SQL query per transform" becomes one query per slice.
- 0127 rule 3: a chunk's re-check also reads source state by the chunk's tickers. Rule 5: the hash split also sizes planning and `stale_counts`, where it is not a retry. Rules 1, 2, 6 and 9 are unchanged.
- No migration, no `build_log`, no change to the populate lock. Section 4 of the context doc is rewritten by the build.
