/**
 * Version 3 paper deployments (ADR 0100, #883): start, stop and the paper runner's report.
 *
 * Studio and the SigmaRail MCP call the same GraphQL fields (ADR 0029): the request is
 * `sigmarailRequestDeployment` (the MCP's StopSigmaRailDeployment is its stop), and the
 * record is `sigmarailLiveDeployments` / `sigmarailLiveDeployment`. The backend only records
 * a request; the paper runner acts on it and writes `runner_status` and `heartbeat_at`.
 * Paper only: there is no live-account path, and no key ever passes through Studio.
 */
import { getActiveTenantId } from "../lib/tenantRequest";
import { authenticatedFetch } from "./authenticatedFetch";
import { failedResponse } from "./httpErrors";

/** At most this many deployments hold a slot at once on this host (ADR 0100 rule 2). */
export const MAX_RUNNING = 2;

/** Runner statuses that mean the container has ended and won't be restarted. */
const RUNNER_ENDED = new Set(["stopped", "failed"]);

export type DeploymentAction = "start" | "stop" | "stop_and_liquidate";

export type DeploymentAlert = { at?: string | null; kind?: string | null; message: string };
export type SkippedSession = { session: string; reason?: string | null };

export type PaperDeployment = {
  deployment_id: string;
  ir_id: string | null;
  approval_run_id: string | null;
  status: string | null;
  requested_action: DeploymentAction | null;
  requested_at: string | null;
  runner_status: string | null;
  container_name: string | null;
  heartbeat_at: string | null;
  created_at: string | null;
  stopped_at: string | null;
  /** Not served yet (#883): read when the backend sends them. */
  alerts?: DeploymentAlert[] | null;
  skipped_sessions?: SkippedSession[] | null;
};

export type DeploymentRequestResult =
  | { ok: true; deployment: PaperDeployment }
  | { ok: false; code: string; message: string };

export const LIVE_DEPLOYMENTS_QUERY = `query SigmaRailLiveDeployments($tenantId: ID!, $limit: Int) {
  sigmarailLiveDeployments(tenantId: $tenantId, limit: $limit)
}`;

export const LIVE_DEPLOYMENT_QUERY = `query SigmaRailLiveDeployment($tenantId: ID!, $deploymentId: String!) {
  sigmarailLiveDeployment(tenantId: $tenantId, deploymentId: $deploymentId)
}`;

export const REQUEST_DEPLOYMENT_MUTATION = `mutation SigmaRailRequestDeployment(
  $tenantId: ID!, $action: String!, $deploymentId: String, $irId: String,
  $approvalRunId: String, $accountProfileId: String
) {
  sigmarailRequestDeployment(
    tenantId: $tenantId, action: $action, deploymentId: $deploymentId, irId: $irId,
    approvalRunId: $approvalRunId, accountProfileId: $accountProfileId
  )
}`;

type GraphQLResponse = { data?: Record<string, unknown>; errors?: Array<{ message?: string }> };

async function graphql(query: string, variables: Record<string, unknown>, field: string): Promise<unknown> {
  const tenantId = getActiveTenantId();
  if (!tenantId) throw new Error("No active workspace");
  const response = await authenticatedFetch("/api/graphql/", {
    method: "POST",
    headers: { Accept: "application/json", "Content-Type": "application/json" },
    body: JSON.stringify({ query, variables: { tenantId, ...variables } }),
  });
  const payload = (await response.json().catch(() => null)) as GraphQLResponse | null;
  if (!response.ok) throw failedResponse(response, payload);
  if (payload?.errors?.length) {
    throw new Error(payload.errors.map((error) => error.message || "The request failed").join("; "));
  }
  return payload?.data?.[field];
}

export async function fetchPaperDeployments(limit = 50): Promise<PaperDeployment[]> {
  const data = (await graphql(LIVE_DEPLOYMENTS_QUERY, { limit }, "sigmarailLiveDeployments")) as
    | { deployments?: PaperDeployment[] }
    | null;
  return Array.isArray(data?.deployments) ? data.deployments : [];
}

export async function fetchPaperDeployment(deploymentId: string): Promise<PaperDeployment> {
  const data = (await graphql(LIVE_DEPLOYMENT_QUERY, { deploymentId }, "sigmarailLiveDeployment")) as
    | (PaperDeployment & { error?: string; code?: string })
    | null;
  if (!data) throw new Error("The server returned no deployment");
  if (data.code) throw new Error(data.code === "not_found" ? "This deployment wasn't found." : data.error || data.code);
  return data;
}

