# 0161. A paper strategy's results are numbered lines in its session index

- **Status:** Proposed
- **Date:** 2026-12-29
- **Context doc:** docs/architecture/system-architecture.md (paper deployments); ADR 0099, 0150
- **Need:** a running paper strategy's performance and activity can't be tracked today: nothing records its equity or cash per session, and M3's paper start is 7 January. Issue 1654, [scope check](https://github.com/SigmaRail/sigmarail/issues/1654#issuecomment-8206830990): "the engine writes one line per session close (equity and cash) and the missing order-status lines to the append-only session index, because history that was never recorded can't be rebuilt"; [owner](https://github.com/SigmaRail/sigmarail/issues/1654#issuecomment-8206585727): "Yes, same tables" for paper results.
- **Cost:** no table. Two to four more index lines per order and one per session; one field in the saved account (version 3).

## Decision

1. `sessions/index.json` is the one record of a paper run's results. It gains a `close` line per session (equity; cash, settled plus unsettled), an `order` line for each status change that is no fill, and `void` lines. A session whose close no process priced has no `close` line.
2. A result line carries `seq`, numbered from 1 by the one function that writes them. Lines that are no result carry none. A line's place in the file means nothing.
3. An order line carries `order_ref`, the `seq` of the order's first line, and `BrokerId`, LEAN's own list of the brokerage's order ids; `[]` under LEAN's paper or backtesting brokerage.
4. The saved account holds `results_seq`. A line is written and synced before the save that reflects it.
5. At a restart each result line above the saved `results_seq` gets one `void` line; numbering goes on from the highest number seen. One live `close` line per session.
6. Keys are added, never renamed or given a new meaning; any other change is a new `kind`.

## Why

A fill line can reach the file when the account that holds it was never saved. Without a number and the account's own mark, no later reader can tell which lines happened. Lines never written can't be rebuilt.

## Consequences

The index stays append-only (0150 rule 10). Sessions recorded before this image can't be loaded as results. The tables are 0162 (backtests); who copies a paper run's rows is undecided.
