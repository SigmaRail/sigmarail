# 0159. A backtest's Universe rows are one file per date, and their hash is recorded when the run ends

- **Status:** Proposed
- **Date:** 2026-12-28
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), section 4.11. Changes [0014](0014-run-input-capture.md): where a backtest's Universe rows are kept, and where and when their hash is recorded. Extends [0099](0099-live-session-inputs.md) rules 2 and 3 to backtests.
- **Need:** a backtest should start sooner and read its data as paper does ([#1642](https://github.com/SigmaRail/sigmarail/issues/1642), part B of the [design](https://github.com/SigmaRail/sigmarail/issues/1642#issuecomment-8168802167)). The owner agreed on 2026-12-28 that the hash is recorded when the run ends: "Yes to everything" ([comment](https://github.com/SigmaRail/sigmarail/issues/1642#issuecomment-8173544181)).
- **Cost:** no tables, rows or populate time. The rows take about the same disk space as in the package file, plus one index line per date.

## Decision

1. **One file per data date.** A backtest's Universe rows are written to `capture/<date>.json`, with one line per file in `capture/index.jsonl` holding its date and hash. This is the format paper reads. A backtest's files leave out what LEAN supplies to it (price bars, dividends, splits, the benchmark) and the load time.
2. **One reader.** The algorithm reads a backtest's file with the code that reads a paper session's file, and each decision records the file's hash, as in paper. A backtest keeps one date in memory at a time.
3. **The files are written and checked before the first decision.** A missing file, a file whose hash isn't the one in the index, or a second index line for a date stops the run.
4. **The package holds no rows.** Its `capture` has the fields and the statement hash, as a paper package's does. The run spec's `data_snapshot` names the ClickHouse source only. So the package hash covers the document, the settings and the query, and no longer the rows.
5. **The hash of the rows is recorded when the run ends.** A finished run's session record has `capture_index_sha256`, the hash of `capture/index.jsonl`. A run that is unfinished, failed or cancelled has none, and nothing is shown in its place.
6. **Runs made before this keep what they recorded.** Their hash stays in `data_snapshot`, and a package that holds its rows can still be run.

## Why

The package hash had to be known before LEAN started, so every row had to be read first. A hash over the index of files can be completed as files are added, which part C of the issue needs. With one format, a difference between paper and a backtest can't come from two readers.

Rejected: a second hash over the rows in their old form. It would need every row in one place again, only to compare new runs with old ones.

## Consequences

- Two finished runs with the same `capture_index_sha256` read the same Universe rows. To see on which date two runs differ, compare the decisions' `capture_sha256`.
- `run_package.capture` in run facts is, for a new backtest, the hash of the fields and the statement hash. Equal values there no longer mean equal rows. It is already so for paper.
- The hash of an older run and of a new one can't be compared.
- The rows, fills, orders and values of a run don't change.
- The whole capture is still read before the run starts. Reading it as the run goes is part C.
