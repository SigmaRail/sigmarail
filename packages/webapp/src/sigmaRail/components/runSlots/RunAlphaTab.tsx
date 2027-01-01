import { useMemo, useState } from "react";

import { PanelState } from "../PanelState";
import { NotRecorded, RunFactsProgress } from "./RunFactsProgress";
import { alphaSessionSummary, alphaTickerOutcome, insightSessions, ruleIds, type RuleTrace, type SlotRow } from "./runSlotModel";
import { useRuleName } from "./ruleNames";
import { useRunFactsPages } from "./useRunFactsPages";
import { formatDate, plural } from "../../lib/format";
import { skipReasonWords } from "../../lib/skipReasonWords";

const cell = "px-2 py-1 text-right tabular-nums";
const sentenceStart = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

function AlphaTicker({ trace }: { trace: RuleTrace }) {
  const outcome = alphaTickerOutcome(trace);
  const ruleName = useRuleName("alpha");
  const details: string[] = [];
  if (outcome.insight?.direction) details.push(outcome.insight.direction);
  if (outcome.insight?.period_days != null) details.push(plural(insightSessions(outcome.insight.period_days), "session"));
  if (outcome.insight?.setup) details.push(`setup ${outcome.insight.setup}`);
  return (
    <li data-alpha-ticker={trace.symbol} className="space-y-0.5 py-1.5">
      <div className="flex flex-wrap items-baseline gap-x-2">
        <span className="font-mono font-semibold text-ink">{trace.symbol}</span>
        {outcome.signalRule ? (
          <span>
            signal from <span title={`rule ${outcome.signalRule}`}>{ruleName(outcome.signalRule)}</span>
            {details.length ? ` · ${details.join(" · ")}` : ""}
          </span>
        ) : (
          <span className="text-ink-muted">No rule matched: no new insight.</span>
        )}
      </div>
      {outcome.alsoTrue.length ? (
        <p className="text-[11px] text-warn">
          Also true, shadowed by {outcome.signalRule ? ruleName(outcome.signalRule) : "the signal"}:{" "}
          {outcome.alsoTrue.map(ruleName).join(", ")}
        </p>
      ) : null}
      {outcome.unknown.map((u) => (
        <p key={u.id} className="text-[11px] text-ink-muted">
          <span title={`rule ${u.id}`}>{sentenceStart(ruleName(u.id))}</span> could not be decided
          {u.paths.length ? `: no value for ${u.paths.join(", ")}` : ""}.
        </p>
      ))}
    </li>
  );
}

function AlphaSession({ row }: { row: SlotRow }) {
  const traces = row.traces ?? [];
  return (
    <section data-testid="alpha-session" aria-label={`Alpha on ${row.session}`} className="space-y-1 rounded border border-line bg-surface px-3 py-2 text-[12px]">
      <h4 className="text-[12px] font-semibold text-heading">
        Alpha on {formatDate(row.session)}
        {row.data_through ? <span className="font-normal text-ink-muted"> · data through {formatDate(row.data_through)}</span> : null}
      </h4>
      {row.skipped != null ? <p className="text-ink-muted">The session decided nothing: {skipReasonWords(row.skipped, "backtest")}.</p> : null}
      {row.skipped == null && !traces.length ? <p className="text-ink-muted">No tickers reached Alpha this session.</p> : null}
      {traces.length ? (
        <ul className="divide-y divide-line/60">
          {traces.map((trace) => (
            <AlphaTicker key={trace.symbol} trace={trace} />
          ))}
        </ul>
      ) : null}
    </section>
  );
}

/**
 * The run's Alpha tab (#330): per session, how many tickers each rule fired for, how many no
 * rule matched (no new insight, ADR 0006) and where a rule shadowed another true one; per
 * ticker, the rule that gave the signal and the insight it recorded.
 */
export function RunAlphaTab({ runId }: { runId: string }) {
  const facts = useRunFactsPages(runId, "alpha");
  const { query, rows } = facts;
  const [picked, setPicked] = useState<string | null>(null);
  const rules = useMemo(() => ruleIds(rows), [rows]);
  const ruleName = useRuleName("alpha");
  const summaries = useMemo(() => rows.map(alphaSessionSummary), [rows]);
  const pickedRow = rows.find((r) => r.session === picked) ?? null;
  const anyTraces = summaries.some((s) => s.traced > 0);

  if (query.isPending) {
    return <PanelState size="inline" testId="run-alpha-pending" status={{ kind: "loading", what: "the run's Alpha record", onRetry: () => void query.refetch() }} />;
  }
  if (query.isError && !query.data) {
    return (
      <PanelState
        size="inline"
        testId="run-alpha-error"
        status={{ kind: "failed", what: "the run's Alpha record", error: query.error, retrying: query.isFetching, onRetry: () => void query.refetch() }}
      />
    );
  }

  return (
    <section data-testid="run-alpha" aria-label="Alpha" className="space-y-3 text-[12px]">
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
      {rows.length && !anyTraces ? <p className="text-ink-muted">No Alpha rule traces are recorded for these sessions.</p> : null}
      {anyTraces ? (
        <div className="overflow-x-auto">
          <table data-testid="run-alpha-sessions" className="w-full min-w-[480px] text-[11px]">
            <caption className="pb-1 text-left text-ink-muted">Tickers each rule fired for, per session. Pick a session for its tickers.</caption>
            <thead className="text-[10px] uppercase text-ink-muted">
              <tr>
                <th className="px-2 py-1 text-left font-medium">Session</th>
                <th className={`${cell} font-medium`} title="Tickers the Alpha rules were checked against that session">
                  Tickers checked
                </th>
                {rules.map((id) => (
                  <th key={id} title={`rule ${id}`} className={`${cell} max-w-[12rem] font-medium normal-case`}>
                    {ruleName(id)}
                  </th>
                ))}
                <th className={`${cell} font-medium`}>No rule matched</th>
                <th
                  className={`${cell} font-medium`}
                  title="Tickers where another rule was also true, but the first matching rule set the signal"
                >
                  Another rule also true
                </th>
              </tr>
            </thead>
            <tbody>
              {summaries.map((s) => (
                <tr key={s.session} className={`border-t border-line/60 ${s.session === picked ? "bg-accent-soft" : ""}`}>
                  <th scope="row" className="px-2 py-1 text-left font-normal">
                    <button type="button" className="font-mono text-accent hover:underline" onClick={() => setPicked(s.session)}>
                      {formatDate(s.session)}
                    </button>
                    {s.skipped != null ? <> <span className="text-ink-muted">skipped: {skipReasonWords(s.skipped, "backtest")}</span></> : null}
                  </th>
                  <td className={cell}>{s.traced}</td>
                  {rules.map((id) => (
                    <td key={id} className={cell}>
                      {s.fired[id] ?? 0}
                    </td>
                  ))}
                  <td className={cell}>{s.noMatch}</td>
                  <td className={cell}>{s.shadowed}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
      {pickedRow ? <AlphaSession row={pickedRow} /> : null}
      <NotRecorded>
        The row, market and parameter values each rule compared are not recorded for this run, so they are not shown
        here.
      </NotRecorded>
    </section>
  );
}
