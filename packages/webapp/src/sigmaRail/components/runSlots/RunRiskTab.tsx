import { useMemo, useState } from "react";

import { NotRecorded } from "./RunFactsProgress";
import { cell, RunSlotShell, SessionCell, SessionDetail } from "./RunSlotShell";
import {
  noRiskRules,
  riskActions,
  riskRuleTotals,
  riskSessionSummary,
  type RiskAction,
  type RuleTrace,
  type SlotRow,
  type StopInForce,
} from "./runSlotModel";
import { useRuleName, useRuleNameFrom, type RuleName, type RuleSlot } from "./ruleNames";
import { useRunFactsPages } from "./useRunFactsPages";
import { formatMoney, formatPercent, plural } from "../../lib/format";
import { useQuery } from "@tanstack/react-query";
import { fetchV3Authoring } from "../../api/strategyV3";
import type { V3Authoring } from "../strategyV3/v3Document";
import { actionName } from "../../lib/servedTitle";

/** A stop is set by a Risk rule or attached by an Execution rule's order. */
const STOP_RULE_SLOTS: readonly RuleSlot[] = ["risk", "execution"];

const price = (v: number | null | undefined) => formatMoney(v, { digits: 2 });

/**
 * One Risk effect in words. With the served authoring document each reads by its action's served
 * title, as the rule editor heads it ("Set the stop ($38.50), by Initial stop"); only the sentence
 * around it is Studio's (#1004). Until the document loads, Studio's own phrasing stands in.
 */
function describeAction(a: RiskAction, ruleName: RuleName, authoring?: Pick<V3Authoring, "actions"> | null): string {
  const by = `by ${ruleName(a.rule)}`;
  if (authoring) {
    const title = (type: string) => actionName(authoring, type).text;
    if (a.kind === "exit") {
      return a.fraction == null || a.fraction === 1
        ? `${title("exit")}, ${by}`
        : `${title("exit_fraction")} (${formatPercent(a.fraction, { digits: 0 })}), ${by}`;
    }
    if (a.kind === "set_stop") return `${title("set_stop")} (${price(a.price)}), ${by}`;
    if (a.kind === "cooldown") return `${title("cooldown")} (${a.sessions != null ? plural(a.sessions, "session") : "sessions not recorded"}), ${by}`;
    return `${title("pause_entries")} (${a.days != null ? plural(a.days, "day") : "days not recorded"}), ${by}`;
  }
  if (a.kind === "exit") return a.fraction == null || a.fraction === 1 ? `exit ${by}` : `sell ${formatPercent(a.fraction, { digits: 0 })} ${by}`;
  if (a.kind === "set_stop") return `stop set to ${price(a.price)} ${by}`;
  if (a.kind === "cooldown") return `cooldown of ${a.sessions ?? "?"} sessions ${by}`;
  return a.days != null ? `entries paused for ${plural(a.days, "day")} ${by}` : `entries paused (days not recorded) ${by}`;
}

type Position = { quantity?: number; close?: number | null; close_session?: string | null };

