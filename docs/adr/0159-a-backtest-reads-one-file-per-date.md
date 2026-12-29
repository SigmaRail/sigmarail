# 0159. A backtest's Universe rows are one file per date, and their hash is recorded when the run ends

- **Status:** Accepted (2026-12-28, #1647)
- **Date:** 2026-12-28
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), section 4.11. Changes [0014](0014-run-input-capture.md): where a backtest's Universe rows are kept, and where and when their hash is recorded. Extends [0099](0099-live-session-inputs.md) rules 2 and 3 to backtests.
- **Need:** a backtest should start sooner and read its data as paper does ([#1642](https://github.com/SigmaRail/sigmarail/issues/1642), part B of the [design](https://github.com/SigmaRail/sigmarail/issues/1642#issuecomment-8168802167)). The owner agreed on 2026-12-28 that the hash is recorded when the run ends: "Yes to everything" ([comment](https://github.com/SigmaRail/sigmarail/issues/1642#issuecomment-8173544181)).
- **Cost:** no tables, rows or populate time. The rows take about the same disk space as in the package file, plus one index line per date.

## Decision

1. **One file per data date.** A backtest's Universe rows are written to `capture/<date>.json`, with one line per file in `capture/index.jsonl` holding its date and hash. This is the format paper reads. A backtest's files leave out what LEAN supplies to it (price bars, dividends, splits, the benchmark) and the load time.
2. **One reader.** The algorithm reads a backtest's file with the code that reads a paper session's file, and each decision records the file's hash, as in paper. A backtest keeps one date in memory at a time.
3. **The files are written and checked before the first decision.** The worker gives the run the hash of the index it wrote, as a LEAN parameter beside the package's hash. An index with another hash, a missing file, or a file whose hash isn't the one in the index stops the run. The worker compares the index again before it records the hash; if it changed, the run fails.
4. **The package holds no rows.** Its `capture` has the fields and the statement hash, as a paper package's does. The run spec's `data_snapshot` names the ClickHouse source only. So the package hash covers the document, the settings and the query, and no longer the rows.
5. **The hash of the rows is recorded when the run ends.** A finished run's session record has `capture_index_sha256`, the hash of `capture/index.jsonl`. A run that is unfinished, failed or cancelled has none, and nothing is shown in its place.

   It covers what the run's data files hold for each date: the Universe rows (its members, and the tickers read during the run), the market rows and cost rows the strategy uses, the classification counts, the fields and the statement hash. It doesn't cover the price bars, dividends, splits or benchmark prices used in the simulation. LEAN supplies those while the run is under way and no hash records them. None of the three hashes in rule 7 covers them either, before this record or after it: the run spec names only the benchmark's ticker.
6. **Runs made before this keep what they recorded.** Their hash stays in `data_snapshot`, and a package that holds its rows can still be run.

7. **Three served hashes change meaning for new backtests.** Equal values no longer mean equal rows; an equal `capture_index_sha256` is what shows that.

| Hash in run facts | What it covers for a new backtest | What it covered before |
|---|---|---|
| `run_package.capture` | the query's fields and statement hash | those and every captured row |
| `run_package.package` | the document, parameters, run spec and that `capture` | the same, with the rows |
| `run_package.run_spec` | the run spec, whose `data_snapshot` names the ClickHouse source only | the run spec with the rows' hash in `data_snapshot` |

**Owner's answer on rule 7 (2026-12-28):** asked "Is it OK for the three starting fingerprints to stop covering the data itself?", the owner answered "Yes" ([comment](https://github.com/SigmaRail/sigmarail/issues/1642#issuecomment-8174358312)).

## Why

The package hash had to be known before LEAN started, so every row had to be read first. A hash over the index of files can be completed as files are added, which part C of the issue needs. With one format, a difference between paper and a backtest can't come from two readers.

Rejected: a second hash over the rows in their old form. It would need every row in one place again, only to compare new runs with old ones.

## Consequences

- Two finished runs with the same `capture_index_sha256` read the same Universe, market and cost rows. They can still differ in price bars, dividends, splits or benchmark prices (rule 5), so an equal hash alone doesn't show that two runs had all the same data. To see on which date two runs differ, compare `capture_sha256` in the `decisions` of their session records (`strategy_run_artifacts`, type `v3_sessions`). No API serves it: run facts returns `capture_index_sha256` only.
- Paper's package has never held its rows, so rule 7 already describes paper.
- The hash of an older run and of a new one can't be compared.
- The rows, fills, orders and values of a run don't change.
- The whole capture is still read before the run starts. Reading it as the run goes is part C.
