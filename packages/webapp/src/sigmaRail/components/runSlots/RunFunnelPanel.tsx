import { useMemo, useState } from "react";

import { Button } from "@sb/webapp-core/components/ui/button";

import { PanelState } from "../PanelState";
import { NotRecorded, RunFactsProgress } from "./RunFactsProgress";
import { FUNNEL_STAGES, funnelSessions, funnelSummary } from "./runFunnel";
import { useRunFactsPages } from "./useRunFactsPages";
import { formatDate, formatNumber, formatPercent } from "../../lib/format";
import { skipReasonWords } from "../../lib/skipReasonWords";

const cell = "px-2 py-1 text-right tabular-nums";
const avg = (v: number | null) => formatNumber(v, { digits: v != null && v >= 100 ? 0 : 1 });
const share = (v: number | null) => (v == null ? "" : `${formatPercent(v)} of the stage before`);

/**
 * Where a version 3 run's result comes from, as a funnel (issue #439): the Universe rows, the
 * members, the Alpha picks, what Portfolio took and the positions held, averaged over the
 * loaded sessions, with each session's counts on request.
 */
export function RunFunnelPanel({ runId }: { runId: string }) {
  // The same pages the Portfolio tab reads, so opening either loads them once.
  const facts = useRunFactsPages(runId, "portfolio", true);
  const { query, rows } = facts;
  const sessions = useMemo(() => funnelSessions(rows, facts.overviewRows), [rows, facts.overviewRows]);
  const summary = useMemo(() => funnelSummary(sessions), [sessions]);
  const [showSessions, setShowSessions] = useState(false);
  const top = summary.stages[0]?.average ?? null;

  let body: React.ReactNode;
  if (query.isPending) {
    body = <PanelState size="inline" testId="run-funnel-pending" status={{ kind: "loading", what: "the run's funnel", onRetry: () => void query.refetch() }} />;
  } else if (query.isError && !query.data) {
    body = (
      <PanelState
        size="inline"
        testId="run-funnel-error"
        status={{ kind: "failed", what: "the run's funnel", error: query.error, retrying: query.isFetching, onRetry: () => void query.refetch() }}
      />
    );
  } else {
    body = (
      <>
        <RunFactsProgress
          loaded={rows.length}
          total={facts.sessionsTotal}
          from={facts.loadedFrom}
          to={facts.loadedTo}
          hasNext={Boolean(query.hasNextPage)}
          loadingNext={query.isFetchingNextPage}
          onNext={() => void query.fetchNextPage()}
        />
        {query.isFetchNextPageError ? (
          <PanelState size="inline" status={{ kind: "failed", what: "the next sessions", error: query.error, onRetry: () => void query.fetchNextPage() }} />
        ) : null}
        {facts.failure ? (
          <p role="alert" className="text-danger">
            The run failed: {String(facts.failure.message ?? facts.failure.error ?? "see the run log")}.
          </p>
        ) : null}
        {facts.overviewFailed ? <p className="text-ink-muted">The Universe, Alpha and position counts could not be loaded for some of these sessions.</p> : null}
        {rows.length && !summary.sessions ? <p className="text-ink-muted">None of the loaded sessions decided anything, so there is no funnel to show.</p> : null}
        {summary.sessions ? (
          <ol data-testid="run-funnel-stages" className="space-y-1.5">
            {summary.stages.map((stage) => (
              <li key={stage.key} data-stage={stage.key} className="grid grid-cols-[8rem_1fr] items-center gap-2">
                <span className="font-medium text-ink" title={stage.note}>
                  {stage.label}
                </span>
                <span className="flex min-w-0 items-center gap-2">
                  <span
                    aria-hidden
                    className="h-3 rounded-sm bg-accent/70"
                    style={{ width: `${top && stage.average != null ? Math.max(1, (stage.average / top) * 100) : 0}%`, maxWidth: "60%" }}
                  />
                  <span className="tabular-nums">{avg(stage.average)}</span>
                  <span className="text-[11px] text-ink-muted">{share(stage.ofPrevious)}</span>
                </span>
              </li>
            ))}
          </ol>
        ) : null}
        {summary.sessions ? (
          <p className="text-[11px] text-ink-muted">
            Averages per session over the {formatNumber(summary.sessions)} loaded sessions that decided. Alpha picks
            count members and holdings an Alpha rule matched, so a holding can be a pick again; Targeted counts the candidates
            Portfolio added, increased, retargeted, scaled or kept; Positions are those held after the close.
          </p>
        ) : null}
        {summary.sessions ? (
          <Button type="button" size="sm" variant="outline" onClick={() => setShowSessions((v) => !v)} aria-expanded={showSessions}>
            {showSessions ? "Hide each session" : "Show each session"}
          </Button>
        ) : null}
        {showSessions ? (
          <div className="overflow-x-auto">
            <table data-testid="run-funnel-sessions" className="w-full min-w-[480px] text-[11px]">
              <thead className="text-[10px] uppercase text-ink-muted">
                <tr>
                  <th className="px-2 py-1 text-left font-medium">Session</th>
                  {FUNNEL_STAGES.map((s) => (
                    <th key={s.key} className={`${cell} font-medium`}>
                      {s.label}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {sessions.map((s) => (
                  <tr key={s.session} className="border-t border-line/60">
                    <th scope="row" className="px-2 py-1 text-left font-mono font-normal">
                      {formatDate(s.session)}
                      {s.skipped != null ? <> <span className="font-sans text-ink-muted">skipped: {skipReasonWords(s.skipped, "backtest")}</span></> : null}
                    </th>
                    {FUNNEL_STAGES.map((stage) => (
                      <td key={stage.key} className={cell}>
                        {s[stage.key] ?? "—"}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
        <NotRecorded>
          The market before the Universe query, and the return of the Alpha picks as a basket, are not recorded for this
          run.
        </NotRecorded>
      </>
    );
  }

  return (
    <section data-testid="run-funnel" aria-label="Run funnel" className="space-y-2 rounded border border-line bg-surface px-3 py-2 text-[12px]">
      <h2 className="text-sm font-semibold text-foreground">Where the result comes from</h2>
      {body}
    </section>
  );
}
