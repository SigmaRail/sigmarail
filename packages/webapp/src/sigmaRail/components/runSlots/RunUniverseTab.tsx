import { useMemo, useState } from "react";

import { NotRecorded } from "./RunFactsProgress";
import { cell, RunSlotShell, SessionCell, SessionDetail } from "./RunSlotShell";
import { universeExcludedBy, universeSummaries, type SlotRow, type UniverseSessionSummary, type UniverseTrace } from "./runSlotModel";
import { useRuleName, type RuleName } from "./ruleNames";
import { useRunFactsPages } from "./useRunFactsPages";
import { formatPercent } from "../../lib/format";

const pct = (v: number | null) => formatPercent(v);

function includedBy(trace: UniverseTrace): string | null {
  const rule = trace.rules?.find((r) => r.status === "matched" && (r.effects ?? []).some((e) => e.kind === "include"));
  return rule?.id ?? null;
}

type MemberRow = { symbol: string; member: boolean; change: "entered" | "left" | null; why: string };

/** One row per ticker the session decided, members first, then those left out (#536). */
function memberRows(traces: UniverseTrace[], summary: UniverseSessionSummary, ruleName: RuleName): MemberRow[] {
  const entered = new Set(summary.entered ?? []);
  const left = new Set(summary.left ?? []);
  const rows: MemberRow[] = traces.map((t) => {
    if (t.included) {
      const rule = includedBy(t);
      return { symbol: t.symbol, member: true, change: entered.has(t.symbol) ? "entered" : null, why: rule ? `included by ${ruleName(rule)}` : "included" };
    }
    const rule = universeExcludedBy(t);
    return {
      symbol: t.symbol,
      member: false,
      change: left.has(t.symbol) ? "left" : null,
      why: rule ? `left out by ${ruleName(rule)}` : "no include rule matched",
    };
  });
  const traced = new Set(traces.map((t) => t.symbol));
  for (const symbol of left) {
    if (!traced.has(symbol)) rows.push({ symbol, member: false, change: "left", why: "no longer returned by the Universe query" });
  }
  return rows.sort((a, b) => Number(b.member) - Number(a.member) || a.symbol.localeCompare(b.symbol));
}

function UniverseSession({ row, summary }: { row: SlotRow; summary: UniverseSessionSummary }) {
  const traces = (row.traces ?? []) as UniverseTrace[];
  const ruleName = useRuleName("universe");
  const rows = memberRows(traces, summary, ruleName);
  return (
    <SessionDetail testId="universe-session" slot="Universe" row={row}>
      {!traces.length ? <p className="text-ink-muted">No rows reached the Universe rules this session.</p> : null}
      {rows.length ? (
        <div className="max-h-[420px] overflow-auto">
          <table data-testid="universe-members" className="w-full text-[11px]">
            <caption className="pb-1 text-left text-ink-muted">
              {summary.members.length} {summary.members.length === 1 ? "member" : "members"}
              {summary.entered ? `, ${summary.entered.length} entered` : ""}
              {summary.left ? `, ${summary.left.length} left` : ""}.
            </caption>
            <thead className="sticky top-0 bg-surface text-[10px] uppercase text-ink-muted">
              <tr>
                <th className="px-2 py-1 text-left font-medium">Ticker</th>
                <th className="px-2 py-1 text-left font-medium">In the Universe</th>
                <th className="px-2 py-1 text-left font-medium">Change</th>
                <th className="px-2 py-1 text-left font-medium">Why</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.symbol} data-universe-ticker={r.symbol} className="border-t border-line/60">
                  <td className="px-2 py-1 font-mono font-semibold">{r.symbol}</td>
                  <td className="px-2 py-1">{r.member ? "Member" : <span className="text-ink-muted">Left out</span>}</td>
                  <td className="px-2 py-1">{r.change === "entered" ? "Entered" : r.change === "left" ? "Left" : "—"}</td>
                  <td className="px-2 py-1 text-ink-muted">{r.why}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </SessionDetail>
  );
}

/**
 * The run's Universe tab (#330): members per session from the recorded `included` flags, with
 * entries, exits and turnover worked out here from consecutive loaded sessions.
 */
export function RunUniverseTab({ runId }: { runId: string }) {
  const facts = useRunFactsPages(runId, "universe");
  const { rows } = facts;
  const [picked, setPicked] = useState<string | null>(null);
  const summaries = useMemo(() => universeSummaries(rows), [rows]);
  const pickedIndex = summaries.findIndex((s) => s.session === picked);
  const anyRows = summaries.some((s) => s.rows > 0);

  return (
    <RunSlotShell facts={facts} slot="Universe" testId="run-universe">
      {rows.length && !anyRows ? <p className="text-ink-muted">No Universe rows are recorded for these sessions.</p> : null}
      {anyRows ? (
        <div className="overflow-x-auto">
          <table data-testid="run-universe-sessions" className="w-full min-w-[480px] text-[11px]">
            <caption className="pb-1 text-left text-ink-muted">
              Members per session. Entered, left and turnover compare each session with the one before it; turnover is
              entries plus exits over both sessions&apos; members. Pick a session for its tickers.
            </caption>
            <thead className="text-[10px] uppercase text-ink-muted">
              <tr>
                <th className="px-2 py-1 text-left font-medium">Session</th>
                <th className={`${cell} font-medium`}>Rows</th>
                <th className={`${cell} font-medium`}>Members</th>
                <th className={`${cell} font-medium`}>Entered</th>
                <th className={`${cell} font-medium`}>Left</th>
                <th className={`${cell} font-medium`}>Turnover</th>
              </tr>
            </thead>
            <tbody>
              {summaries.map((s) => (
                <tr key={s.session} className={`border-t border-line/60 ${s.session === picked ? "bg-accent-soft" : ""}`}>
                  <SessionCell session={s.session} skipped={s.skipped} onPick={setPicked} />
                  <td className={cell}>{s.rows}</td>
                  <td className={cell}>{s.skipped != null ? "—" : s.members.length}</td>
                  <td className={cell}>{s.entered ? s.entered.length : "—"}</td>
                  <td className={cell}>{s.left ? s.left.length : "—"}</td>
                  <td className={cell}>{pct(s.turnover)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
      {pickedIndex >= 0 ? <UniverseSession row={rows[pickedIndex]!} summary={summaries[pickedIndex]!} /> : null}
      <NotRecorded>
        The stored stock values each Universe rule compared, and how many rows each query condition removed, are not
        recorded for this run.
      </NotRecorded>
    </RunSlotShell>
  );
}
