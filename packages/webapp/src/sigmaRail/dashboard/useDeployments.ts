/**
 * The paper deployments the Dashboard lists (issue 1654), and the market measures one deployment's
 * rules read. Kept apart from the layout so another panel can read the same data.
 */

import { useCallback, useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { fetchBacktestRuns, fetchBacktestSpecDetail } from "../api/backtests";
import { fetchPaperDeployments, type PaperDeployment } from "../api/paperDeployments";
import { measuresRead } from "../market/measures";

export function useDeployments() {
  // The same list, read the same way, as Deploy's monitor: one status for both.
  const query = useQuery({
    queryKey: ["paper-deployments"],
    queryFn: () => fetchPaperDeployments(50),
    refetchInterval: (q) => ((q.state.data ?? []).some((d) => d.holds_slot) ? 10_000 : false),
  });
  const runsQuery = useQuery({
    queryKey: ["backtest-runs", "deploy"],
    queryFn: () => fetchBacktestRuns({ limit: 30, status: "done" }),
  });
  const names = useMemo(() => {
    const byStrategy: Record<string, string> = {};
    for (const run of runsQuery.data ?? []) if (run.ir_id && run.spec_title) byStrategy[run.ir_id] = run.spec_title;
    return byStrategy;
  }, [runsQuery.data]);
  const deployments = useMemo(() => query.data ?? [], [query.data]);
  // The served title first; a server that serves none is matched through its finished runs.
  const nameOf = useCallback((d: PaperDeployment | null) => d?.strategy_title || (d?.ir_id ? names[d.ir_id] : undefined), [names]);
  return { query, runsQuery, deployments, names, nameOf };
}

export type RulesRead =
  | { kind: "none" }
  | { kind: "loading" }
  | { kind: "unknown"; reason: string }
  | { kind: "known"; measures: Set<string>; others: number };

export const RULES_CHANGED = "The strategy has been saved again since this deployment started, so Studio can't tell which measures its rules read.";
export const RULES_UNREADABLE = "Studio couldn't read this deployment's strategy, so it can't tell which measures its rules read.";

/**
 * The Market measures the selected deployment's rules read, from the strategy document of the
 * version it runs. Unknown when the saved strategy is no longer that version.
 */
export function useRulesRead(deployment: PaperDeployment | null): RulesRead {
  const irId = deployment?.ir_id ?? null;
  const query = useQuery({
    queryKey: ["deployment-strategy-document", irId],
    queryFn: () => fetchBacktestSpecDetail(irId!),
    enabled: Boolean(irId),
    staleTime: 60_000,
  });
  return useMemo<RulesRead>(() => {
    if (!deployment) return { kind: "none" };
    if (!irId || query.error) return { kind: "unknown", reason: RULES_UNREADABLE };
    if (!query.data) return { kind: "loading" };
    const running = deployment.strategy_content_hash;
    if (!running || !query.data.ir_content_hash || running !== query.data.ir_content_hash) return { kind: "unknown", reason: RULES_CHANGED };
    return { kind: "known", ...measuresRead(query.data.spec) };
  }, [deployment, irId, query.data, query.error]);
}
