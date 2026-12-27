import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { fetchLiveAccountProfiles, fetchPromotionGate } from "../api/live";
import { READINESS_CHECKING, usePaperReadiness } from "../lib/paperReadiness";
import {
  MAX_RUNNING,
  ageWords,
  alertWords,
  canRestart,
  hasActivePaperAccount,
  failingVersionCheck,
  hasPaperAccount,
  versionCheckWords,
  type VersionCheck,
  releasesAccount,
  fetchPaperDeployment,
  fetchPaperDeployments,
  orderWords,
  refusalSentence,
  fetchPaperSession,
  requestDeployment,
  runnerWords,
  type DeploymentAction,
  type PaperAlert,
  type PaperSessionLine,
  type DeploymentRequestResult,
  type PaperDeployment,
  type RunnerState,
  sessionDay,
} from "../api/paperDeployments";
import { fetchBacktestRuns } from "../api/backtests";
import type { BacktestRunSummary, LiveAccountProfile, PromotionGateResult } from "../types";
import { cn } from "../lib/utils";
import { IdBadge } from "./IdBadge";
import { versionName } from "../lib/versionWords";
import { DecisionTimelineFor } from "./DecisionTimeline";
import { StageBar } from "./StageBar";
import { approvalChecks, nextFromChecks } from "../lib/runApproval";
import { deployVerdict } from "../lib/deployVerdict";
import { runHeadline, runMeasures, runVersion, runStrategyName, runTiming, runTimeLabel } from "../lib/runListWords";
import { MeasureRow } from "./MeasureRow";
import { studioAgentBridge } from "../lib/studioAgentBridge";
import { Learnable, learnAttrs, topicHasText } from "../learn/Learnable";
import { skipReasonWords } from "../lib/skipReasonWords";
import { formatMeasure } from "../lib/measures";
import { useLearn } from "../learn/LearnProvider";
import { DEPLOY_TOPICS } from "../learn/tours";
import { PageHeadline } from "@sb/webapp-core/components/pageHeadline";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Card } from "@sb/webapp-core/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@sb/webapp-core/components/ui/select";
import { PanelState, panelStatus } from "./PanelState";

/**
 * The verdict's line above the gate's checklist: the first failing check already says the gate's
 * sentence, so the verdict doesn't say it twice.
 */
const APPROVAL_LEAD = "Not approved for paper yet. What's done and what's missing:";

/** While any deployment is starting, running or stopping, its record is read this often. */
const MONITOR_EVERY_MS = 10_000;

function GateMetrics({ gate }: { gate: PromotionGateResult | undefined }) {
  if (!gate?.ok) return null;
  const summary = gate.run_summary;
  return (
    // The run report's measures, written by the same rules and under the same names (#1003).
    <div data-testid="gate-metrics" className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
      <MetricChip label="Total return" value={formatMeasure("total_return", summary?.total_return)} />
      <MetricChip label="Sharpe" value={formatMeasure("sharpe_ratio", summary?.sharpe_ratio)} />
      <MetricChip label="Max drawdown" value={formatMeasure("max_drawdown", summary?.max_drawdown)} />
      <MetricChip label="Annual return" value={formatMeasure("annual_return", summary?.annual_return)} />
    </div>
  );
}

function MetricChip({ label, value }: { label: string; value: string }) {
  return (
    <div data-testid="gate-metric" className="rounded-md border bg-card px-3 py-2">
      <div className="text-xs text-muted-foreground">{label}</div>
      <div className="mt-1 text-sm font-semibold tabular-nums">{value}</div>
    </div>
  );
}

const TONE: Record<RunnerState["tone"], string> = {
  ok: "bg-accent-soft text-ink",
  wait: "bg-surface-sunk text-ink-muted",
  warn: "border border-warn bg-surface-sunk text-ink",
  off: "bg-surface-sunk text-ink-faint",
};

/** Phone-sized controls are at least 44 px tall (#883 Done when 11). */
const TOUCH = "max-sm:min-h-11";

export function RunnerBadge({ deployment }: { deployment: PaperDeployment }) {
  const state = runnerWords(deployment);
  return (
    <Learnable topic={DEPLOY_TOPICS.runnerStatus} value={state.text}>
      <span data-testid="runner-status" className={`inline-block rounded px-1.5 py-0.5 ${TONE[state.tone]}`}>
        {state.text}
      </span>
    </Learnable>
  );
}

/** The deployment's version by its save time (#1035); its hash is in the hover or the Version badge. */
function versionWords(deployment: Pick<PaperDeployment, "strategy_content_hash" | "strategy_content_saved_at">): string | null {
  return versionName(deployment.strategy_content_saved_at, deployment.strategy_content_hash);
}

