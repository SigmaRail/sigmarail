import { plainCode } from "../../lib/servedTitle";
import { useMemo, useState } from "react";

import { PanelState } from "../PanelState";
import { RunFactsProgress } from "./RunFactsProgress";
import {
  accountRow,
  decisionOutcome,
  portfolioSessionSummary,
  type AllocationDecision,
  type SlotRow,
} from "./runSlotModel";
import { limitWords, reasonWords, statusWords } from "./portfolioWords";
import { useRunFactsPages } from "./useRunFactsPages";
import { formatDate, formatMoney, formatPercent } from "../../lib/format";
import { skipReasonWords } from "../../lib/skipReasonWords";

const cell = "px-2 py-1 text-right tabular-nums";
const pct = (v: number | null | undefined) => formatPercent(v);
const money = (v: number | null | undefined) =>
  formatMoney(v);

const OUTCOME_WORDS = { taken: "Taken", held: "Held", scaled: "Scaled", skipped: "Skipped", exited: "Exited" } as const;

function PortfolioSession({ row }: { row: SlotRow }) {
  const allocation = (row.allocation ?? null) as {
    limits?: Record<string, unknown> | null;
    decisions?: AllocationDecision[];
    targets?: Record<string, number>;
  } | null;
  const limits = limitWords(allocation?.limits);
  const targets = Object.entries(allocation?.targets ?? {}).sort((a, b) => b[1] - a[1]);
  return (
    <section data-testid="portfolio-session" aria-label={`Portfolio on ${row.session}`} className="space-y-2 rounded border border-line bg-surface px-3 py-2">
      <h4 className="text-[12px] font-semibold text-ink">Portfolio on {formatDate(row.session)}</h4>
      {row.skipped != null ? <p className="text-ink-muted">The session decided nothing: {skipReasonWords(row.skipped, "backtest")}.</p> : null}
      {row.skipped == null && !allocation ? <p className="text-ink-muted">No allocation was recorded this session.</p> : null}
      {limits.length ? (
        <p data-testid="portfolio-limits" className="text-[11px] text-ink-muted">
          Limits: {limits.join("; ")}.
        </p>
      ) : null}
      {allocation?.decisions?.length ? (
        <table className="w-full text-[11px]">
          <thead className="text-[10px] uppercase text-ink-muted">
            <tr>
              <th className="px-2 py-1 text-left font-medium">Ticker</th>
              <th className="px-2 py-1 text-left font-medium">Outcome</th>
              <th className={`${cell} font-medium`}>Weight</th>
              <th className="px-2 py-1 text-left font-medium">Reason</th>
            </tr>
          </thead>
          <tbody>
            {allocation.decisions.map((d, i) => {
              const outcome = decisionOutcome(d.status, d.weight);
              return (
                <tr key={`${d.symbol}-${i}`} data-decision={d.symbol} className="border-t border-line/60 align-top">
                  <td className="px-2 py-1 font-mono font-semibold">{d.symbol}</td>
                  <td className="px-2 py-1">
                    {outcome ? OUTCOME_WORDS[outcome] : d.status}
                    {outcome && d.status !== "added" && d.status !== "skipped" && d.status !== "exited" ? (
                      <span className="text-ink-muted"> ({statusWords(d.status)})</span>
                    ) : null}
                  </td>
                  <td className={cell}>{pct(d.weight)}</td>
                  <td className="px-2 py-1 text-ink-muted">
                    {reasonWords(d.reason)}
                    {d.limit === "group_limit" ? " (a group limit)" : d.limit ? ` (${plainCode(d.limit)})` : ""}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      ) : allocation ? (
        <p className="text-ink-muted">No candidates or holdings this session.</p>
      ) : null}
      {targets.length ? (
        <p className="text-[11px] text-ink-muted">
          Targets:{" "}
          {targets.map(([s, w], i) => (
            <span key={s}>
              {i ? ", " : ""}
              <span className="font-mono text-ink">{s}</span> {pct(w)}
            </span>
          ))}
        </p>
      ) : null}
    </section>
  );
}

/**
 * The run's Portfolio tab (#330): per session, how many candidates were taken, scaled,
 * skipped or exited, the largest target and the account after the session; per candidate,
 * the recorded decision, its reason and the limit that applied.
 */
export function RunPortfolioTab({ runId }: { runId: string }) {
  const facts = useRunFactsPages(runId, "portfolio", true);
  const { query, rows } = facts;
  const [picked, setPicked] = useState<string | null>(null);
  const summaries = useMemo(() => rows.map(portfolioSessionSummary), [rows]);
  const accounts = useMemo(() => new Map(facts.overviewRows.map((r) => [String(r.session), accountRow(r)])), [facts.overviewRows]);
  const pickedRow = rows.find((r) => r.session === picked) ?? null;
  const anyDecisions = summaries.some((s) => s.decisions > 0);

  if (query.isPending) {
    return <PanelState size="inline" testId="run-portfolio-pending" status={{ kind: "loading", what: "the run's Portfolio record", onRetry: () => void query.refetch() }} />;
  }
  if (query.isError && !query.data) {
    return (
      <PanelState
        size="inline"
        testId="run-portfolio-error"
        status={{ kind: "failed", what: "the run's Portfolio record", error: query.error, retrying: query.isFetching, onRetry: () => void query.refetch() }}
      />
    );
  }

  return (
    <section data-testid="run-portfolio" aria-label="Portfolio" className="space-y-3 text-[12px]">
      <RunFactsProgress
        loaded={rows.length}
        total={facts.sessionsTotal}
        from={facts.loadedFrom}
        to={facts.loadedTo}
        hasNext={Boolean(query.hasNextPage)}
        loadingNext={query.isFetchingNextPage}
        onNext={() => void query.fetchNextPage()}
      />
      {facts.query.isFetchNextPageError ? (
        <PanelState
          size="inline"
          status={{ kind: "failed", what: "the next sessions", error: facts.query.error, onRetry: () => void facts.query.fetchNextPage() }}
        />
      ) : null}
      {facts.failure ? <p role="alert" className="text-danger">The run failed: {String(facts.failure.message ?? facts.failure.error ?? "see the run log")}.</p> : null}
      {facts.overviewFailed ? <p className="text-ink-muted">Cash, exposure and drawdown could not be loaded for some of these sessions.</p> : null}
      {rows.length && !anyDecisions ? <p className="text-ink-muted">No allocation decisions are recorded for these sessions.</p> : null}
      {rows.length ? (
        <div className="overflow-x-auto">
          <table data-testid="run-portfolio-sessions" className="w-full min-w-[640px] text-[11px]">
            <caption className="pb-1 text-left text-ink-muted">
              Candidates per session and the account after it closed. Pick a session for its decisions. Taken is a
              new entry. Held is a holding kept or given a new target. Scaled is a new entry or an increase to a
              holding that a limit cut back. Exited is a holding sold, including one retargeted to 0. Candidates
              are the symbols with a live Alpha insight that a Portfolio rule gave a target; an insight lasts its
              period in sessions, so Skipped can include names that have since left the Universe.
            </caption>
            <thead className="text-[10px] uppercase text-ink-muted">
              <tr>
                <th className="px-2 py-1 text-left font-medium">Session</th>
                <th className={`${cell} font-medium`}>Taken</th>
                <th className={`${cell} font-medium`}>Held</th>
                <th className={`${cell} font-medium`}>Scaled</th>
                <th className={`${cell} font-medium`}>Skipped</th>
                <th className={`${cell} font-medium`}>Exited</th>
                <th className={`${cell} font-medium`}>Largest target</th>
                <th className={`${cell} font-medium`}>Cash</th>
                <th className={`${cell} font-medium`}>Exposure</th>
                <th className={`${cell} font-medium`}>Drawdown</th>
              </tr>
            </thead>
            <tbody>
              {summaries.map((s) => {
                const account = accounts.get(s.session);
                return (
                  <tr key={s.session} className={`border-t border-line/60 ${s.session === picked ? "bg-accent-soft" : ""}`}>
                    <th scope="row" className="px-2 py-1 text-left font-normal">
                      <button type="button" className="font-mono text-accent hover:underline" onClick={() => setPicked(s.session)}>
                        {formatDate(s.session)}
                      </button>
                      {s.skipped != null ? <> <span className="text-ink-muted">skipped: {skipReasonWords(s.skipped, "backtest")}</span></> : null}
                    </th>
                    <td className={cell}>{s.outcomes.taken}</td>
                    <td className={cell}>{s.outcomes.held}</td>
                    <td className={cell}>{s.outcomes.scaled}</td>
                    <td className={cell}>{s.outcomes.skipped}</td>
                    <td className={cell}>{s.outcomes.exited}</td>
                    <td className={cell}>
                      {s.largestTarget ? (
                        <>
                          <span className="font-mono">{s.largestTarget.symbol}</span> {pct(s.largestTarget.weight)}
                        </>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td className={cell}>{money(account?.cash)}</td>
                    <td className={cell}>{pct(account?.exposure)}</td>
                    <td className={cell}>{pct(account?.drawdown)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : null}
      {pickedRow ? <PortfolioSession row={pickedRow} /> : null}
    </section>
  );
}