function RiskSession({ row }: { row: SlotRow }) {
  const stops = new Map(((row.stops ?? []) as StopInForce[]).map((s) => [s.symbol, s]));
  const traces = new Map(((row.traces ?? []) as RuleTrace[]).map((t) => [t.symbol, t]));
  const positions = (row.positions ?? {}) as Record<string, Position>;
  const symbols = [...new Set([...Object.keys(positions), ...stops.keys(), ...traces.keys()])].sort();
  const ruleName = useRuleName("risk");
  // The served authoring document, loaded once with the app (#1004): action titles.
  const authoring = useQuery({ queryKey: ["strategy-v3-authoring"], queryFn: fetchV3Authoring, staleTime: Infinity }).data;
  const stopRuleName = useRuleNameFrom(STOP_RULE_SLOTS);
  return (
    <SessionDetail testId="risk-session" slot="Risk" row={row}>
      {!symbols.length ? <p className="text-ink-muted">No positions were held this session.</p> : null}
      {symbols.length ? (
        <table className="w-full text-[11px]">
          <thead className="text-[10px] uppercase text-ink-muted">
            <tr>
              <th className="px-2 py-1 text-left font-medium">Ticker</th>
              <th className={`${cell} font-medium`}>Shares</th>
              <th className={`${cell} font-medium`}>Close</th>
              <th className={`${cell} font-medium`}>Stop in force</th>
              <th className="px-2 py-1 text-left font-medium">What Risk did</th>
            </tr>
          </thead>
          <tbody>
            {symbols.map((symbol) => {
              const stop = stops.get(symbol);
              const trace = traces.get(symbol);
              const actions = trace ? riskActions(trace) : [];
              const position = positions[symbol];
              return (
                <tr key={symbol} data-risk-ticker={symbol} className="border-t border-line/60 align-top">
                  <td className="px-2 py-1 font-mono">{symbol}</td>
                  <td className={cell}>{position?.quantity ?? "—"}</td>
                  <td className={cell}>{price(position?.close)}</td>
                  <td className={cell}>
                    {stop?.stop != null ? (
                      <>
                        {price(stop.stop)}
                        {stop.rule ? <span className="text-ink-muted"> ({stopRuleName(stop.rule)})</span> : null}
                      </>
                    ) : (
                      "none"
                    )}
                  </td>
                  <td className="px-2 py-1">
                    {actions.length ? actions.map((a) => describeAction(a, ruleName, authoring)).join("; ") : trace ? <span className="text-ink-muted">no rule matched</span> : "—"}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      ) : null}
    </SessionDetail>
  );
}

/**
 * The run's Risk tab (#330): the stop in force for each position and the rule that set it, and
 * exits and stop changes grouped by Risk rule.
 */
export function RunRiskTab({ runId }: { runId: string }) {
  const facts = useRunFactsPages(runId, "risk");
  const { rows } = facts;
  const [picked, setPicked] = useState<string | null>(null);
  const summaries = useMemo(() => rows.map(riskSessionSummary), [rows]);
  const totals = useMemo(() => riskRuleTotals(rows), [rows]);
  const ruleName = useRuleName("risk");
  const withoutRules = useMemo(() => noRiskRules(rows), [rows]);
  const pickedRow = rows.find((r) => r.session === picked) ?? null;
  const anyHeld = summaries.some((s) => s.held > 0 || s.traced > 0);

  return (
    <RunSlotShell facts={facts} slot="Risk" testId="run-risk">
      {withoutRules ? <p data-testid="no-risk-rules">There are no Risk rules in this strategy: positions are held with no Risk trace.</p> : null}
      {rows.length && !anyHeld ? <p className="text-ink-muted">No positions were held in these sessions, so Risk had nothing to decide.</p> : null}
      {totals.length ? (
        <table data-testid="run-risk-rules" className="w-full max-w-md text-[11px]">
          <caption className="pb-1 text-left text-ink-muted">
            What each Risk rule did across the loaded sessions. Exit signals include partial sells; a stop is counted each
            time a rule sets it, moved or not. A protective stop that filled is an order: see Execution.
          </caption>
          <thead className="text-[10px] uppercase text-ink-muted">
            <tr>
              <th className="px-2 py-1 text-left font-medium">Rule</th>
              <th className={`${cell} font-medium`}>Exit signals</th>
              <th className={`${cell} font-medium`}>Stops set</th>
              <th className={`${cell} font-medium`}>Other</th>
            </tr>
          </thead>
          <tbody>
            {totals.map((t) => (
              <tr key={t.rule} data-risk-rule={t.rule} className="border-t border-line/60">
                <td className="px-2 py-1" title={`rule ${t.rule}`}>{ruleName(t.rule)}</td>
                <td className={cell}>{t.exits}</td>
                <td className={cell}>{t.stopChanges}</td>
                <td className={cell}>{t.other}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}
      {anyHeld ? (
        <div className="overflow-x-auto">
          <table data-testid="run-risk-sessions" className="w-full min-w-[480px] text-[11px]">
            <caption className="pb-1 text-left text-ink-muted">Positions, stops and Risk actions per session. Pick a session for each position.</caption>
            <thead className="text-[10px] uppercase text-ink-muted">
              <tr>
                <th className="px-2 py-1 text-left font-medium">Session</th>
                <th className={`${cell} font-medium`}>Held</th>
                <th className={`${cell} font-medium`}>Stops in force</th>
                <th className={`${cell} font-medium`}>Exit signals</th>
                <th className={`${cell} font-medium`}>Stops set</th>
              </tr>
            </thead>
            <tbody>
              {summaries.map((s) => (
                <tr key={s.session} className={`border-t border-line/60 ${s.session === picked ? "bg-accent-soft" : ""}`}>
                  <SessionCell session={s.session} skipped={s.skipped} onPick={setPicked} />
                  <td className={cell}>{s.held}</td>
                  <td className={cell}>{s.stops}</td>
                  <td className={cell}>{s.exits}</td>
                  <td className={cell}>{s.stopChanges}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
      {pickedRow ? <RiskSession row={pickedRow} /> : null}
      <NotRecorded>The market and parameter values each Risk rule compared are not recorded for this run.</NotRecorded>
    </RunSlotShell>
  );
}
