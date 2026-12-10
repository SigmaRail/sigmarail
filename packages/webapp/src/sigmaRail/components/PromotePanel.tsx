import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { fetchLiveAccountProfiles, fetchPromotionGate } from "../api/live";
import {
  MAX_RUNNING,
  canStop,
  fetchPaperDeployment,
  fetchPaperDeployments,
  holdsSlot,
  refusalWords,
  requestDeployment,
  runnerWords,
  type DeploymentAction,
  type DeploymentRequestResult,
  type PaperDeployment,
  type RunnerState,
} from "../api/paperDeployments";
import { fetchBacktestRuns } from "../api/backtests";
import type { BacktestRunSummary, LiveAccountProfile, PromotionGateResult } from "../types";
import { CopyIdBadge } from "./CopyIdBadge";
import { deployVerdict } from "../lib/deployVerdict";
import { runHeadline, runStrategyName, runTiming, runTimeLabel } from "../lib/runListWords";
import { studioAgentBridge } from "../lib/studioAgentBridge";
import { PageHeadline } from "@sb/webapp-core/components/pageHeadline";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Card } from "@sb/webapp-core/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@sb/webapp-core/components/ui/select";

/** While any deployment is starting, running or stopping, its record is read this often. */
const MONITOR_EVERY_MS = 10_000;

function formatPct(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return "—";
  return `${(value * 100).toFixed(2)}%`;
}

function formatNum(value: number | null | undefined, digits = 2): string {
  if (value == null || Number.isNaN(value)) return "—";
  return value.toFixed(digits);
}

function GateMetrics({ gate }: { gate: PromotionGateResult | undefined }) {
  if (!gate?.ok) return null;
  const summary = gate.run_summary;
  return (
    <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
      <MetricChip label="Total return" value={formatPct(summary?.total_return)} />
      <MetricChip label="Sharpe" value={formatNum(summary?.sharpe_ratio)} />
      <MetricChip label="Max DD" value={formatPct(summary?.max_drawdown)} />
      <MetricChip label="Annual" value={formatPct(summary?.annual_return)} />
    </div>
  );
}

function MetricChip({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-md border bg-card px-3 py-2">
      <div className="text-xs text-muted-foreground">{label}</div>
      <div className="mt-1 text-sm font-semibold tabular-nums">{value}</div>
    </div>
  );
}

const TONE: Record<RunnerState["tone"], string> = {
  ok: "bg-accent-soft text-ink",
  wait: "bg-surface-sunk text-ink-muted",
  warn: "bg-warn-soft text-warn",
  off: "bg-surface-sunk text-ink-faint",
};

function RunnerBadge({ deployment }: { deployment: PaperDeployment }) {
  const state = runnerWords(deployment);
  return (
    <span data-testid="runner-status" className={`rounded px-1.5 py-0.5 ${TONE[state.tone]}`}>
      {state.text}
    </span>
  );
}

function DeploymentRow({
  deployment,
  name,
  selected,
  onSelect,
}: {
  deployment: PaperDeployment;
  /** The strategy's name, when the runs list knows it (#869). */
  name?: string;
  selected: boolean;
  onSelect: () => void;
}) {
  return (
    <Button
      type="button"
      onClick={onSelect}
      variant={selected ? "secondary" : "ghost"}
      className="h-auto w-full flex-col items-start justify-start rounded-none border-b px-3 py-2.5 text-left"
    >
      <div className="w-full truncate text-[12px] font-medium text-ink">{name ?? "Strategy not recorded"}</div>
      <div className="mt-0.5 text-[10px] text-ink-faint">
        {runTimeLabel(deployment.created_at) ? `deployed ${runTimeLabel(deployment.created_at)}` : "deployed"}
      </div>
      <div className="mt-1 whitespace-normal text-[10px]">
        <RunnerBadge deployment={deployment} />
      </div>
    </Button>
  );
}

