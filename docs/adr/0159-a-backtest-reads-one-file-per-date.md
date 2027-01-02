# 0159. A backtest's Universe rows are one file per date, and their hash is recorded when the run ends

- **Status:** Accepted (2026-12-28, #1647). Rules 1, 3 and 5 amended and rules 8 and 9 added 2027-01-02 ([#1669](https://github.com/SigmaRail/sigmarail/issues/1669)): a file holds the stocks the Universe lists that day, with their prices, and the run asks for any other stock it needs; the simulation follows only the stocks the run orders or holds
- **Date:** 2026-12-28
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), section 4.11. Changes [0014](0014-run-input-capture.md): where a backtest's Universe rows are kept, and where and when their hash is recorded. Extends [0099](0099-live-session-inputs.md) rules 2 and 3 to backtests.
- **Need:** a backtest should start sooner and read its data as paper does ([#1642](https://github.com/SigmaRail/sigmarail/issues/1642), part B of the [design](https://github.com/SigmaRail/sigmarail/issues/1642#issuecomment-8168802167)). The owner agreed on 2026-12-28 that the hash is recorded when the run ends: "Yes to everything" ([comment](https://github.com/SigmaRail/sigmarail/issues/1642#issuecomment-8173544181)).
- **Cost:** no tables, rows or populate time. The rows take about the same disk space as in the package file, plus one index line per date.

## Decision

1. **One file per data date.** A backtest's Universe rows are written to `capture/<date>.json`, with one line per file in `capture/index.jsonl` holding its date and hash. This is the format paper reads. Each date's file holds the stocks the Universe query lists that day: their fields, their cost rows, their price bar, and the dividends and splits that take effect that day. It also holds the splits that take effect at the next session, which a decision before that session's open works in. The bars are the ones LEAN's own price source gives the simulation: the same rows, scaling and rounding. A dividend is the exact amount per share, as in paper's files; the simulation still pays LEAN's amount, which LEAN rounds to whole cents. A backtest's files leave out the benchmark and the load time, and `others` is empty: rule 8 covers the stocks a date doesn't list.
2. **One reader.** The algorithm reads a backtest's file with the code that reads a paper session's file, and each decision records the file's hash, as in paper. A backtest keeps one date in memory at a time.
3. **The files are written and checked before the first decision.** The worker gives the run the hash of the index it wrote, as a LEAN parameter beside the package's hash. An index with another hash, a missing file, or a file whose hash isn't the one in the index stops the run. The worker compares the index again before it records the hash, with the lines it added for the run's requests (rule 8); if anything else changed, the run fails.
4. **The package holds no rows.** Its `capture` has the fields and the statement hash, as a paper package's does. The run spec's `data_snapshot` names the ClickHouse source only. So the package hash covers the document, the settings and the query, and no longer the rows.
5. **The hash of the rows is recorded when the run ends.** A finished run's session record has `capture_index_sha256`, the hash of `capture/index.jsonl`. A run that is unfinished, failed or cancelled has none, and nothing is shown in its place.

   It covers what the run's data files hold, the answers to its requests included: the Universe rows, the market rows and cost rows the strategy uses, the bars, dividends and splits in the files, the classification counts, the fields and the statement hash. It doesn't cover the price bars, dividends, splits or benchmark prices used in the simulation, which are still read separately. LEAN supplies those while the run is under way and no hash records them. None of the three hashes in rule 7 covers them either, before this record or after it: the run spec names only the benchmark's ticker.
6. **Runs made before this keep what they recorded.** Their hash stays in `data_snapshot`, and a package that holds its rows can still be run.

7. **Three served hashes change meaning for new backtests.** Equal values no longer mean equal rows; an equal `capture_index_sha256` is what shows that.

| Hash in run facts | What it covers for a new backtest | What it covered before |
|---|---|---|
| `run_package.capture` | the query's fields and statement hash | those and every captured row |
| `run_package.package` | the document, parameters, run spec and that `capture` | the same, with the rows |
| `run_package.run_spec` | the run spec, whose `data_snapshot` names the ClickHouse source only | the run spec with the rows' hash in `data_snapshot` |

8. **A run asks for the other stocks it needs.** At each session the run may hold a stock, have an order for it that is still working or have a live signal for it although the Universe doesn't list it that day. An order that ended with the session before doesn't count. The algorithm then asks the worker, through a small file in the run's `capture` folder that names the session's data date and the stocks. The worker answers with those stocks' rows, cost rows, bars, dividends and splits for that date and the run's next sessions, 21 in all, so a stock held for a year is asked for about once a month.
   - **No later data is read.** A request names no date after the one being decided. The answer is one file per date, and the algorithm opens a date's file only when it decides on that date.
   - **A missing answer is never an unknown value.** An answer that fails, doesn't come within two minutes, or isn't what the index says stops the run with that reason. So does reading a row for a stock that is neither listed nor asked for. A stock that was asked for and has no row that day reads as unknown, as before.
   - **The hash covers the answers.** The worker adds each answer file's line, with its request number, to the end of the index. The algorithm checks that the lines it already had are unchanged, and each file against its line.
   - **A rerun asks the same.** Requests depend only on the strategy's own state, so the same inputs and data give the same requests, answers and index.

   The files are described in `sigmarail_lab/v3/run_requests.py`. Paper doesn't ask: its files already hold the stocks it follows ([0099](0099-live-session-inputs.md)).

9. **The simulation follows only the stocks the run orders or holds.** A backtest starts with the benchmark alone. A stock joins when its first order is about to be sent, with the decision's bar from its file, and leaves once it has no shares, no open order and no fill still to count. It joins again at its next order. LEAN values, fills, splits and pays dividends on a followed stock as it always did.
   - **Prices load with the day's orders.** The stocks a session orders are loaded together, each for the whole run, at most 250 in a statement. The day's other stocks are loaded with them while there is room: the prices of at most 2,000 stocks are kept, or of those followed if they are more. A stock dropped from memory is loaded again when it is needed.
   - **A stock's first session.** LEAN has no bar yet for a stock that just joined and doesn't trade that day, so the algorithm gives it the decision's bar again, as LEAN repeats the last bar of a stock it already follows. It does this before LEAN looks at the orders.
   - **Prices must have been read.** A query for them that fails is sent once more, and a second failure stops the run. LEAN would go on, and a stock just ordered would keep its last price.
   - **Splits and dividends must have been read.** LEAN's price source goes on without them when its query fails. The algorithm checks after each load and at the end of the run, and stops with that reason.
   - **The record's `corporate_actions`** are those of the stocks followed that day, not of every stock ever listed.

   This is for backtests. Paper and live runs subscribe their stocks as before. The rules are in `sigmarail_lab/v3/followed.py` and `price_loading.py`.

**Owner's answer on rule 7 (2026-12-28):** asked "Is it OK for the three starting fingerprints to stop covering the data itself?", the owner answered "Yes" ([comment](https://github.com/SigmaRail/sigmarail/issues/1642#issuecomment-8174358312)).

## Why

The package hash had to be known before LEAN started, so every row had to be read first. A hash over the index of files can be completed as files are added, which part C of the issue needs. With one format, a difference between paper and a backtest can't come from two readers.

Reading every stock the run ever lists on every date (rule 8's reason) grew with stocks times dates: in a run of 633 sessions, 1,037,162 such rows were read and 145 were needed.

Subscribing every stock ever listed (rule 9's reason) took memory for each, held or not: a run of 20 years ran out while LEAN opened their feeds.

Rejected: keeping a stock's rows in the files for some sessions after it leaves the list. In that run 21 sessions would have covered every need, with 126,554 extra rows and at least one more statement a month. Without them, the run made 21 requests, and a longer holding would still need requests.

Rejected: a second hash over the rows in their old form. It would need every row in one place again, only to compare new runs with old ones.

## Consequences

- Two finished runs with the same `capture_index_sha256` read the same Universe, market and cost rows, and the same prices in their files. They can still differ in the prices the simulation used (rule 5), so an equal hash alone doesn't show that two runs had all the same data. To see on which date two runs differ, compare `capture_sha256` in the `decisions` of their session records (`strategy_run_artifacts`, type `v3_sessions`). No API serves it: run facts returns `capture_index_sha256` only.
- Paper's package has never held its rows, so rule 7 already describes paper.
- The hash of an older run and of a new one can't be compared.
- The fills, orders and values of a run don't change.
- The listed stocks are still read before the run starts; the others are read while it runs. The worker reads the `build_state` date fingerprints of the tables the run uses, up to its last date, before the capture, after each answer and once the run has finished. If they differ the data was loaded in between, and the run stops or its result is refused. A change that leaves no date fingerprint isn't noticed.
