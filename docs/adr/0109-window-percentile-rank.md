# 0109. The `window` history node gains `pct_rank`, today's percentile rank within the window

- **Status:** Accepted (2026-12-13, owner's yes on [#1119](https://github.com/SigmaRail/sigmarail/pull/1119); build later)
- **Date:** 2026-12-13
- **Context doc:** [contracts.md](../architecture/contracts.md), "Universe queries and history nodes". Amends [0039](0039-history-functions.md) rule 1; uses [0022](0022-structure-bands-and-extension.md)'s percentile definition; keeps [0049](0049-raw-history-inputs.md) and [0059](0059-technical-fact-tables.md) rules 1–2.
- **Need:** [#1115](https://github.com/SigmaRail/sigmarail/issues/1115): tightness screens ("today's range is in the lowest 10% of the last 15 sessions") can't be written, and a rank within 504 sessions is neither a node function nor a stored fact. The owner accepted it on #1119 (2026-12-13) to build later.
- **Cost:** no table. One `fn` value in the Spec, its SQL lowering and parity test, generated documents, a lock refresh, the authoring guide and the Studio editor's function list.

## Decision

1. **Definition.** `window(pct_rank, of, sessions)` is the share of the `sessions` values of `of` ending at the data date that are at or below today's value, today included: a fraction from 1/`sessions` (today is the lowest) to 1 (today is the highest). This is 0022's percentile.
2. **Ties** count as at or below, so equal values all take the highest share (pandas `rank(method="max", pct=True)`, not its default `average`).
3. **Unknown** under 0039 rule 3, unchanged: if the ticker has fewer than `sessions` sessions, or any value inside the window, today's included, is unknown, the result is unknown. Authors who want gaps skipped write `coalesce` inside `of`.
4. **Basis.** The result is scale-free. `of` is checked as for `mean` (0049): a raw price result is refused, a same-session raw comparison or ratio is allowed.
5. **Only on the data date's row.** `pct_rank` may appear in `fields`, `where`, `order_by` and `defs`, but not inside another history node's input. Check refuses that nesting and says why. Lowering is two steps over the ticker's partition: today's value, then a count of the window's values at or below it, divided by `sessions`. A sliding form, a ranked array per row, would hold up to 504 values on every row of every ticker.
6. **Size check at 504 sessions.** The build measures `window(pct_rank, x, 504)` on #182's setup (8,000 tickers, about 540 sessions each) and writes the result in the lowering comment beside #182's. It must take no more than twice the flat 504-session `window(mean)` (1.6 s) within the existing memory settings. If it doesn't, the record returns with a lower cap; it is not built past the limit.
7. **Text.** The text form is `window(pct_rank, of, sessions)` (0107); the node reads "the percentile rank of X over the last N sessions".

## Why

A trailing percentile is the one window statistic a short tightness or volume screen needs that `mean`, `max`, `min`, `sum` and `std` can't give. Adding it to `window` keeps it a recipe that screens and lowers to SQL, as 0059 rule 1 prefers. "At or below, today included" matches 0022 and the stored percentiles, so one word means one thing. Refusing nesting avoids a per-row array; the crossover-of-percentile case that loses out has no named need.

## Consequences

- **0059 rule 2** is unchanged. Its example "a percent rank over more than 504 sessions" still marks what must be stored (0022's 2,520-session `ext21d_pct`, #1111). A rank within 504 sessions is now a recipe under rule 1, so it is not stored.
- **Market columns:** history nodes run over each ticker's own sessions (`PARTITION BY ticker`). A `pct_rank` of a `market_context_daily` column read on a ticker's row ranks that column over that ticker's sessions; see 0110.
- Parity test against pandas `rank(method="max", pct=True)` on a window with ties, a NULL inside the window (unknown) and a short history (unknown).
- On acceptance, 0039's status line notes that this record extends rule 1's `window` functions.