/** What the server said back about a request, in plain words. */
function requestOutcome(action: DeploymentAction, result: DeploymentRequestResult): { ok: boolean; text: string } {
  if (!result.ok) return { ok: false, text: refusalWords(result.code) };
  if (action === "start") return { ok: true, text: "Deployment requested. The paper runner starts it within a minute; its status shows below." };
  if (action === "stop_and_liquidate") return { ok: true, text: "Stop requested. The runner stops it and closes its positions." };
  return { ok: true, text: "Stop requested. The runner stops it; its positions and orders stay at the broker." };
}

function DeploymentMonitor({
  deploymentId,
  summary,
  name,
}: {
  deploymentId: string;
  summary: PaperDeployment | undefined;
  name?: string;
}) {
  const queryClient = useQueryClient();
  const [outcome, setOutcome] = useState<{ ok: boolean; text: string } | null>(null);
  useEffect(() => setOutcome(null), [deploymentId]);

  const detailQuery = useQuery({
    queryKey: ["paper-deployment", deploymentId],
    queryFn: () => fetchPaperDeployment(deploymentId),
    refetchInterval: (query) => (query.state.data && holdsSlot(query.state.data) ? MONITOR_EVERY_MS : false),
  });
  const deployment = detailQuery.data ?? summary;

  const stopMutation = useMutation({
    mutationFn: (action: DeploymentAction) => requestDeployment({ action, deploymentId }),
    onSuccess: (result, action) => {
      setOutcome(requestOutcome(action, result));
      void queryClient.invalidateQueries({ queryKey: ["paper-deployments"] });
      void queryClient.invalidateQueries({ queryKey: ["paper-deployment", deploymentId] });
    },
    onError: (err: Error) => setOutcome({ ok: false, text: err.message }),
  });

  if (!deployment) {
    if (detailQuery.isError) return <p className="text-[12px] text-danger">{(detailQuery.error as Error).message}</p>;
    return <p className="text-[12px] text-ink-muted">Loading status…</p>;
  }

  const alerts = deployment.alerts;
  const skipped = deployment.skipped_sessions;
  const reported = Array.isArray(alerts) || Array.isArray(skipped);

  return (
    <div data-testid="deployment-monitor" className="space-y-3 text-[12px]">
      <div>
        <h4 className="text-sm font-semibold text-ink">{name ?? "Strategy not recorded"}</h4>
        <div className="mt-1">
          <CopyIdBadge id={deployment.deployment_id} label="Deployment" head={10} tail={8} />
        </div>
      </div>

      <dl className="grid grid-cols-[max-content_1fr] gap-x-3 gap-y-1">
        <dt className="text-ink-muted">Status</dt>
        <dd><RunnerBadge deployment={deployment} /></dd>
        <dt className="text-ink-muted">Last heard from</dt>
        <dd data-testid="runner-heartbeat">{runTimeLabel(deployment.heartbeat_at) ?? "Not yet"}</dd>
        <dt className="text-ink-muted">Last request</dt>
        <dd>
          {{ start: "Start", stop: "Stop", stop_and_liquidate: "Stop and close positions" }[deployment.requested_action ?? "start"] ?? "None"}
          {runTimeLabel(deployment.requested_at) ? `, ${runTimeLabel(deployment.requested_at)}` : ""}
        </dd>
        <dt className="text-ink-muted">Account</dt>
        <dd>Paper</dd>
      </dl>

      {canStop(deployment) ? (
        <div className="flex flex-wrap gap-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={stopMutation.isPending}
            onClick={() => {
              if (window.confirm("Stop this paper deployment? Its positions and open orders stay at the broker as they are.")) {
                stopMutation.mutate("stop");
              }
            }}
          >
            Stop
          </Button>
          <Button
            type="button"
            variant="destructive"
            size="sm"
            disabled={stopMutation.isPending}
            onClick={() => {
              if (window.confirm("Stop this paper deployment and close all its positions and open orders on the paper account?")) {
                stopMutation.mutate("stop_and_liquidate");
              }
            }}
          >
            Stop and close positions
          </Button>
        </div>
      ) : null}
      {outcome ? (
        <p role="status" data-testid="stop-outcome" className={`text-[12px] ${outcome.ok ? "text-accent" : "text-warn"}`}>
          {outcome.text}
        </p>
      ) : null}

      <section data-testid="deployment-alerts" className="border-t border-line pt-2">
        <h5 className="text-[11px] font-semibold uppercase tracking-wide text-ink-faint">Alerts</h5>
        {Array.isArray(alerts) ? (
          alerts.length === 0 ? (
            <p className="mt-1 text-ink-muted">No alerts.</p>
          ) : (
            <ul className="mt-1 space-y-1">
              {alerts.map((alert, index) => (
                <li key={`${alert.at ?? ""}-${index}`} className="rounded bg-warn-soft px-2 py-1 text-warn">
                  {runTimeLabel(alert.at) ? `${runTimeLabel(alert.at)}: ` : ""}
                  {alert.message}
                </li>
              ))}
            </ul>
          )
        ) : null}
      </section>
      <section data-testid="deployment-skipped" className="border-t border-line pt-2">
        <h5 className="text-[11px] font-semibold uppercase tracking-wide text-ink-faint">Skipped sessions</h5>
        {Array.isArray(skipped) ? (
          skipped.length === 0 ? (
            <p className="mt-1 text-ink-muted">No session was skipped.</p>
          ) : (
            <ul className="mt-1 space-y-1">
              {skipped.map((item) => (
                <li key={item.session} className="rounded bg-surface-sunk px-2 py-1">
                  <span className="font-medium tabular-nums">{item.session}</span>
                  {item.reason ? `: ${item.reason}` : ""}
                </li>
              ))}
            </ul>
          )
        ) : null}
      </section>
      {!reported ? (
        <p data-testid="monitor-not-reported" className="text-ink-muted">
          Alerts and skipped sessions aren't reported to Studio yet. The status above is what the paper runner last said.
        </p>
      ) : null}
    </div>
  );
}