/** One paper deployment in a list: Deploy and the nav's Monitor show the same row (#896). */
export function DeploymentRow({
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
  const heard = ageWords(deployment.heartbeat_at);
  const lapse = failingVersionCheck(deployment);
  // A sale that gave up: its alert says why and what fixes it, so the row shows it (#942 point 1).
  const saleFailed = deployment.runner_status === "liquidation_failed";
  const detailQuery = useQuery({
    queryKey: ["paper-deployment", deployment.deployment_id],
    queryFn: () => fetchPaperDeployment(deployment.deployment_id),
    enabled: saleFailed,
  });
  const failure = saleFailed
    ? (detailQuery.data?.alerts ?? []).find((alert) => alert.kind === "liquidation_failed")?.message
    : null;
  return (
    <Button
      type="button"
      onClick={onSelect}
      variant={selected ? "secondary" : "ghost"}
      className="h-auto w-full flex-col items-start justify-start rounded-none border-b px-3 py-2.5 text-left"
    >
      <div className="w-full truncate text-[12px] font-medium text-ink">{name ?? "Strategy not recorded"}</div>
      <div className="mt-0.5 text-[10px] text-ink-faint">
        {[versionWords(deployment), "paper", heard ? `heard from ${heard}` : null]
          .filter(Boolean)
          .join(" · ")}
      </div>
      <div className="mt-1 whitespace-normal text-[10px]">
        <RunnerBadge deployment={deployment} />
      </div>
      {lapse ? <ApprovalLapsed check={lapse} compact /> : null}
      {failure ? (
        <p data-testid="sale-failed-alert" className="mt-1 whitespace-normal text-[10px] text-ink">
          The runner said: {failure}
        </p>
      ) : null}
    </Button>
  );
}

/** A running deployment whose approval was withdrawn after it started (#942 point 2). */
function ApprovalLapsed({ check, compact = false }: { check: VersionCheck; compact?: boolean }) {
  return (
    <p
      data-testid="approval-lapsed"
      className={compact ? "mt-1 whitespace-normal text-[10px] font-medium text-warn" : "rounded border border-warn bg-surface-sunk px-2 py-1.5 text-ink"}
    >
      {versionCheckWords(check)}
    </p>
  );
}

/** What the server said back about a request, in plain words. */
function requestOutcome(
  action: DeploymentAction,
  result: DeploymentRequestResult,
  running = true,
): { ok: boolean; text: string } {
  if (!result.ok) return { ok: false, text: refusalSentence(result) };
  if (action === "start") {
    const cancelled = result.cancelledSale ? " The sale that was waiting is cancelled; nothing was sold." : "";
    return { ok: true, text: `Requested. The paper runner picks it up within a minute; its status shows below.${cancelled}` };
  }
  if (action === "stop_and_liquidate" && !running) {
    return { ok: true, text: "Sale requested. The runner cancels the account's open orders and sells every position at market." };
  }
  if (action === "stop_and_liquidate") return { ok: true, text: "Stop requested. The runner stops it and sells every position at market." };
  return { ok: true, text: "Stop requested. The runner stops it; its positions and orders stay at the broker." };
}

type Choice = "stop" | "stop_and_liquidate" | "start";

const STOP_CHOICES: Record<Choice, { ask: string; confirm: string }> = {
  stop: {
    ask: "Stop this deployment? Its positions and open orders stay at the broker as they are; nothing is sold. The paper account stays with this deployment until it sells everything.",
    confirm: "Yes, stop it",
  },
  stop_and_liquidate: {
    ask: "Stop this deployment, then cancel every open order and sell every position in this paper account at market? This can't be undone.",
    confirm: "Yes, stop and sell everything",
  },
  start: {
    ask: "Start this deployment again, with the same strategy, run and paper account? It takes one of the 2 slots for deployments running at once.",
    confirm: "Yes, start it again",
  },
};

/** Selling once it no longer runs: nothing to stop, only orders to cancel and positions to sell. */
const SELL_ENDED = {
  ask: "Cancel every open order and sell every position in this paper account at market? This can't be undone.",
  confirm: "Yes, sell everything",
};

/** An empty stopped deployment: the sale only frees its account, so it is asked calmly. */
const RELEASE = {
  label: "Release the account",
  ask: "Release this deployment's paper account? The runner cancels any orders left and sells anything still held, then another deployment can use the account. This deployment last reported no positions of its own.",
  confirm: "Yes, release it",
};

/** Starting again while a sale still waits: the start replaces the sale (#909 finding 3). */
const START_CANCELS_SALE =
  "Starting again cancels the stop and sell you asked for. Anything already sold stays sold; every other position and order stays in the account.";

/**
 * The confirm's question. The engine's count is this deployment's, while a sale covers the whole
 * paper account, so the count is said as this deployment's only (#909 finding 4).
 */
function stopQuestion(action: Choice, deployment: PaperDeployment, running: boolean): string {
  if (action === "start") {
    return deployment.sale_pending ? `${STOP_CHOICES.start.ask} ${START_CANCELS_SALE}` : STOP_CHOICES.start.ask;
  }
  if (action !== "stop_and_liquidate") return STOP_CHOICES[action].ask;
  if (releasesAccount(deployment)) return RELEASE.ask;
  const ask = running ? STOP_CHOICES.stop_and_liquidate.ask : SELL_ENDED.ask;
  const positions = deployment.open_positions;
  if (positions == null) return ask;
  if (positions === 0) return `${ask} This deployment last reported no positions of its own. The sale still sells every position in the account.`;
  const own = positions === 1 ? "1 position" : `${positions} positions`;
  return `${ask} This deployment last reported ${own} of its own. The sale also sells any other position in the account.`;
}

function confirmWords(action: Choice, running: boolean, release: boolean): string {
  if (action === "stop_and_liquidate" && release) return RELEASE.confirm;
  return action === "stop_and_liquidate" && !running ? SELL_ENDED.confirm : STOP_CHOICES[action].confirm;
}

/** One session: decided (with its members and orders on demand) or skipped, with the reason. */
function SessionLine({ deploymentId, line }: { deploymentId: string; line: PaperSessionLine }) {
  const [open, setOpen] = useState(false);
  const recordQuery = useQuery({
    queryKey: ["paper-session", deploymentId, line.record],
    queryFn: () => fetchPaperSession(line.record!),
    enabled: open && Boolean(line.record),
    staleTime: Infinity,
  });
  const members = recordQuery.data?.members ?? [];
  const orders = recordQuery.data?.orders ?? [];
  return (
    <li data-testid="session-line" className="rounded bg-surface-sunk px-2 py-1">
      <div className="flex flex-wrap items-center justify-between gap-x-2">
        <span>
          <span className="font-medium">{sessionDay(line.session)}</span>
          {line.skipped ? `: skipped, ${skipReasonWords(line.reason, "paper")}` : ": decided"}
        </span>
        {line.record && !recordQuery.isError ? (
          <Button type="button" variant="ghost" size="sm" className={`h-7 px-2 text-[11px] ${TOUCH}`} aria-expanded={open} onClick={() => setOpen((v) => !v)}>
            {open ? "Hide record" : "Members and orders"}
          </Button>
        ) : null}
      </div>
      {open ? (
        recordQuery.isPending ? (
          <PanelState size="row" testId="session-record-state" status={{ kind: "loading", what: "this session's record" }} />
        ) : recordQuery.isError ? (
          <p className="mt-1 text-ink-muted">This session's record can't be opened yet.</p>
        ) : (
          <div data-testid="session-record" className="mt-1 space-y-1 text-[11px]">
            {(recordQuery.data?.unreadable ?? []).map((text) => (
              <p key={text} data-testid="session-unreadable" className="font-medium text-ink">{text}</p>
            ))}
            <p>
              <span className="text-ink-muted">Members ({members.length}): </span>
              {members.length ? members.join(", ") : "none"}
            </p>
            <div>
              <span className="text-ink-muted">Orders ({orders.length}){orders.length ? ":" : ": none"}</span>
              {orders.length ? (
                <ul className="ml-3 list-disc">
                  {orders.map((order, index) => (
                    <li key={`${order.order_id ?? index}`}>{orderWords(order)}</li>
                  ))}
                </ul>
              ) : null}
            </div>
          </div>
        )
      ) : null}
    </li>
  );
}

function AlertList({ alerts }: { alerts: PaperAlert[] }) {
  if (alerts.length === 0) return <p className="mt-1 text-ink-muted">No alerts.</p>;
  return (
    <ul className="mt-1 space-y-1.5">
      {alerts.map((alert, index) => {
        const words = alertWords(alert);
        return (
          <Learnable key={`${alert.at ?? ""}-${index}`} topic={alert.kind === "protection" ? DEPLOY_TOPICS.confirmedCancel : DEPLOY_TOPICS.alert}>
          <li data-testid="deployment-alert" className="rounded border border-line bg-surface-sunk px-2 py-1.5">
            <div className="flex flex-wrap items-baseline justify-between gap-x-2">
              <span className="font-medium text-ink">{words.what}</span>
              <span className="text-[10px] tabular-nums text-ink-faint">{runTimeLabel(alert.at) ?? (alert.session ? sessionDay(alert.session) : "")}</span>
            </div>
            <div className="mt-0.5 text-ink-muted">{words.did}</div>
            <div className={`mt-0.5 text-[11px] ${words.act ? "font-semibold text-ink" : "text-ink-muted"}`}>
              {words.act ? "A person should look at this." : "Nothing to do."}
            </div>
          </li>
          </Learnable>
        );
      })}
    </ul>
  );
}

function DeploymentMonitor({
  deploymentId,
  summary,
  name,
  accounts,
}: {
  deploymentId: string;
  summary: PaperDeployment | undefined;
  name?: string;
  accounts: LiveAccountProfile[];
}) {
  const queryClient = useQueryClient();
  const [outcome, setOutcome] = useState<{ ok: boolean; text: string } | null>(null);
  const [asking, setAsking] = useState<Choice | null>(null);
  useEffect(() => {
    setOutcome(null);
    setAsking(null);
  }, [deploymentId]);

  const detailQuery = useQuery({
    queryKey: ["paper-deployment", deploymentId],
    queryFn: () => fetchPaperDeployment(deploymentId),
    refetchInterval: (query) => (query.state.data?.holds_slot ? MONITOR_EVERY_MS : false),
  });
  const deployment = detailQuery.data ?? summary;
  const lapse = deployment ? failingVersionCheck(deployment) : null;

  const stopMutation = useMutation({
    mutationFn: (action: DeploymentAction) =>
      requestDeployment(
        action === "start" && deployment?.sale_pending
          ? { action, deploymentId, cancelPendingSale: true }
          : { action, deploymentId },
      ),
    onSuccess: (result, action) => {
      setAsking(null);
      setOutcome(requestOutcome(action, result, Boolean(deployment?.holds_slot)));
      void queryClient.invalidateQueries({ queryKey: ["paper-deployments"] });
      void queryClient.invalidateQueries({ queryKey: ["paper-deployment", deploymentId] });
    },
    onError: (err: Error) => {
      setAsking(null);
      setOutcome({ ok: false, text: `The request wasn't recorded: ${err.message}` });
    },
  });

  if (!deployment) {
    return (
      <PanelState
        size="inline"
        testId="deployment-status-state"
        status={panelStatus(detailQuery, { what: "this deployment's status" })}
      />
    );
  }
  const running = deployment.holds_slot;
  // A sale already asked for and still waiting adds nothing (#909); the server admits it anyway.
  const offersSale = deployment.can_sell && !deployment.sale_pending;

  const accountId = deployment.configuration?.account_profile_id;
  const account = accounts.find((item) => item.id === accountId);
  const heard = ageWords(deployment.heartbeat_at);
  const record = deployment.paper_record;
  const skipped = deployment.skipped_sessions ?? [];

  return (
    <div data-testid="deployment-monitor" className="space-y-3 text-[12px]">
      <div>
        <h4 className="text-sm font-semibold text-ink">{name ?? "Strategy not recorded"}</h4>
        <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-ink-muted">
          {versionWords(deployment) ? <span data-testid="deployment-version">{versionWords(deployment)}</span> : null}
          <IdBadge kind="version" id={deployment.strategy_content_hash} />
          <IdBadge kind="deployment" id={deployment.deployment_id} />
        </div>
      </div>

      {lapse ? <ApprovalLapsed check={lapse} /> : null}
      <dl className="grid grid-cols-[max-content_1fr] gap-x-3 gap-y-1">
        <dt className="text-ink-muted">Status</dt>
        <dd><RunnerBadge deployment={deployment} /></dd>
        <dt className="text-ink-muted">Last heard from</dt>
        <dd data-testid="runner-heartbeat">
          {heard ? `${heard} (${runTimeLabel(deployment.heartbeat_at)})` : "Not yet"}
        </dd>
        <dt className="text-ink-muted">Account</dt>
        <dd>{account ? `${account.display_name}, paper` : "Paper account"}: no real money</dd>
        <dt className="text-ink-muted">Open positions</dt>
        <dd data-testid="open-positions">{deployment.open_positions ?? "Not reported yet"}</dd>
        <dt className="text-ink-muted">Next decision</dt>
        <dd data-testid="next-session">
          {deployment.next_session ? `${sessionDay(deployment.next_session)}, after that day's data loads` : "Not reported yet"}
        </dd>
      </dl>

      {/* Always shown: when nothing is offered, the note says why. */}
      <div className="space-y-2" data-testid="deployment-controls">
        <div className="flex flex-wrap gap-2">
          {deployment.holds_slot ? (
            <Learnable topic={DEPLOY_TOPICS.stop} id="deploy:stop">
              <Button
                type="button"
                variant="outline"
                size="sm"
                className={TOUCH}
                disabled={stopMutation.isPending}
                onClick={() => setAsking("stop")}
              >
                Stop
              </Button>
            </Learnable>
          ) : null}
          {offersSale ? (
            <Learnable topic={DEPLOY_TOPICS.stopAndSell} id="deploy:stop-and-sell">
              <Button
                type="button"
                variant="outline"
                size="sm"
                className={releasesAccount(deployment) ? TOUCH : `${TOUCH} border-danger text-danger`}
                disabled={stopMutation.isPending}
                onClick={() => setAsking("stop_and_liquidate")}
              >
                {running ? "Stop and sell everything" : releasesAccount(deployment) ? RELEASE.label : "Sell its positions"}
              </Button>
            </Learnable>
          ) : null}
          {canRestart(deployment) ? (
            <Button
              type="button"
              variant="outline"
              size="sm"
              className={TOUCH}
              disabled={stopMutation.isPending}
              onClick={() => setAsking("start")}
            >
              Start again
            </Button>
          ) : null}
        </div>
        <p data-testid="deployment-controls-note" className="text-[11px] text-ink-muted">
          {!hasPaperAccount(deployment)
            ? running
              ? "Stop leaves its positions and orders at the broker. This deployment names no paper account, so Studio can't sell for it."
              : "It no longer runs. It names no paper account, so anything it holds is managed at the broker."
            : !hasActivePaperAccount(deployment, accounts)
              ? running
                ? "Stop leaves its positions and orders at the broker. Its paper account isn't active on this server, so Studio can't sell for it."
                : "It no longer runs. Its paper account isn't active on this server, so anything it holds is managed at the broker."
            : deployment.sale_pending
              ? "It no longer runs. The sale you asked for is with the runner; Start again cancels the sale."
            : !deployment.holds_slot && !deployment.holds_account
              ? "It no longer runs and has sold everything. Its paper account is free for another deployment."
            : releasesAccount(deployment)
              ? "It no longer runs and last reported no positions. Its paper account stays with it until you release it."
            : running
              ? "Stop leaves its positions and orders at the broker. Stop and sell everything also sells every position in this paper account at market."
              : "It no longer runs. Its positions and orders stay at the broker, and its paper account stays with it, until you sell them."}
        </p>
        {asking ? (
          <div data-testid="stop-confirm" role="alertdialog" className={`rounded border p-2.5 ${asking === "stop_and_liquidate" && !releasesAccount(deployment) ? "border-danger/50 bg-danger/5" : "border-line bg-surface-sunk"}`}>
            <p className="text-ink">{stopQuestion(asking, deployment, running)}</p>
            <div className="mt-2 flex flex-wrap gap-2">
              <Button
                type="button"
                size="sm"
                variant={asking === "stop_and_liquidate" && !releasesAccount(deployment) ? "destructive" : "default"}
                className={TOUCH}
                disabled={stopMutation.isPending}
                onClick={() => stopMutation.mutate(asking)}
              >
                {stopMutation.isPending ? "Asking…" : confirmWords(asking, running, releasesAccount(deployment))}
              </Button>
              <Button type="button" size="sm" variant="ghost" className={TOUCH} onClick={() => setAsking(null)}>
                Cancel
              </Button>
            </div>
          </div>
        ) : null}
      </div>
      {outcome ? (
        <p role="status" data-testid="stop-outcome" className={`text-[12px] ${outcome.ok ? "text-accent" : "font-medium text-ink"}`}>
          {outcome.text}
        </p>
      ) : null}

      {record === "unavailable" ? (
        <p data-testid="paper-record-unavailable" className="rounded border border-warn bg-surface-sunk px-2 py-1.5 text-ink">
          Studio can't read this deployment's record just now, so its alerts and skipped sessions can't be shown.
        </p>
      ) : record === "not_started" ? (
        <p data-testid="paper-record-not-started" className="border-t border-line pt-2 text-ink-muted">
          Nothing recorded yet. Its alerts and skipped sessions show here once it has run.
        </p>
      ) : record === "available" ? (
        <>
          <section data-testid="deployment-alerts" className="border-t border-line pt-2">
            <Learnable topic={DEPLOY_TOPICS.alert} id="deploy:alerts">
              <h5 className="text-[11px] font-semibold uppercase tracking-wide text-ink-faint">Alerts, newest first</h5>
            </Learnable>
            <AlertList alerts={deployment.alerts ?? []} />
          </section>
          <section data-testid="deployment-skipped" className="border-t border-line pt-2">
            <Learnable topic={DEPLOY_TOPICS.skipped} id="deploy:skipped">
              <h5 className="text-[11px] font-semibold uppercase tracking-wide text-ink-faint">
                Skipped sessions ({skipped.length})
              </h5>
            </Learnable>
            {skipped.length === 0 ? (
              <p className="mt-1 text-ink-muted">No session was skipped.</p>
            ) : (
              <>
                <Learnable topic={DEPLOY_TOPICS.skippedOrders} id="deploy:skipped-orders">
                  <p className="mt-1 text-[11px] text-ink-muted">
                    A skipped session places no new orders; its resting orders and stops keep working.
                  </p>
                </Learnable>
                <ul className="mt-1 space-y-1">
                  {skipped.map((item) => (
                    <li key={item.session} className="rounded bg-surface-sunk px-2 py-1">
                      <span className="font-medium">{sessionDay(item.session)}</span>: {skipReasonWords(item.reason, "paper")}
                    </li>
                  ))}
                </ul>
              </>
            )}
          </section>
          <section data-testid="deployment-sessions" className="border-t border-line pt-2">
            <h5 className="text-[11px] font-semibold uppercase tracking-wide text-ink-faint">
              Sessions, newest first ({(deployment.sessions ?? []).length})
            </h5>
            {(deployment.sessions ?? []).length === 0 ? (
              <p className="mt-1 text-ink-muted">No session has been decided yet.</p>
            ) : (
              <ul className="mt-1 space-y-1">
                {(deployment.sessions ?? []).map((line) => (
                  <SessionLine key={line.session} deploymentId={deployment.deployment_id} line={line} />
                ))}
              </ul>
            )}
          </section>
        </>
      ) : null}
    </div>
  );
}

/**
 * A Deploy row's time and schedule, under its measures (#1003). The time comes first: it alone
 * tells same-named runs apart, so the schedule gives way before it (designer on c2b3f1a7).
 */
function runRowAfter(run: BacktestRunSummary): string | null {
  const time = runTimeLabel(run.run_timestamp);
  return [time && `ran ${time}`, runTiming(run.schedule)].filter(Boolean).join(" · ") || null;
}

export function PromotePanel({
  initialRunId,
}: {
  initialRunId?: string | null;
}) {
  const queryClient = useQueryClient();
  const [selectedRunId, setSelectedRunId] = useState<string | null>(initialRunId ?? null);
  // Monitor's rows open Deploy on their deployment: /deploy?deployment=<id> (#896).
  const [selectedDeploymentId, setSelectedDeploymentId] = useState<string | null>(
    () => new URLSearchParams(window.location.search).get("deployment"),
  );
  const [selectedAccountId, setSelectedAccountId] = useState<string | null>(null);
  const [startOutcome, setStartOutcome] = useState<{ ok: boolean; text: string } | null>(null);
  const [reviewing, setReviewing] = useState(false);
  const selectedRunRef = useRef<HTMLDivElement>(null);
  const learn = useLearn();
  // The open Learn panel leaves the detail about 60px beside the list below 1280px, so stack them (#1574).
  const stackDeployments = learn?.enabled ?? false;
  // The slots line is two elements (plain or warning), so it takes Learnable's attributes directly.
  const learnTargetAttrs = (topic: string, id: string) =>
    !learn || topicHasText(learn.topic(topic)) ? learnAttrs(topic, null, id) : { "data-learn-id": id };

  // Only finished runs can approve a deployment.
  const runsQuery = useQuery({
    queryKey: ["backtest-runs", "deploy"],
    queryFn: () => fetchBacktestRuns({ limit: 30, status: "done" }),
  });

  const deploymentsQuery = useQuery({
    queryKey: ["paper-deployments"],
    queryFn: () => fetchPaperDeployments(50),
    refetchInterval: (query) => ((query.state.data ?? []).some((d) => d.holds_slot) ? MONITOR_EVERY_MS : false),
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
  // Each list's first-load state (#1000). A failed refetch keeps the list on screen: ready.
  const runsStatus = panelStatus(runsQuery, {
    what: "the finished runs",
    empty: (data) => (data.length === 0 ? { text: "No finished runs yet. Run a backtest from a strategy first." } : null),
  });
  const accountsStatus = panelStatus(accountQuery, { what: "the paper accounts" });
  const deploymentsStatus = panelStatus(deploymentsQuery, { what: "your paper deployments" });
  const readiness = usePaperReadiness(runsQuery.data);
  const deployments = deploymentsQuery.data ?? [];
  const slotsHeld = deployments.filter((d) => d.holds_slot).length;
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
    // Only once the list has loaded: a deployment named in the address stays chosen meanwhile.
    if (!deploymentsQuery.isSuccess) return;
    if (deployments.length === 0) {
      setSelectedDeploymentId(null);
      return;
    }
    if (!selectedDeploymentId || !deployments.some((d) => d.deployment_id === selectedDeploymentId)) {
      setSelectedDeploymentId(deployments[0].deployment_id);
    }
  }, [deployments, selectedDeploymentId, deploymentsQuery.isSuccess]);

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
      setReviewing(false);
      setStartOutcome(requestOutcome("start", result));
      void queryClient.invalidateQueries({ queryKey: ["paper-deployments"] });
      if (result.ok) setSelectedDeploymentId(result.deployment.deployment_id);
    },
    onError: (err: Error) => {
      setReviewing(false);
      setStartOutcome({ ok: false, text: `The start wasn't recorded: ${err.message}` });
    },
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

  // What the run still needs, each approval area on its own line, as the gate serves them (ADR
  // 0103 rule 3). None when a check on the run itself refused: that is about the run, not its sign-offs.
  const approval = approvalChecks(gateQuery.data);

  // --- WebMCP action bindings (agent control of the deploy panel). Starting a paper
  // deployment is a person's step in Studio only (ADR 0100), so agents can only select a run.
  useEffect(() => {
    return studioAgentBridge.registerAction("deploySelectRun", ({ run_id }: { run_id: string }) => {
      setStartOutcome(null);
      setReviewing(false);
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

  const slotTarget = learnTargetAttrs(DEPLOY_TOPICS.slots, "deploy:slots");
  const selectedDeployment = deployments.find((d) => d.deployment_id === selectedDeploymentId);

  return (
    // Below lg the page scrolls as one: no detail squeezed into a nested box under the runs (#948).
    <div data-testid="deploy-page" className="flex min-h-0 flex-1 flex-col overflow-y-auto bg-background lg:overflow-hidden">
      <Learnable topic={DEPLOY_TOPICS.paperTrading} id="deploy:header">
        <header className="shrink-0 border-b px-3 py-3 sm:px-4">
          <PageHeadline
            header="Deploy"
            subheader="Runs a finished backtest's strategy on a paper account, and watches and stops it here."
            className="space-y-1"
          />
          {/* Said once: not again when the chosen run's verdict already says the same (#923 review). */}
          {(readiness.kind === "closed" && readiness.text !== verdict?.text) ||
          (readiness.kind === "unknown" && verdict?.kind !== "check_failed") ? (
            <p data-testid="paper-closed" role="status" className="mt-2 rounded border border-warn bg-surface-sunk px-3 py-2 text-[12px] font-medium text-ink">
              {readiness.text}
            </p>
          ) : readiness.kind === "checking" ? (
            <p data-testid="paper-checking" role="status" className="mt-2 text-[12px] text-ink-muted">{READINESS_CHECKING}</p>
          ) : null}
        </header>
      </Learnable>
      <div className="flex flex-col lg:min-h-0 lg:flex-1 lg:flex-row">
      {/* On a phone the runs stack in a list about half the screen tall, not one sideways row (#869). */}
      <aside data-testid="deploy-runs" className="flex max-h-[45vh] w-full shrink-0 flex-col border-b bg-background lg:max-h-none lg:w-72 lg:border-b-0 lg:border-r">
        <div className="border-b px-3 py-2.5">
          <h2 className="text-sm font-semibold">Backtest runs</h2>
          <p className="mt-0.5 text-xs text-muted-foreground">Choose a run to see whether it can be deployed.</p>
        </div>
        <div className="min-h-0 flex-1 space-y-1 overflow-y-auto overflow-x-hidden p-2">
          {runsStatus.kind !== "ready" ? (
            <PanelState size="inline" testId="deploy-runs-state" status={runsStatus} />
          ) : (
            runs.map((run) => (
              <Button
                key={run.run_id}
                type="button"
                onClick={() => {
                  setStartOutcome(null);
                  setReviewing(false);
                  setSelectedRunId(run.run_id);
                  // Below the large breakpoint the verdict sits under the runs list: bring it into view.
                  if (typeof window !== "undefined" && window.innerWidth < 1024) {
                    requestAnimationFrame(() => selectedRunRef.current?.scrollIntoView?.({ block: "start", behavior: "smooth" }));
                  }
                }}
                variant={run.run_id === selectedRunId ? "secondary" : "ghost"}
                className="h-auto w-full min-w-0 justify-start rounded-none border-x-0 border-t-0 border-b px-3 py-2.5 text-left"
              >
                <div className="w-full min-w-0">
                  <div className="truncate text-[12px] font-medium text-ink">{runStrategyName(run)}</div>
                  {/* The measures first, each whole; then the schedule and time, which give way (#1003). */}
                  {runMeasures(run) ? (
                    <MeasureRow
                      testIdPrefix="deploy-run"
                      measures={runMeasures(run)!}
                      after={runRowAfter(run)}
                      className="mt-0.5 text-[10px]"
                    />
                  ) : (
                    <div className="mt-0.5 truncate text-[10px] text-ink-muted">
                      {[runHeadline(run), runRowAfter(run)].filter(Boolean).join(" · ")}
                    </div>
                  )}
                </div>
              </Button>
            ))
          )}
        </div>
      </aside>

      <main data-testid="deploy-detail" className="flex min-w-0 flex-1 flex-col bg-surface-raised p-4 lg:overflow-y-auto">
        <section className="mb-6 max-w-5xl space-y-3">
          {selectedRun ? (
            <div ref={selectedRunRef} data-testid="deploy-selected-run" className="scroll-mt-2 rounded border border-line bg-surface p-3">
              <h2 className="text-base font-semibold text-ink">{runStrategyName(selectedRun)}</h2>
              {runMeasures(selectedRun) ? (
                <MeasureRow
                  testIdPrefix="deploy-selected"
                  measures={runMeasures(selectedRun)!}
                  after={runTiming(selectedRun.schedule)}
                  className="mt-0.5 text-[12px]"
                />
              ) : (
                <p className="mt-0.5 text-[12px] text-ink-muted">
                  {[runTiming(selectedRun.schedule), runHeadline(selectedRun)].filter(Boolean).join(" · ")}
                </p>
              )}
              {selectedRun.ir_id ? (
                <div className="mt-2">
                  {/* The same chip and Next line as the run's own page (#949 point 1). */}
                  <StageBar
                    irId={selectedRun.ir_id}
                    current="paper"
                    paper={verdict ? { verdict, next: nextFromChecks(approval) ?? undefined } : undefined}
                  />
                </div>
              ) : null}
              <div className="mt-1">
                <IdBadge kind="backtest" id={selectedRun.run_id} />
              </div>
              {/* When it decides and fills on paper against the backtest, above Start for any chosen
                  run (ADR 0101, #946); a run without a schedule traded at the open. */}
              <div className="mt-2">
                <DecisionTimelineFor decide={selectedRun.schedule?.decide ?? "before_open"} />
              </div>
              {verdict ? (
                <Learnable topic={DEPLOY_TOPICS.promotion} id="deploy:verdict">
                <p
                  data-testid="deploy-verdict"
                  role="status"
                  className={`mt-3 rounded border px-3 py-2 text-[12px] ${
                    verdict.kind === "can_deploy"
                      ? "border-accent/40 bg-accent-soft text-ink"
                      : verdict.kind === "checking"
                        ? "border-line bg-surface-sunk text-ink-muted"
                        : "border-warn bg-surface-sunk text-ink"
                  }`}
                >
                  {verdict.kind === "gate_failed" && approval ? APPROVAL_LEAD : verdict.text}
                </p>
                </Learnable>
              ) : null}
              {approval ? (
                <ul data-testid="approval-checklist" aria-label="What this run needs for paper" className="mt-2 space-y-1 text-[12px]">
                  {approval.map((check) => (
                    <li key={check.area} data-testid={`approval-${check.area}`} data-met={String(check.passed)} className="flex gap-2">
                      <span aria-hidden="true" className={check.passed ? "text-accent" : "font-semibold text-danger"}>
                        {check.passed ? "✓" : "✕"}
                      </span>
                      <span className={check.passed ? "text-ink-muted" : "text-ink"}>
                        <span className="sr-only">{check.passed ? "Done: " : "Missing: "}</span>
                        {check.message}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : null}
              {canDeploy ? (
                <>
                  <GateMetrics gate={gateQuery.data} />
                  {gateQuery.data?.warnings && gateQuery.data.warnings.length > 0 ? (
                    <ul className="mt-3 space-y-1">
                      {gateQuery.data.warnings.map((w) => (
                        <li key={w} className="rounded border border-warn bg-surface-sunk px-2 py-1 text-[11px] text-ink">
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
              <Learnable topic={DEPLOY_TOPICS.paperLimits} id="deploy:no-real-money">
                <p className="mt-1 text-xs text-muted-foreground">
                  It trades the strategy exactly as this run saved it, on a paper account: no real money.
                </p>
              </Learnable>
              {accountsStatus.kind !== "ready" ? (
                <div className="mt-3">
                  <PanelState size="inline" testId="paper-accounts-state" status={accountsStatus} />
                </div>
              ) : paperAccounts.length === 0 ? (
                <p data-testid="no-paper-account" className="mt-3 rounded border border-warn bg-surface-sunk px-3 py-2 text-[12px] text-ink">
                  There is no paper account on this server. A person must add the account's key file; Studio never
                  asks for keys.
                </p>
              ) : (
                <div className="mt-3 max-w-sm">
                  <label className="mb-1.5 block text-sm font-medium" htmlFor="deploy-paper-account">Paper account</label>
                  <Select value={account?.id} onValueChange={(value) => { setSelectedAccountId(value); setReviewing(false); }}>
                    <SelectTrigger id="deploy-paper-account" className={`h-9 w-full text-sm ${TOUCH}`}><SelectValue /></SelectTrigger>
                    <SelectContent>
                      {paperAccounts.map((item) => (
                        <SelectItem key={item.id} value={item.id}>{item.display_name}</SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
              )}
              {slotsFull ? (
                <div data-testid="deploy-slots" {...slotTarget} className="mt-3 rounded border border-warn bg-surface-sunk px-3 py-2 text-[12px] text-ink">
                  <p>{slotsHeld} of {MAX_RUNNING} paper deployments are running, the most this server runs at once. Stop one to deploy this:</p>
                  <div className="mt-2 flex flex-wrap gap-2">
                    {deployments.filter((d) => d.holds_slot).map((d) => (
                      <Button
                        key={d.deployment_id}
                        type="button"
                        size="sm"
                        variant="outline"
                        className={TOUCH}
                        onClick={() => setSelectedDeploymentId(d.deployment_id)}
                      >
                        Show {(d.ir_id && strategyNames[d.ir_id]) || "deployment"} to stop it
                      </Button>
                    ))}
                  </div>
                </div>
              ) : (
                <p data-testid="deploy-slots" {...slotTarget} className="mt-3 text-[12px] text-ink-muted">
                  {slotsHeld} of {MAX_RUNNING} paper deployments running.
                </p>
              )}
              {reviewing && account && selectedRun ? (
                <div data-testid="deploy-review" role="alertdialog" className="mt-3 rounded border border-accent/40 bg-surface p-3">
                  <h4 className="text-[12px] font-semibold text-ink">Start this on paper?</h4>
                  <dl className="mt-2 grid grid-cols-[max-content_1fr] gap-x-3 gap-y-1 text-[12px]">
                    <dt className="text-ink-muted">Strategy</dt>
                    <dd>{[runStrategyName(selectedRun), runVersion(selectedRun)].filter(Boolean).join(", ")}</dd>
                    <dt className="text-ink-muted">Backtest</dt>
                    <dd>{runTimeLabel(selectedRun.run_timestamp) ? `the run of ${runTimeLabel(selectedRun.run_timestamp)}` : "this run"}</dd>
                    <dt className="text-ink-muted">Account</dt>
                    <dd>{account.display_name}: paper account, no real money</dd>
                    <dt className="text-ink-muted">Trades</dt>
                    <dd>{runTiming(selectedRun.schedule) ?? "at the open"}</dd>
                    <dt className="text-ink-muted">First decision</dt>
                    <dd>The next trading session, after that day's data loads</dd>
                  </dl>
                  <div className="mt-3 flex flex-wrap gap-2">
                    <Button
                      type="button"
                      size="sm"
                      className={TOUCH}
                      disabled={slotsFull || startMutation.isPending}
                      onClick={() => {
                        setStartOutcome(null);
                        startMutation.mutate();
                      }}
                    >
                      {startMutation.isPending ? "Asking…" : "Start on paper"}
                    </Button>
                    <Button type="button" size="sm" variant="ghost" className={TOUCH} onClick={() => setReviewing(false)}>
                      Cancel
                    </Button>
                  </div>
                </div>
              ) : (
                <div className="mt-3">
                  <Button
                    type="button"
                    size="sm"
                    className={TOUCH}
                    disabled={!account || !irId || slotsFull}
                    onClick={() => {
                      setStartOutcome(null);
                      setReviewing(true);
                    }}
                  >
                    Deploy to paper
                  </Button>
                </div>
              )}
              {startOutcome ? (
                <p role="status" data-testid="deploy-outcome" className={`mt-2 text-[12px] ${startOutcome.ok ? "text-accent" : "rounded border border-warn bg-surface-sunk px-3 py-2 text-ink"}`}>
                  {startOutcome.text}
                </p>
              ) : null}
            </Card>
          ) : null}
        </section>

        <section className={cn("flex flex-col border-t border-line pt-4", stackDeployments ? "xl:min-h-0 xl:flex-1" : "lg:min-h-0 lg:flex-1")}>
          <Learnable topic={DEPLOY_TOPICS.runner} id="deploy:monitor">
            <h3 className="text-sm font-semibold text-ink">Paper deployments</h3>
          </Learnable>
          <p className="mt-0.5 text-[11px] text-ink-muted">What the paper runner last said about each deployment, refreshed every 10 seconds while one runs.</p>

          {/* Side by side from tablet width; on a phone the list sits above the status (#869). */}
          <div data-testid="paper-deployments" className={cn("mt-3 flex flex-col gap-0 rounded border border-line bg-surface md:flex-row", stackDeployments ? "lg:flex-col xl:min-h-0 xl:flex-1 xl:flex-row" : "lg:min-h-0 lg:flex-1")}>
            <div className={cn("max-h-[40vh] w-full shrink-0 overflow-y-auto border-b border-line md:max-h-none md:w-72 md:border-b-0 md:border-r", stackDeployments && "lg:max-h-[40vh] lg:w-full lg:border-b lg:border-r-0 xl:max-h-none xl:w-72 xl:border-b-0 xl:border-r")}>
              {deploymentsStatus.kind !== "ready" ? (
                <div className="p-2">
                  <PanelState size="inline" testId="deployments-state" status={deploymentsStatus} />
                </div>
              ) : deployments.length === 0 && readiness.kind === "checking" ? (
                // The sentence depends on the approval check, which the header says is running: hold
                // it until the check answers, so it reads once (designer on 7e58d8fc).
                <div className="px-3 py-8" />
              ) : deployments.length === 0 ? (
                <div data-testid="no-deployments" className="px-3 py-8 text-center text-[11px] text-ink-muted">{readiness.kind === "closed"
                    ? "No paper deployments yet. None can start until a run is approved for paper."
                    : readiness.kind === "open"
                      ? "No paper deployments yet. Choose a finished run and deploy it to paper."
                      : "No paper deployments yet."}</div>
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
            {deployments.length > 0 ? (
            <div className="min-w-0 flex-1 p-3 sm:p-4 lg:overflow-y-auto">
              {selectedDeploymentId ? (
                <DeploymentMonitor
                  deploymentId={selectedDeploymentId}
                  summary={selectedDeployment}
                  name={selectedDeployment?.ir_id ? strategyNames[selectedDeployment.ir_id] : undefined}
                  accounts={accountQuery.data ?? []}
                />
              ) : (
                <p className="text-[12px] text-ink-muted">Select a deployment.</p>
              )}
            </div>
            ) : null}
          </div>
        </section>
      </main>
      </div>
    </div>
  );
}
