# 0161. A paper strategy's results are numbered lines in its session index

- **Status:** Accepted (2026-12-30, #1654)
- **Date:** 2026-12-29
- **Context doc:** docs/architecture/system-architecture.md (paper deployments); ADR 0099, 0150
- **Need:** a running paper strategy's performance and activity can't be tracked today: nothing records its equity or cash per session, and M3's paper start is 7 January. Issue 1654, [scope check](https://github.com/SigmaRail/sigmarail/issues/1654#issuecomment-8206830990): "the engine writes one line per session close (equity and cash) and the missing order-status lines to the append-only session index, because history that was never recorded can't be rebuilt"; [owner](https://github.com/SigmaRail/sigmarail/issues/1654#issuecomment-8206585727): "Yes, same tables" for paper results.
- **Cost:** no table. Two to four more index lines per order and one per session; two fields in the saved account (version 3).

## Decision

1. `sessions/index.json` is the one record of a paper run's results. It gains a `close` line per session (equity; cash, settled plus unsettled), an `order` line for each status change that is no fill, and `void` lines. A session's close is priced when, at a price ask made at or after it and answered in full, every ticker held has its price from a bar of that session; the saved account names the last session priced so (`close_priced`). A ticker's last bar of the session is its close, also one that finished before the process started; such a bar sets the price only and no order fills on it, and a later bar of the session replaces an earlier one at every such ask. The day's splits are applied first. A close that can't be priced with certainty stays unpriced: a ticker held with no bar of the session, a day whose list of splits never came, or a held ticker whose share count the splits left in doubt. A session whose close was never priced has no `close` line and no line of another kind; when it ends, the engine raises one `close_unpriced` alert for it, with what kept the last full answer from pricing it (the ticker and a split or stock dividend not applied, the ticker with no bar of the session, or the list of splits that never came), or that no ask at or after the close was answered in full. The alert is not raised again for that session, also after a restart.
2. A result line carries `seq`, numbered from 1 by the one count the saved account keeps. A number names one line at most; one whose line could not be written is a gap. Lines that are no result carry none. A line's place in the file means nothing.
3. An order line carries `order_ref`, the `seq` of the order's first line, and `BrokerId`, LEAN's own list of the brokerage's order ids; `[]` under LEAN's paper or backtesting brokerage.
4. The saved account holds `results_seq`. A line is written and synced before the save that reflects it, and a line that fails after it took its number, whatever the error, raises, and from then on the process saves nothing. The process goes on trading. The first order or fill line lost so raises one `results_not_saved` alert, and `engine-status.json` carries `saving_stopped_since` (UTC) from then on; the key is absent while the account is saved. Only the `close` line is tried again: at every price pass (5 seconds), under the same number, before the session's orders expire, and saving starts again once it is in the file. One still unwritten when the next session starts is given up: that session has no `close` line, its number stays a gap, the engine's log says so, and saving starts again, since a close line reflects nothing else in the account. A `dividend` or `split` line is the exception: it is saved, numbered, in the account by the save that applies the action, and written right after; a restart writes one still unwritten.
5. At a restart each result line above the saved `results_seq` gets one `void` line; numbering goes on from the highest number seen. One live `close` line per session.
6. Keys are added, never renamed or given a new meaning; any other change is a new `kind`.

## Why

A fill line can reach the file when the account that holds it was never saved. Without a number and the account's own mark, no later reader can tell which lines happened. Lines never written can't be rebuilt.

## Consequences

The index stays append-only (0150 rule 10). Sessions recorded before this image can't be loaded as results. The tables are 0162 (backtests); who copies a paper run's rows is undecided.
