import { useMemo, useState } from "react";

import { NotRecorded } from "./RunFactsProgress";
import { cell, RunSlotShell, SessionCell, SessionDetail, Tickers } from "./RunSlotShell";
import { universeExcludedBy, universeSummaries, type SlotRow, type UniverseSessionSummary, type UniverseTrace } from "./runSlotModel";
import { useRunFactsPages } from "./useRunFactsPages";

const pct = (v: number | null) => (v == null ? "—" : `${(v * 100).toFixed(1)}%`);

function UniverseSession({ row, summary }: { row: SlotRow; summary: UniverseSessionSummary }) {
  const traces = (row.traces ?? []) as UniverseTrace[];
  const out = traces.filter((t) => !t.included);
  const byRule = new Map<string, string[]>();
  const noInclude: string[] = [];
  for (const t of out) {
    const rule = universeExcludedBy(t);
    if (rule) byRule.set(rule, [...(byRule.get(rule) ?? []), t.symbol]);
    else noInclude.push(t.symbol);
  }
  return (
    <SessionDetail testId="universe-session" slot="Universe" row={row}>
      {!traces.length ? <p className="text-ink-muted">No rows reached the Universe rules this session.</p> : null}
      {traces.length ? (
        <dl className="space-y-1">
          <div>
            <dt className="inline font-medium">Members ({summary.members.length}): </dt>
            <dd className="inline">
              <Tickers symbols={summary.members} />
            </dd>
          </div>
          {summary.entered ? (
            <div data-universe="entered">
              <dt className="inline font-medium">Entered: </dt>
              <dd className="inline">
                <Tickers symbols={summary.entered} />
              </dd>
            </div>
          ) : null}
          {summary.left ? (
            <div data-universe="left">
              <dt className="inline font-medium">Left: </dt>
              <dd className="inline">
                <Tickers symbols={summary.left} />
              </dd>
            </div>
          ) : null}
          {[...byRule].map(([rule, symbols]) => (
            <div key={rule} data-universe-excluded={rule}>
              <dt className="inline font-medium">
                Left out by rule <span className="font-mono">{rule}</span>:{" "}
              </dt>
              <dd className="inline">
                <Tickers symbols={symbols} />
              </dd>
            </div>
          ))}
          {noInclude.length ? (
            <div data-universe-excluded="no-include">
              <dt className="inline font-medium">No include rule matched: </dt>
              <dd className="inline">
                <Tickers symbols={noInclude} />
              </dd>
            </div>
          ) : null}
        </dl>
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
                  <td className={cell}>{s.skipped ? "—" : s.members.length}</td>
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
