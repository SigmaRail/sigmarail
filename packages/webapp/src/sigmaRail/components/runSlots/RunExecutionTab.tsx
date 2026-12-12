import { useMemo, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import type { BacktestReport } from "../../types";

import { orderSlippageWords, SLIPPAGE_EXPLANATION, SLIPPAGE_NOT_RECORDED } from "../../lib/costWords";
import { NotRecorded } from "./RunFactsProgress";
import { cell, RunSlotShell, SessionCell, SessionDetail } from "./RunSlotShell";
import {
  executionSessionSummary,
  executionTotals,
  intentFor,
  notPlaced,
  orderOrigin,
  orderPurpose,
  orderTypeWords,
  purposeCounts,
  type OrderRecord,
  type SlotRow,
} from "./runSlotModel";
import { useRuleName } from "./ruleNames";
import { useRunFactsPages } from "./useRunFactsPages";
import { formatMoney } from "../../lib/format";

// Fees and prices keep their cents (#1003).
const money = (v: number) => formatMoney(v, { digits: 2 });
const price = (v: number | null | undefined) => formatMoney(v, { digits: 2 });
const STATUS_WORDS: Record<string, string> = {
  filled: "Filled",
  partially_filled: "Partly filled",
  canceled: "Canceled",
  rejected: "Rejected",
  pending: "Pending",
};

function orderPrice(o: OrderRecord): string {
  const parts = [];
  if (o.limit != null) parts.push(`limit ${price(o.limit)}`);
  if (o.stop != null) parts.push(`stop ${price(o.stop)}`);
  if (o.attach_stop != null) parts.push(`protective stop ${price(o.attach_stop)}`);
  return parts.join(", ");
}

function ExecutionSession({ row }: { row: SlotRow }) {
  const orders = (row.orders ?? []) as OrderRecord[];
  const unplaced = notPlaced(row);
  const ruleName = useRuleName("execution");
  return (
    <SessionDetail testId="execution-session" slot="Execution" row={row}>
      {!orders.length && !unplaced.length ? <p className="text-ink-muted">No orders were placed for this session.</p> : null}
      {orders.length ? (
        <table className="w-full text-[11px]">
          <thead className="text-[10px] uppercase text-ink-muted">
            <tr>
              <th className="px-2 py-1 text-left font-medium">Ticker</th>
              <th className="px-2 py-1 text-left font-medium">What for</th>
              <th className={`${cell} font-medium`}>Shares</th>
              <th className="px-2 py-1 text-left font-medium">Type</th>
              <th className="px-2 py-1 text-left font-medium">Status</th>
              <th className={`${cell} font-medium`}>Filled</th>
              <th className={`${cell} font-medium`}>Fees</th>
              <th className="px-2 py-1 text-left font-medium">Rule</th>
            </tr>
          </thead>
          <tbody>
            {orders.map((o) => {
              const intent = intentFor(row, o);
              const purpose = orderPurpose(o, intent);
              const prices = orderPrice(o);
              return (
                <tr key={o.order_id} data-order={o.order_id} className="border-t border-line/60 align-top">
                  <td className="px-2 py-1 font-mono">{o.symbol}</td>
                  <td className="px-2 py-1" data-purpose={purpose?.kind ?? "not_recorded"}>
                    {purpose ? purpose.words : <span className="text-ink-muted">not recorded</span>}
                  </td>
                  <td className={cell}>{o.quantity > 0 ? `+${o.quantity}` : o.quantity}</td>
                  <td className="px-2 py-1">
                    {orderTypeWords(o.order_type)}
                    {prices ? <span className="text-ink-muted"> · {prices}</span> : null}
                  </td>
                  <td className="px-2 py-1">
                    {STATUS_WORDS[o.status] ?? o.status}
                    {o.expired ? <span className="text-ink-muted"> (expired at the close)</span> : null}
                  </td>
                  <td className={cell}>{o.fill_quantity ? `${o.fill_quantity} @ ${price(o.fill_price)}` : "—"}</td>
                  <td className={cell}>
                    {money(o.fees ?? 0)}
                    {orderSlippageWords(o) ? (
                      <span data-testid="order-slippage" className="block text-left text-[10px] text-ink-muted">{orderSlippageWords(o)}</span>
                    ) : null}
                  </td>
                  <td className="px-2 py-1">
                    {orderOrigin(o, ruleName) ?? <span className="text-ink-muted">not recorded</span>}
                    {o.setup ? <span className="text-ink-muted"> · entry setup “{o.setup}”</span> : null}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      ) : null}
      {unplaced.length ? (
        <div data-testid="execution-not-placed">
          <p className="font-medium">Not placed:</p>
          <ul className="list-disc pl-5">
            {unplaced.map((u, i) => (
              <li key={`${u.symbol}-${i}`}>
                <span className="font-mono">{u.symbol}</span>: {u.why}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </SessionDetail>
  );
}

/**
 * The run's Execution tab (#330): the orders placed for each session with their status, fill,
 * shares and fees, the intent and rule behind each, what could not be placed, and cost totals.
 */
export function RunExecutionTab({ runId }: { runId: string }) {
  const facts = useRunFactsPages(runId, "execution");
  const { rows } = facts;
  const [picked, setPicked] = useState<string | null>(null);
  // The run's stated slippage, from its report when the page has read it (#865).
  const report = useQueryClient().getQueryData<BacktestReport>(["backtest-report", runId]);
  const statedSlippage = (report?.costs?.slippage_bps ?? 0) > 0;
  // Most sessions place nothing; the table starts on the ones that did (#871).
  const [onlyWithOrders, setOnlyWithOrders] = useState(true);
  const summaries = useMemo(() => rows.map(executionSessionSummary), [rows]);
  const totals = useMemo(() => executionTotals(summaries), [summaries]);
  const purposes = useMemo(() => purposeCounts(rows), [rows]);
  const pickedRow = rows.find((r) => r.session === picked) ?? null;
  const shownSummaries = onlyWithOrders
    ? summaries.filter((s) => s.orders > 0 || s.notPlaced > 0 || s.skipped != null)
    : summaries;
  const anyActivity = summaries.some((s) => s.orders > 0 || s.intents > 0 || s.notPlaced > 0);

  return (
    <RunSlotShell facts={facts} slot="Execution" testId="run-execution">
      {rows.length && !anyActivity ? <p className="text-ink-muted">No orders were placed in these sessions.</p> : null}
      {anyActivity ? (
        <>
          <p data-testid="run-execution-totals">
            Loaded sessions: {totals.orders} orders, {totals.filled} filled, {totals.rejected} rejected, {totals.canceled}{" "}
            canceled; fees {money(totals.fees)}.
          </p>
          <p data-testid="run-execution-purposes" className="text-ink-muted">
            What they were for: {purposes.open} opened a position, {purposes.add} added to one, {purposes.trim} trimmed one,{" "}
            {purposes.close} took one to zero shares (a share target of zero)
            {purposes.protective_stop ? `, ${purposes.protective_stop} were protective stops` : ""}
            {purposes.not_recorded
              ? `; for ${purposes.not_recorded} the run kept no share target, so what they were for can't be told`
              : ""}. An add or trim
            resizes a position already held to the share target recorded for that session. These count orders by what
            they were placed for; Trades counts a closed trade each time a fill reduces a position, matched to the
            shares bought oldest first, whichever order filled (a trim or a protective stop included), so the two counts
            can differ.
          </p>
          <label className="flex items-center gap-2 text-[11px] text-ink-muted">
            <input
              type="checkbox"
              data-testid="execution-only-with-orders"
              checked={onlyWithOrders}
              onChange={(e) => setOnlyWithOrders(e.target.checked)}
            />
            Only sessions with orders ({shownSummaries.length} of {summaries.length})
          </label>
          <div className="overflow-x-auto">
            <table data-testid="run-execution-sessions" className="w-full min-w-[560px] text-[11px]">
              <caption className="pb-1 text-left text-ink-muted">Orders placed for each session and how they ended. Pick a session for its orders.</caption>
              <thead className="text-[10px] uppercase text-ink-muted">
                <tr>
                  <th className="px-2 py-1 text-left font-medium">Session</th>
                  <th className={`${cell} font-medium`}>Orders</th>
                  <th className={`${cell} font-medium`}>Filled</th>
                  <th className={`${cell} font-medium`}>Partly</th>
                  <th className={`${cell} font-medium`}>Canceled</th>
                  <th className={`${cell} font-medium`}>Rejected</th>
                  <th className={`${cell} font-medium`}>Not placed</th>
                  <th className={`${cell} font-medium`}>Fees</th>
                </tr>
              </thead>
              <tbody>
                {shownSummaries.map((s) => (
                  <tr key={s.session} className={`border-t border-line/60 ${s.session === picked ? "bg-accent-soft" : ""}`}>
                    <SessionCell session={s.session} skipped={s.skipped} onPick={setPicked} />
                    <td className={cell}>{s.orders}</td>
                    <td className={cell}>{s.filled}</td>
                    <td className={cell}>{s.partly}</td>
                    <td className={cell}>{s.canceled}</td>
                    <td className={cell}>{s.rejected}</td>
                    <td className={cell}>{s.notPlaced}</td>
                    <td className={cell}>{money(s.fees)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      ) : null}
      {pickedRow ? <ExecutionSession row={pickedRow} /> : null}
      {rows.some((r) => ((r.orders ?? []) as OrderRecord[]).some((o) => orderSlippageWords(o))) ? (
        <p className="text-[11px] text-ink-muted">{SLIPPAGE_EXPLANATION}</p>
      ) : statedSlippage ? (
        <NotRecorded>{SLIPPAGE_NOT_RECORDED}</NotRecorded>
      ) : null}
    </RunSlotShell>
  );
}