export function PromotePanel({
  initialRunId,
}: {
  initialRunId?: string | null;
}) {
  const queryClient = useQueryClient();
  const [selectedRunId, setSelectedRunId] = useState<string | null>(initialRunId ?? null);
  const [selectedDeploymentId, setSelectedDeploymentId] = useState<string | null>(null);
  const [selectedAccountId, setSelectedAccountId] = useState<string | null>(null);
  const [startOutcome, setStartOutcome] = useState<{ ok: boolean; text: string } | null>(null);

  // Only finished runs can approve a deployment.
  const runsQuery = useQuery({
    queryKey: ["backtest-runs", "deploy"],
    queryFn: () => fetchBacktestRuns({ limit: 30, status: "done" }),
  });

  const deploymentsQuery = useQuery({
    queryKey: ["paper-deployments"],
    queryFn: () => fetchPaperDeployments(50),
    refetchInterval: (query) => ((query.state.data ?? []).some(holdsSlot) ? MONITOR_EVERY_MS : false),
  });

  // Paper accounts only: Studio never lists, asks for or stores keys (ADR 0100 rule 5).
  const accountQuery = useQuery({
    queryKey: ["live-account-profiles"],
    queryFn: fetchLiveAccountProfiles,
  });
  const paperAccounts: LiveAccountProfile[] = useMemo(
    () => (accountQuery.data ?? []).filter((item) => item.environment === "paper" && item.active),
    [accountQuery.data],
  );
  const account = paperAccounts.find((item) => item.id === selectedAccountId) ?? paperAccounts[0];

  const runs = runsQuery.data ?? [];
  const deployments = deploymentsQuery.data ?? [];
  const slotsHeld = deployments.filter(holdsSlot).length;
  const slotsFull = slotsHeld >= MAX_RUNNING;

  const selectedRun: BacktestRunSummary | undefined = useMemo(
    () => runs.find((r) => r.run_id === selectedRunId),
    [runs, selectedRunId],
  );

  const irId = selectedRun?.ir_id?.trim() ?? "";
  // Each strategy's name by its id, so runs and deployments read by name (#869).
  const strategyNames = useMemo(() => {
    const out: Record<string, string> = {};
    for (const run of runs) if (run.ir_id && run.spec_title) out[run.ir_id] = run.spec_title;
    return out;
  }, [runs]);

  useEffect(() => {
    if (initialRunId) setSelectedRunId(initialRunId);
  }, [initialRunId]);

  useEffect(() => {
    if (runs.length === 0) {
      setSelectedRunId(null);
      return;
    }
    if (!selectedRunId || !runs.some((r) => r.run_id === selectedRunId)) {
      setSelectedRunId(initialRunId ?? runs[0].run_id);
    }
  }, [runs, selectedRunId, initialRunId]);

  useEffect(() => {
    if (deployments.length === 0) {
      setSelectedDeploymentId(null);
      return;
    }
    if (!selectedDeploymentId || !deployments.some((d) => d.deployment_id === selectedDeploymentId)) {
      setSelectedDeploymentId(deployments[0].deployment_id);
    }
  }, [deployments, selectedDeploymentId]);

  const gateQuery = useQuery({
    queryKey: ["promotion-gate", selectedRunId, irId],
    queryFn: () => fetchPromotionGate(irId, selectedRunId!),
    enabled: Boolean(selectedRunId && irId),
    retry: false,
  });

  const startMutation = useMutation({
    mutationFn: () =>
      requestDeployment({ action: "start", irId, approvalRunId: selectedRunId!, accountProfileId: account!.id }),
    onSuccess: (result) => {
      setStartOutcome(requestOutcome("start", result));
      void queryClient.invalidateQueries({ queryKey: ["paper-deployments"] });
      if (result.ok) setSelectedDeploymentId(result.deployment.deployment_id);
    },
    onError: (err: Error) => setStartOutcome({ ok: false, text: err.message }),
  });

  // Whether this run can be deployed here, said before any account field (#869).
  const verdict = selectedRun
    ? deployVerdict({
        run: selectedRun,
        gate: gateQuery.data,
        gateError: gateQuery.error,
        gateLoading: gateQuery.isLoading,
      })
    : null;
  const canDeploy = verdict?.kind === "can_deploy";

  // --- WebMCP action bindings (agent control of the deploy panel). Starting a paper
  // deployment is a person's step in Studio only (ADR 0100), so agents can only select a run.
  useEffect(() => {
    return studioAgentBridge.registerAction("deploySelectRun", ({ run_id }: { run_id: string }) => {
      setStartOutcome(null);
      setSelectedRunId(run_id);
      return { selected_run_id: run_id };
    });
  }, []);

  useEffect(() => {
    studioAgentBridge.updateState({
      selectedDeploymentId,
      promotionGateStatus: gateQuery.data ?? null,
    });
  }, [selectedDeploymentId, gateQuery.data]);

  const selectedDeployment = deployments.find((d) => d.deployment_id === selectedDeploymentId);

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-background">
      <header className="shrink-0 border-b px-3 py-3 sm:px-4">
        <PageHeadline
          header="Deploy"
          subheader="Choose a finished backtest to run its strategy on a paper account, then watch and stop it here."
          className="space-y-1"
        />
      </header>
      <div className="flex min-h-0 flex-1 flex-col lg:flex-row">
      {/* On a phone the runs stack in a list about half the screen tall, not one sideways row (#869). */}
      <aside data-testid="deploy-runs" className="flex max-h-[45vh] w-full shrink-0 flex-col border-b bg-background lg:max-h-none lg:w-72 lg:border-b-0 lg:border-r">
        <div className="border-b px-3 py-2.5">
          <h2 className="text-sm font-semibold">Backtest runs</h2>
          <p className="mt-0.5 text-xs text-muted-foreground">Choose a run to see whether it can be deployed.</p>
        </div>
        <div className="min-h-0 flex-1 space-y-1 overflow-y-auto overflow-x-hidden p-2">
          {runsQuery.isLoading ? (
            <div className="px-3 py-6 text-sm text-muted-foreground">Loading runs…</div>
          ) : runs.length === 0 ? (
            <div className="px-3 py-6 text-center text-sm text-muted-foreground">No completed runs yet.</div>
          ) : (
            runs.map((run) => (
              <Button
                key={run.run_id}
                type="button"
                onClick={() => {
                  setStartOutcome(null);
                  setSelectedRunId(run.run_id);
                }}
                variant={run.run_id === selectedRunId ? "secondary" : "ghost"}
                className="h-auto w-full min-w-0 justify-start rounded-none border-x-0 border-t-0 border-b px-3 py-2.5 text-left"
              >
                <div className="w-full min-w-0">
                  <div className="truncate text-[12px] font-medium text-ink">{runStrategyName(run)}</div>
                  <div className="mt-0.5 truncate text-[10px] text-ink-muted">
                    {[runTimeLabel(run.run_timestamp) && `ran ${runTimeLabel(run.run_timestamp)}`, runTiming(run.schedule), runHeadline(run)]
                      .filter(Boolean)
                      .join(" · ")}
                  </div>
                </div>
              </Button>
            ))
          )}
        </div>
      </aside>

      <main className="flex min-w-0 flex-1 flex-col overflow-y-auto bg-surface-raised p-4">
        <section className="mb-6 max-w-5xl space-y-3">
          {selectedRun ? (
            <div data-testid="deploy-selected-run" className="rounded border border-line bg-surface p-3">
              <h2 className="text-base font-semibold text-ink">{runStrategyName(selectedRun)}</h2>
              <p className="mt-0.5 text-[12px] text-ink-muted">
                {[runTiming(selectedRun.schedule), runHeadline(selectedRun)].filter(Boolean).join(" · ")}
              </p>
              <div className="mt-1">
                <CopyIdBadge id={selectedRun.run_id} label="run" head={8} tail={6} />
              </div>
              {verdict ? (
                <p
                  data-testid="deploy-verdict"
                  role="status"
                  className={`mt-3 rounded border px-3 py-2 text-[12px] ${
                    verdict.kind === "can_deploy"
                      ? "border-accent/40 bg-accent-soft text-ink"
                      : verdict.kind === "checking"
                        ? "border-line bg-surface-sunk text-ink-muted"
                        : "border-warn/40 bg-warn-soft text-warn"
                  }`}
                >
                  {verdict.text}
                </p>
              ) : null}
              {canDeploy ? (
                <>
                  <GateMetrics gate={gateQuery.data} />
                  {gateQuery.data?.warnings && gateQuery.data.warnings.length > 0 ? (
                    <ul className="mt-3 space-y-1">
                      {gateQuery.data.warnings.map((w) => (
                        <li key={w} className="rounded border border-warn/40 bg-warn-soft px-2 py-1 text-[11px] text-warn">
                          {w}
                        </li>
                      ))}
                    </ul>
                  ) : null}
                </>
              ) : null}
            </div>
          ) : (
            <p className="text-[12px] text-ink-muted">Choose a finished backtest run.</p>
          )}

          {canDeploy ? (
            <Card data-testid="deploy-paper" className="p-3 shadow-none sm:p-4">
              <h3 className="text-sm font-semibold">Deploy to paper</h3>
              <p className="mt-1 text-xs text-muted-foreground">
                It trades the strategy exactly as this run saved it, on a paper account: no real money.
              </p>
              {accountQuery.isLoading ? (
                <p className="mt-3 text-[12px] text-ink-muted">Loading paper accounts…</p>
              ) : paperAccounts.length === 0 ? (
                <p data-testid="no-paper-account" className="mt-3 rounded bg-warn-soft px-3 py-2 text-[12px] text-warn">
                  This workspace has no active paper account. Someone with access to the server adds one; Studio
                  never asks for broker keys.
                </p>
              ) : (
                <div className="mt-3 max-w-sm">
                  <label className="mb-1.5 block text-sm font-medium" htmlFor="deploy-paper-account">Paper account</label>
                  <Select value={account?.id} onValueChange={setSelectedAccountId}>
                    <SelectTrigger id="deploy-paper-account" className="h-9 w-full text-sm"><SelectValue /></SelectTrigger>
                    <SelectContent>
                      {paperAccounts.map((item) => (
                        <SelectItem key={item.id} value={item.id}>{item.display_name}</SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
              )}
              <p data-testid="deploy-slots" className={`mt-3 text-[12px] ${slotsFull ? "text-warn" : "text-ink-muted"}`}>
                {slotsFull
                  ? `${slotsHeld} of ${MAX_RUNNING} paper deployments are running, the most this server runs at once. Stop one below first.`
                  : `${slotsHeld} of ${MAX_RUNNING} paper deployments running.`}
              </p>
              <div className="mt-3">
                <Button
                  type="button"
                  size="sm"
                  disabled={!account || !irId || slotsFull || startMutation.isPending}
                  onClick={() => {
                    if (!account) return;
                    if (window.confirm(`Deploy ${runStrategyName(selectedRun!)} to the paper account ${account.display_name}? It will send orders to that paper account.`)) {
                      setStartOutcome(null);
                      startMutation.mutate();
                    }
                  }}
                >
                  {startMutation.isPending ? "Deploying…" : "Deploy to paper"}
                </Button>
              </div>
              {startOutcome ? (
                <p role="status" data-testid="deploy-outcome" className={`mt-2 text-[12px] ${startOutcome.ok ? "text-accent" : "text-warn"}`}>
                  {startOutcome.text}
                </p>
              ) : null}
            </Card>
          ) : null}
        </section>

        <section className="flex min-h-0 flex-1 flex-col border-t border-line pt-4">
          <h3 className="text-sm font-semibold text-ink">Paper deployments</h3>
          <p className="mt-0.5 text-[11px] text-ink-muted">What the paper runner last said about each deployment, refreshed every 10 seconds while one runs.</p>

          {/* Side by side from tablet width; on a phone the list sits above the status (#869). */}
          <div data-testid="paper-deployments" className="mt-3 flex min-h-0 flex-1 flex-col gap-0 rounded border border-line bg-surface md:flex-row">
            <div className="max-h-[40vh] w-full shrink-0 overflow-y-auto border-b border-line md:max-h-none md:w-72 md:border-b-0 md:border-r">
              {deploymentsQuery.isLoading ? (
                <div className="px-3 py-6 text-[12px] text-ink-muted">Loading…</div>
              ) : deploymentsQuery.isError ? (
                <div className="px-3 py-6 text-[12px] text-danger">{(deploymentsQuery.error as Error).message}</div>
              ) : deployments.length === 0 ? (
                <div className="px-3 py-8 text-center text-[11px] text-ink-muted">No paper deployments yet.</div>
              ) : (
                deployments.map((d) => (
                  <DeploymentRow
                    key={d.deployment_id}
                    deployment={d}
                    name={d.ir_id ? strategyNames[d.ir_id] : undefined}
                    selected={d.deployment_id === selectedDeploymentId}
                    onSelect={() => setSelectedDeploymentId(d.deployment_id)}
                  />
                ))
              )}
            </div>
            <div className="min-w-0 flex-1 overflow-y-auto p-3 sm:p-4">
              {selectedDeploymentId ? (
                <DeploymentMonitor
                  deploymentId={selectedDeploymentId}
                  summary={selectedDeployment}
                  name={selectedDeployment?.ir_id ? strategyNames[selectedDeployment.ir_id] : undefined}
                />
              ) : (
                <p className="text-[12px] text-ink-muted">Select a deployment.</p>
              )}
            </div>
          </div>
        </section>
      </main>
      </div>
    </div>
  );
}
