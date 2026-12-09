# 0061. A run's session record is projected into queryable run facts, and one reader serves Studio and MCP

- **Status:** Accepted (2026-12-04, #325); partly deferred by 0064
- **Date:** 2026-12-04
- **Amended:** 2026-12-09 (#805), rule 1: the trace also records the `row` fields a rule's condition read, with their values, as it records state values. Rule 2's reader join from the capture is deferred by 0064 and the capture is kept only in the run's LEAN project, so today no reader can show why a row-based rule fired. Only the fields a condition names are copied (a handful per rule), never the whole row. In Universe, which evaluates every captured row, they are copied only for rows the record keeps (members, and rows a rule matched, as rule 2 already limits), so the blob grows with the decisions explained rather than with the universe; market, regime and parameter values stay uncopied until a reader needs them. Need: the #761 proof (runs 301614c3, 91773506), where worked examples and authors couldn't explain row-based rules. An addition to the trace (0066); accepted by the Lead 2026-12-09 (ADR 0065 rule 8)
- **Refined by:** [0096](0096-decide-and-trade-at-the-close.md) (2026-12-09, #816): the `run_session` row of rule 2's table keeps its two columns, but under `at_close` the data date and the decision session are equal (0096 rule 3). The document's schedule says which applies.
- **Context doc:** [system-architecture.md](../architecture/system-architecture.md) (layers and owners); [slot-authoring.md](../architecture/slot-authoring.md) §2 (pipeline line). Builds on [0014](0014-run-input-capture.md), [0015](0015-timing-price-basis-stops.md), [0025](0025-v3-only.md), [0029](0029-application-boundaries.md), [0036](0036-risk-sign-off.md), [0053](0053-bucket-aggregation.md). Issue #324.

## Context

Each Studio slot tab should show what a run did: which tickers the Universe rules kept, which Alpha rule fired, why Portfolio sized or skipped a name, which stops Risk set and where they stood, and what Execution asked for against what filled. The runtime records most of this per session, slot and ticker, but as one JSON blob per run, which every reader decodes whole (`backtest_report.py`, page cap 40 sessions). Studio's Backtest view reads a LEAN-era artifact that version 3 runs never write, so it shows none of it. Three things are not recorded at all: the stop in force per position, the state values a rule read (`pos`, `acct`, `cand`, `sym`, `grp` are built in-run, and the capture holds only market rows), and which Risk pass produced an effect. This record decides where run results live, what the runtime adds, and how results are read, so every tab and every agent sees the same numbers.

## Decision

1. **The blob stays the source.** `v3_sessions` remains the run's own record. The runtime adds to it:
   - per position and session: the stop in force and its source rule;
   - per rule trace: the values of every state path its condition read, the values of every `row` field it read (amended 2026-12-09), and the Risk `pass`.
2. **Run facts are derived from the blob** into ClickHouse tables owned by SigmaRail core:

   | Table | Row | Holds |
   |---|---|---|
   | `run_session` | run × decision session | data date and decision session as separate columns (0015); equity, cash, exposure, drawdown, pause; the regime record; allocation limits; a `skipped` reason; counts per slot |
   | `run_slot_row` | run × session × slot × ticker | rule id, status, unknown paths, skipped reason, effects, `stopped_by`, `also_true`, Risk `pass`, state values read; `in_universe`; for Portfolio the allocation `Decision` (status: kept, retargeted, increased, capped_room, exited, added, capped_max_weight, scaled, skipped, clipped; weight, requested, limit, reason); for Execution `unsized`, `side_changed`, `no_price` |
   | `run_position` | run × session × ticker held | quantity, weight, entry values, stop in force and its rule |
   | `run_order` | run × order | the intent (target, session it was for), submission, status (`pending`, `partially_filled`, `filled`, `canceled`, `rejected`) and the `expired` flag, fill price, quantity, fees, fill session |

   Universe rows are stored for members and for rows a Universe rule matched; other captured rows are only counted in `run_session`. Row values from the capture (0014) are joined by the reader, not copied.
3. **Projection** runs as a backend job when the run record turns complete. It is idempotent, carries `projector_version`, and a new version re-derives runs from their blobs. Until a run is projected the reader answers from the blob. A test checks the tables against the blob on synthetic runs.
4. **One reader.** One GraphQL query, `runFacts(run, view, from, to, tickers, cursor)`, where `view` is `overview` or a slot name, serves Studio and one MCP tool. It replaces the session-record tool and its 40-session cap with 260 sessions per call. Tenant access uses the existing run ownership check. `overview` includes the run's evidence status and Risk sign-off (0036).
5. **Long ranges** of `run_session` use 0053's calendar buckets: counts sum, equity and cash take the bucket's last session, exposure is the mean, drawdown the maximum.
6. **Run results leave `studio/`** (0029): both DDL files of `strategy_run_artifacts` and the readers in `studio/screens/run_artifacts.py` move to SigmaRail core.

## Why

The blob already holds most of what the tabs need; deriving tables keeps the runtime writing one record and lets the projection improve without re-running backtests. The three additions are the minimum to explain Risk and state-reading rules. One query keeps Studio and agents on the same numbers, and one MCP tool instead of six keeps the tool list short.

Rejected:
- **The runtime writing the tables:** the LEAN algorithm would call ClickHouse (0029), and the blob would stop being the one source.
- **Paging the blob better:** every read still decodes the whole run.
- **Storing every captured Universe row:** millions of rows per run for a count the session row already holds.

## Consequences

- Studio's Backtest view moves to `runFacts`; the `backtest_day_snapshots` path is removed for version 3 runs (0025).
- Existing runs are projected from their blobs; runs recorded before rule 1's additions show no stop levels or state values.
