/**
 * The paper deployments and the one selected, shared by the Dashboard and Market pages
 * (issue 1654). The selection is kept for the browser session so it carries between the pages.
 */

import { useCallback, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { fetchBacktestRuns, fetchBacktestSpecDetail } from "../api/backtests";
import { fetchPaperDeployments, type PaperDeployment } from "../api/paperDeployments";
import { measuresRead } from "../market/measures";

const SELECTED_KEY = "sigmarail.dashboard.deployment";

function storedSelection(): string | null {
  try {
    return window.sessionStorage.getItem(SELECTED_KEY);
  } catch {
    return null;
  }
}

/**
 * The deployment to show: the one the person chose while it is still listed; else the only one;
 * else the first the runner holds a slot for; else none, and the person chooses.
 */
export function chooseDeployment(deployments: Array<Pick<PaperDeployment, "deployment_id" | "holds_slot">>, chosen: string | null): string | null {
  if (chosen && deployments.some((d) => d.deployment_id === chosen)) return chosen;
  if (deployments.length === 1) return deployments[0].deployment_id;
  return deployments.find((d) => d.holds_slot)?.deployment_id ?? null;
}

/** The session a deployment was started on, as a date; null when its start is not on record. */
export function startDate(deployment: Pick<PaperDeployment, "created_at"> | null | undefined): string | null {
  const at = deployment?.created_at;
  return at && /^\d{4}-\d{2}-\d{2}/.test(at) ? at.slice(0, 10) : null;
}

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
  const [chosen, setChosen] = useState<string | null>(storedSelection);
  const deployments = useMemo(() => query.data ?? [], [query.data]);
  const selectedId = chooseDeployment(deployments, chosen);
  const selected = deployments.find((d) => d.deployment_id === selectedId) ?? null;
  const select = useCallback((deploymentId: string) => {
    setChosen(deploymentId);
    try {
      window.sessionStorage.setItem(SELECTED_KEY, deploymentId);
    } catch {
      // The choice still holds for this page.
    }
  }, []);
  const nameOf = useCallback((d: PaperDeployment | null) => (d?.ir_id ? names[d.ir_id] : undefined), [names]);
  return { query, runsQuery, deployments, selected, selectedId, select, nameOf };
}

export type DeploymentSelection = ReturnType<typeof useDeployments>;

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
