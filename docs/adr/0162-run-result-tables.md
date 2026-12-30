# 0162. A backtest's results are loaded into five tables, from its stored record

- **Status:** Accepted (2026-12-30, #1654)
- **Date:** 2026-12-29
- **Context doc:** [system-architecture.md](../architecture/system-architecture.md) (runs and reports); ADR [0061](0061-run-facts-and-tab-readers.md), [0064](0064-defer-unneeded-scope.md), [0133](0133-work-folder-staging-channel.md)
- **Need:** owner, [#1654](https://github.com/SigmaRail/sigmarail/issues/1654): ["Let's also attempt to populate the backtest data into the new tables?"](https://github.com/SigmaRail/sigmarail/issues/1654#issuecomment-8207067342) and "Let's not load too many back tests. We just want a couple samples to work with"; "Yes, same tables" for paper results later.
- **Cost:** five tables, at most about 20,000 rows a run; two or three sample runs loaded; a load opens one stored record at a time (under 3 s and about 400 MB for the largest, 163 MB of JSON). One load command to maintain.

## Decision

1. `run_order_event`, `run_cash_event`, `run_close`, `run_trade` and the marker `run_result_load` hold a run's results. They are separate from the tables named in 0061 rule 2, which stay deferred and unchanged (0064).
2. The stored record stays the source (0061 rule 1). Rows are built only from it and from LEAN's own closed trades, by one function with a `projector_version`; a run with no current marker is answered from its record.
3. A copied column keeps its source's spelling (`profitLoss`, `BrokerId`); a worked-out column says its formula. Unknown is null. An order event whose `fill_quantity`, `status` or order's `symbol` is missing or can't be read has no row: the load refuses the run and names the order ([#1674](https://github.com/SigmaRail/sigmarail/issues/1674)), since none of the three has a null that reads true (a fill of no shares is 0, and both names are part of what the row is). A cash event's `amount` is worked out, because the record gives every event of a session the same `cash_after`: a dividend is `distribution` x `quantity_after`, and a split is what is left of the session's cash change, null when it can't be told apart.
4. A load builds the run's rows and checks shares, cash, each session's cash-event amounts against its cash change, row numbers and LEAN's trade count and summed profit; then it deletes the run's marker and rows, inserts, counts what was stored, and writes the marker last. A failed check leaves no rows and no marker.
5. The Lead runs the load from the work folder (0133), for runs named one by one. Nothing loads by itself after a backtest, and there is no refill. 0061 rule 3 has a backend job project each completed run and derive it again on a new version: this hand-run load is a continued deferral of that rule (0064), not its replacement.
6. `BrokerId` links an order row to `broker_orders.brokerage_order_id` as a check only. No performance figure reads the account tables.
7. The tables are defined in `src/sigmarail/sql/operations/run_results.sql` and created by the load command when missing. They are not core schema: `sql/schema` holds provider data only and is a locked Spec source.

## Why

Questions across orders, closes and trades now mean decoding a record of up to 163 MB per run. Decisions are 61 to 95% of those bytes and stay in the record; the rest fits in small rows.

## Consequences

`strategy_runs` is unchanged. ADR 0084's keys are added when 0084 is built. A running paper strategy's rows use the same tables under a later decision; who writes them is undecided. The tables have no catalog entry and no query surface yet.