export async function requestDeployment(request: {
  action: DeploymentAction;
  deploymentId?: string;
  irId?: string;
  approvalRunId?: string;
  accountProfileId?: string;
}): Promise<DeploymentRequestResult> {
  const data = (await graphql(
    REQUEST_DEPLOYMENT_MUTATION,
    {
      action: request.action,
      deploymentId: request.deploymentId ?? null,
      irId: request.irId ?? null,
      approvalRunId: request.approvalRunId ?? null,
      accountProfileId: request.accountProfileId ?? null,
    },
    "sigmarailRequestDeployment",
  )) as { ok?: boolean; code?: string; message?: string; deployment?: PaperDeployment } | null;
  if (data?.ok && data.deployment) return { ok: true, deployment: data.deployment };
  return { ok: false, code: String(data?.code ?? ""), message: String(data?.message ?? "") };
}

/** Whether a deployment holds one of the slots: the backend's own rule (deployments.holds_slot). */
export function holdsSlot(deployment: PaperDeployment): boolean {
  return deployment.requested_action === "start" && !RUNNER_ENDED.has(deployment.runner_status ?? "");
}

/** Whether a deployment's container may be running, so a stop is worth offering. */
export function canStop(deployment: PaperDeployment): boolean {
  return holdsSlot(deployment);
}

/** Each refusal of a request in plain words; never a code, field name or record number. */
const REFUSALS: Record<string, string> = {
  deployment_limit: `At most ${MAX_RUNNING} paper deployments run at once. Stop one first.`,
  account_not_found: "That paper account isn't active in this workspace. Choose another.",
  account_missing: "Choose a paper account first.",
  account_mismatch: "This deployment already trades another account. Deploy the strategy again to use this one.",
  missing_fields: "Choose a finished backtest and a paper account first.",
  not_found: "The strategy, run or deployment wasn't found in this workspace.",
  gate_unavailable: "The deployment check couldn't be read just now. Try again in a minute.",
  job_not_done: "This run hasn't finished, so it can't approve a deployment.",
  ir_mismatch: "This run belongs to a different strategy.",
  approval_run_without_snapshot: "This run has no saved copy of its strategy. Run a new backtest and deploy that run.",
  run_strategy_hash_missing: "This run didn't record which version of the strategy it ran. Run a new backtest and deploy that run.",
  run_snapshot_mismatch: "The strategy this run ran differs from the copy saved with it. Run a new backtest and deploy that run.",
  live_schedule_not_built: "This strategy trades at the close. Paper trading at the close isn't available yet.",
};

export function refusalWords(code: string): string {
  return REFUSALS[code] ?? "The server refused this request. Nothing was changed.";
}

export type RunnerState = { tone: "ok" | "wait" | "warn" | "off"; text: string };

/** What the paper runner last said about a deployment, in plain words. */
export function runnerWords(deployment: PaperDeployment): RunnerState {
  const asked = deployment.requested_action;
  const status = deployment.runner_status;
  if (asked && asked !== "start" && status !== "stopped") {
    return {
      tone: "wait",
      text: asked === "stop_and_liquidate" ? "Stopping and closing its positions…" : "Stopping…",
    };
  }
  switch (status) {
    case "running":
      return { tone: "ok", text: "Running" };
    case "starting":
      return { tone: "wait", text: "Starting" };
    case "waiting_slot":
      return { tone: "wait", text: `Waiting for a free slot: ${MAX_RUNNING} deployments already run on this server.` };
    case "clock_alert":
      return { tone: "warn", text: "Running, but this server's clock is more than 2 seconds off the broker's." };
    case "clock_skew":
      return { tone: "warn", text: "Not started: this server's clock is more than 2 seconds off the broker's. It tries again shortly." };
    case "start_failed":
      return { tone: "warn", text: "Its engine didn't start. The runner tries again." };
    case "failed":
      return { tone: "off", text: "Failed: the runner couldn't start it, or gave up restarting it. Its slot is free." };
    case "stopped":
      return { tone: "off", text: asked === "stop_and_liquidate" ? "Stopped, positions closed" : "Stopped" };
    default:
      if (asked === "start") return { tone: "wait", text: "Waiting for the paper runner to pick it up" };
      return { tone: "off", text: "Not started" };
  }
}
