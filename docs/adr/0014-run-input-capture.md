# 0014. Capture run inputs for reproducibility

- **Status:** Accepted
- **Date:** 2026-11-28
- **Refined by:** [0098](0098-live-decisions-at-the-close.md) (2026-12-09, #819): the appended live session may hold stand-in rows, marked `stand_in` (capture version 3), for live `at_close` only. [0159](0159-a-backtest-reads-one-file-per-date.md) (proposed 2026-12-28, #1642): a backtest's Universe rows are one file per date, and their hash is recorded when the run ends, not in the run package.
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), section 4.11

## Decision

Each run captures the data it used: Universe query results for every decision date, the metric values rules read, and the prices used for orders and valuation. The capture is written as run-scoped Parquet with a content hash recorded in the run package.

- Re-running a run ID uses its capture and reproduces it exactly.
- A new run of the same strategy on current data gets a new capture; comparing hashes shows data drift.
- Live runs append each session's inputs.
- Optimization candidates share a capture when their queries are identical; otherwise each has its own.

A versioned, bitemporal warehouse is not part of version 1.

## Why

The warehouse is rewritten by reloads, deduplication and retroactive split adjustment, so querying it again cannot reproduce a past run. Capture is bounded: at most `limit` rows per decision date, plus prices for traded symbols.

## Consequences

Run artifacts grow, and retention needs a policy (ADR to follow if size matters). Results always state which capture they came from.
