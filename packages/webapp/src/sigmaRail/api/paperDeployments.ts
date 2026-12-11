/**
 * Version 3 paper deployments (ADR 0100, #883): start, stop and the paper runner's report.
 *
 * Studio and the SigmaRail MCP call the same GraphQL fields (ADR 0029): the request is
 * `sigmarailRequestDeployment` (the MCP's StopSigmaRailDeployment is its stop), and the
 * record is `sigmarailLiveDeployments` / `sigmarailLiveDeployment`. The backend only records
 * a request; the paper runner acts on it and writes `runner_status` and `heartbeat_at`.
 * Paper only: there is no live-account path, and no key ever passes through Studio.
 */
import { fetchRunFacts, type RunFactsUnreadable } from "./runFacts";
import { getActiveTenantId } from "../lib/tenantRequest";
import { authenticatedFetch } from "./authenticatedFetch";
import { failedResponse } from "./httpErrors";
import type { LiveAccountProfile } from "../types";

/** At most this many deployments hold a slot at once on this host (ADR 0100 rule 2). */
export const MAX_RUNNING = 2;

/** Runner statuses that mean the container has ended and won't be restarted. */
/**
 * Ended: the runner no longer runs it. "liquidated" is a finished stop and sell (#896);
 * "partially_liquidated" one the broker refused for some positions (#917 item 1);
 * "liquidation_failed" one that couldn't run at all, so the runner gave up (#942 point 1).
 */
const RUNNER_ENDED = new Set(["stopped", "failed", "liquidated", "partially_liquidated", "liquidation_failed"]);

/** A stop and sell that ended without selling everything: another may be asked for (#917, #942). */
const SALE_RETRYABLE = new Set(["partially_liquidated", "liquidation_failed"]);

export type DeploymentAction = "start" | "stop" | "stop_and_liquidate";

/** The gate's version codes that can change after a start (ADR 0036 rule 2, 0037 rule 2). */
export type VersionCheckCode = "risk_sign_off_withdrawn" | "validator_rejected" | "validator_accept_missing";

const WHAT_CHANGED: Record<VersionCheckCode, string> = {
  risk_sign_off_withdrawn: "Since this deployment started, Risk withdrew its sign-off on this version.",
  validator_rejected: "Since this deployment started, the Validator rejected this version.",
  validator_accept_missing: "This version doesn't have the Validator's accept, which paper now needs.",
};

/** The stage bar's Paper chip, in a few words. */
export const VERSION_CHECK_CHIP: Record<string, string> = {
  risk_sign_off_withdrawn: "sign-off withdrawn",
  validator_rejected: "Validator rejected",
  validator_accept_missing: "no Validator accept",
};

export type VersionCheck = { code: VersionCheckCode; message: string };

const STILL_RUNS = "It keeps running until you stop it. A new start will be refused until this is resolved.";

/**
 * A running deployment whose version now fails the gate (#942, decided): Studio's own sentence for
 * the code, which says what changed, that it keeps running and that a new start will be refused.
 * validator_accept_missing doesn't say "since it started": the deployment may predate the accept
 * rule. A code Studio has no words for shows the gate's served sentence instead.
 */
export function versionCheckWords(check: VersionCheck): string {
  const own = (WHAT_CHANGED as Record<string, string>)[check.code];
  return `${own ?? check.message.trim()} ${STILL_RUNS}`;
}

/**
 * What gets past a failing check, for the stage bar's Next line (Architect, #942). A withdrawn
 * sign-off isn't cleared by a new one: the approval run's sign-off is fixed at admission (ADR 0036),
 * so only a new backtest made after it can go to paper. An override or an accept does clear its code.
 */
const NEXT_FOR_CHECK: Record<VersionCheckCode, string> = {
  risk_sign_off_withdrawn:
    "Stop it on Deploy. To start this version on paper again after you stop it, Risk signs off again and you deploy a new backtest made after that.",
  validator_rejected: "Stop it on Deploy, or the owner overrides the rejection. It keeps running until then.",
  validator_accept_missing: "Stop it on Deploy, or the Validator accepts this version. It keeps running until then.",
};

/** The Next line for a failing check; a code Studio has no words for says the row's sentence. */
export function versionCheckNext(check: VersionCheck): string {
  return (NEXT_FOR_CHECK as Record<string, string>)[check.code] ?? versionCheckWords(check);
}

/**
 * The deployment's failing version check: any served sentence is shown, even for a code Studio has
 * no words of its own for (Architect, #947); a code with neither is left out.
 */
export function failingVersionCheck(deployment: PaperDeployment): VersionCheck | null {
  const check = deployment.version_check;
  if (!check?.code) return null;
  return check.message?.trim() || check.code in WHAT_CHANGED ? check : null;
}

/** The stage bar chip's few words for a failing check. */
export function versionCheckChip(check: VersionCheck): string {
  return VERSION_CHECK_CHIP[check.code] ?? "approval changed";
}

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
  /** On the list and the single deployment: the strategy version it runs. */
  strategy_content_hash?: string | null;
  /** The single deployment only (sigmarailLiveDeployment). */
  configuration?: { account_profile_id?: string | null } | null;
  alerts?: PaperAlert[];
  skipped_sessions?: SkippedSession[];
  /** Whether the backend could read the deployment's monitor folder. */
  paper_record?: "available" | "not_started" | "unavailable";
  /** The engine's report (null: not reported yet, which is unknown, not zero). */
  open_positions?: number | null;
  next_session?: string | null;
  engine_status_at?: string | null;
  /** The runner's clock check: host minus broker, in seconds, signed. */
  clock_skew_seconds?: number | null;
  clock_checked_at?: string | null;
  /**
   * What a new start would now be refused for, from the gate's own version checks, read only
   * (#942 point 2). Set only while the deployment holds a slot; null otherwise.
   */
  version_check?: { code: VersionCheckCode; message: string } | null;
  /** Decided and skipped sessions, newest first; `record` opens through sigmarailPaperSession. */
  sessions?: PaperSessionLine[];
};

/** A session's record is a runFacts request (ADR 0061 rule 4, ADR 0099 rule 6): one reader for runs and paper. */
export type PaperSessionRef = { run: string; from: string; to: string };

export type PaperSessionLine = { session: string; skipped: boolean; reason: string | null; record: PaperSessionRef | null };

/** One order as the engine recorded it (lean_algorithm `_orders`). */
export type PaperOrder = {
  order_id?: number | string;
  symbol: string;
  quantity: number;
  order_type?: string | null;
  status?: string | null;
  fill_price?: number | null;
  fill_quantity?: number | null;
};

/** What Deploy shows of one session: its Universe members and its orders. */
export type PaperSessionRecord = { members: string[]; orders: PaperOrder[]; unreadable: string[] };

/** One alert from the engine or the paper runner, newest first (at most 50). */
export type PaperAlert = {
  at: string | null;
  source: "engine" | "runner" | null;
  kind: string | null;
  message: string | null;
  ticker: string | null;
  session: string | null;
};

export type SkippedSession = { session: string; reason: string | null };

export type DeploymentRequestResult =
  | { ok: true; deployment: PaperDeployment; cancelledSale?: boolean }
  | { ok: false; code: string; message: string };


export const LIVE_DEPLOYMENTS_QUERY = `query SigmaRailLiveDeployments($tenantId: ID!, $limit: Int) {
  sigmarailLiveDeployments(tenantId: $tenantId, limit: $limit)
}`;

export const LIVE_DEPLOYMENT_QUERY = `query SigmaRailLiveDeployment($tenantId: ID!, $deploymentId: String!) {
  sigmarailLiveDeployment(tenantId: $tenantId, deploymentId: $deploymentId)
}`;

export const REQUEST_DEPLOYMENT_MUTATION = `mutation SigmaRailRequestDeployment(
  $tenantId: ID!, $action: String!, $deploymentId: String, $irId: String,
  $approvalRunId: String, $accountProfileId: String, $cancelPendingSale: Boolean
) {
  sigmarailRequestDeployment(
    tenantId: $tenantId, action: $action, deploymentId: $deploymentId, irId: $irId,
    approvalRunId: $approvalRunId, accountProfileId: $accountProfileId, cancelPendingSale: $cancelPendingSale
  )
}`;

type GraphQLResponse = { data?: Record<string, unknown>; errors?: Array<{ message?: string }> };

/** One SigmaRail GraphQL field in the active workspace; shared with the evidence reads (#904). */
export async function sigmarailGraphql(query: string, variables: Record<string, unknown>, field: string): Promise<unknown> {
  return graphql(query, variables, field);
}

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

/** One session's members and orders, through runFacts: the same reader, views and rows as a backtest. */
export async function fetchPaperSession(ref: PaperSessionRef): Promise<PaperSessionRecord> {
  const [universe, execution] = await Promise.all([
    fetchRunFacts({ ...ref, view: "universe" }),
    fetchRunFacts({ ...ref, view: "execution" }),
  ]);
  return {
    members: sessionMembers(universe.rows),
    orders: execution.rows.flatMap((row) => (row.orders as PaperOrder[] | undefined) ?? []),
    // Said, never dropped: a record that can't be trusted would otherwise vanish from the list.
    unreadable: unreadableWords([...(universe.unreadable ?? []), ...(execution.unreadable ?? [])]),
  };
}

/** runFacts' unreadable entries in words, each said once. */
export function unreadableWords(entries: RunFactsUnreadable[]): string[] {
  const words = entries.map((entry) =>
    entry.session ? `The record of ${entry.session} can't be read: ${entry.reason}` : "A line of the session index can't be read",
  );
  return [...new Set(words)];
}

/** The Universe members in runFacts' universe rows, in the record's order. */
export function sessionMembers(rows: Array<Record<string, unknown>>): string[] {
  return rows.flatMap((row) =>
    ((row.traces as Array<{ symbol: string; included?: boolean }> | undefined) ?? []).filter((t) => t.included).map((t) => t.symbol),
  );
}

const ORDER_KIND: Record<string, string> = {
  moo: "at the open",
  moc: "at the close",
  limit_day: "limit, for the day",
  stop_day: "stop, for the day",
  stop_limit_day: "stop-limit, for the day",
  protective_stop: "protective stop",
};

/** An order in words: "Buy 120 AAPL, at the open, filled 120 at 101.25". */
export function orderWords(order: PaperOrder): string {
  const side = order.quantity < 0 ? "Sell" : "Buy";
  const kind = ORDER_KIND[order.order_type ?? ""];
  const filled = order.fill_quantity
    ? `filled ${Math.abs(order.fill_quantity)}${order.fill_price != null ? ` at ${order.fill_price}` : ""}`
    : order.status
      ? String(order.status).replace(/_/g, " ")
      : null;
  return [`${side} ${Math.abs(order.quantity)} ${order.symbol}`, kind, filled].filter(Boolean).join(", ");
}

export async function requestDeployment(request: {
  action: DeploymentAction;
  deploymentId?: string;
  irId?: string;
  approvalRunId?: string;
  accountProfileId?: string;
  /** A start that replaces a pending stop and sell, said in the confirm (#909 finding 3). */
  cancelPendingSale?: boolean;
}): Promise<DeploymentRequestResult> {
  const data = (await graphql(
    REQUEST_DEPLOYMENT_MUTATION,
    {
      action: request.action,
      deploymentId: request.deploymentId ?? null,
      irId: request.irId ?? null,
      approvalRunId: request.approvalRunId ?? null,
      accountProfileId: request.accountProfileId ?? null,
      ...(request.cancelPendingSale ? { cancelPendingSale: true } : {}),
    },
    "sigmarailRequestDeployment",
  )) as { ok?: boolean; code?: string; message?: string; deployment?: PaperDeployment; cancelled_sale?: boolean } | null;
  if (data?.ok && data.deployment) {
    return data.cancelled_sale ? { ok: true, deployment: data.deployment, cancelledSale: true } : { ok: true, deployment: data.deployment };
  }
  return { ok: false, code: String(data?.code ?? ""), message: String(data?.message ?? "") };
}

/** A refusal in words: the server's own sentence (the MCP shows the same, #883 item 12), else ours. */
export function refusalSentence(result: { code: string; message: string }): string {
  return result.message.trim() || refusalWords(result.code);
}

/** Whether a deployment holds one of the slots: the backend's own rule (deployments.holds_slot). */
export function holdsSlot(deployment: PaperDeployment): boolean {
  return deployment.requested_action === "start" && !RUNNER_ENDED.has(deployment.runner_status ?? "");
}

/** Whether a deployment's container may be running, so a stop is worth offering. */
export function canStop(deployment: PaperDeployment): boolean {
  return holdsSlot(deployment);
}

/** Stopped or failed: the runner no longer runs it (ADR 0100). */
export function hasEnded(deployment: PaperDeployment): boolean {
  return RUNNER_ENDED.has(deployment.runner_status ?? "");
}

/**
 * Whether "sell its positions" (stop_and_liquidate) is offered: while it runs, after a plain stop,
 * and once ended, until the runner reports it stopped with no positions (#896 review 1, 7). Not
 * while a liquidation is already asked for: a second one adds nothing.
 */
export function canSell(deployment: PaperDeployment, accounts?: LiveAccountProfile[]): boolean {
  if (!hasPaperAccount(deployment)) return false;
  // The runner sells with the account's keys: an account that isn't an active paper account on this
  // server can't be sold from (#917 review). Without the list, only the named account is checked.
  if (accounts && !hasActivePaperAccount(deployment, accounts)) return false;
  // A sale the broker refused in part can be asked for again; any other asked-for sale is in hand.
  if (deployment.requested_action === "stop_and_liquidate" && !SALE_RETRYABLE.has(deployment.runner_status ?? "")) return false;
  // Only a full sale frees the account (backend 54264317), so even an empty stopped deployment is
  // offered one: there it releases the account (releasesAccount).
  return deployment.runner_status !== "liquidated";
}

/**
 * A stopped deployment that last reported no positions: its "sale" only cancels any orders left and
 * sells anything still held, which frees its paper account for another deployment (54264317).
 */
export function releasesAccount(deployment: PaperDeployment): boolean {
  return !holdsSlot(deployment) && deployment.runner_status === "stopped" && deployment.open_positions === 0;
}

/**
 * Whether the deployment names a paper account. A sale needs one: without it the runner has no
 * keys to sell with (#909 finding 1). Unknown until the single deployment (its configuration) loads.
 */
export function hasActivePaperAccount(deployment: PaperDeployment, accounts: LiveAccountProfile[]): boolean {
  const id = deployment.configuration?.account_profile_id;
  return Boolean(id && accounts.some((a) => a.id === id && a.environment === "paper" && a.active));
}

export function hasPaperAccount(deployment: PaperDeployment): boolean {
  return Boolean(deployment.configuration?.account_profile_id);
}

/** A stop and sell is asked for and the runner hasn't finished it; a start replaces it (#909 finding 3). */
export function salePending(deployment: PaperDeployment): boolean {
  return (
    deployment.requested_action === "stop_and_liquidate" &&
    deployment.runner_status !== "liquidated" &&
    !SALE_RETRYABLE.has(deployment.runner_status ?? "")
  );
}

/** A stopped or failed deployment can be started again; it takes a slot like a new one. */
export function canRestart(deployment: PaperDeployment): boolean {
  return hasEnded(deployment);
}

/** Each refusal of a request in plain words; never a code, field name or record number. */
/**
 * The approval refusals (ADR 0036, 0037), in the backend's words (deployments.REFUSAL_WORDS), so the
 * gate's verdict says what a refused request says.
 */
export const NOT_APPROVED_WORDS: Record<string, string> = {
  // Since #904, not_promoted means only that the sign-off records couldn't be read: a check that
  // failed, not a run that failed it. Studio says it couldn't check (#923 review).
  not_promoted: "Not approved for paper: this run's sign-off records couldn't be read. Try again in a minute.",
  risk_sign_off_missing:
    "Not approved for paper: this run wasn't made under a Risk sign-off on its version. Once Risk signs off, run a new backtest of it.",
  risk_sign_off_withdrawn: "Not approved for paper: Risk withdrew its sign-off on this run's limits.",
  validator_rejected: "Not approved for paper: the Validator rejected this version of the strategy. Only the owner's override lets it through.",
  validator_accept_missing: "Not approved for paper yet: the Validator hasn't accepted this version of the strategy.",
  costs_not_stated: "Not approved for paper yet: this run's trading costs haven't been stated.",
};

const REFUSALS: Record<string, string> = {
  deployment_limit: `At most ${MAX_RUNNING} paper deployments run at once. Stop one first.`,
  account_not_found: "That paper account isn't active on this server. A person must add the account's key file; Studio never asks for keys.",
  account_missing: "There is no paper account on this server. A person must add the account's key file; Studio never asks for keys.",
  account_in_use:
    "Another paper deployment still holds this paper account: it is running, or it hasn't sold everything there. One deployment uses an account until it has sold everything.",
  account_mismatch: "This deployment already trades another account. Deploy the strategy again to use this one.",
  missing_fields: "Choose a finished backtest and a paper account first.",
  not_found: "The strategy, run or deployment wasn't found in this workspace.",
  not_allowed: "Only someone with access to this deployment's strategy can sell its positions or start it. Anyone in the workspace can stop it.",
  gate_unavailable: "The deployment check couldn't be read just now. Try again in a minute.",
  job_not_done: "This run hasn't finished, so it can't approve a deployment.",
  ir_mismatch: "This run belongs to a different strategy.",
  approval_run_without_snapshot: "This run has no saved copy of its strategy. Run a new backtest and deploy that run.",
  run_strategy_hash_missing: "This run didn't record which version of the strategy it ran. Run a new backtest and deploy that run.",
  run_snapshot_mismatch: "The strategy this run ran differs from the copy saved with it. Run a new backtest and deploy that run.",
  live_schedule_not_built: "This strategy trades at the close. Paper trading at the close isn't available yet.",
  nothing_to_sell: "This deployment has never had a paper account, so it has nothing to sell.",
  already_sold: "This deployment's positions were already sold. Nothing was changed.",
  sale_pending: "This deployment is still selling its positions. Starting it again cancels the sale; confirm that to go ahead.",
  ...NOT_APPROVED_WORDS,
};

export function refusalWords(code: string): string {
  return REFUSALS[code] ?? "The server refused this request. Nothing was changed.";
}

export type RunnerState = { tone: "ok" | "wait" | "warn" | "off"; text: string };

/** The runner reports every minute; this long without a word means it isn't reporting. */
export const STALE_AFTER_MS = 5 * 60_000;

function parseTime(value: string | null | undefined): Date | null {
  if (!value) return null;
  const time = new Date(value);
  return Number.isNaN(time.getTime()) ? null : time;
}

/** "14:05" in the viewer's time zone. */
export function clockTime(value: string | null | undefined): string | null {
  const time = parseTime(value);
  if (!time) return null;
  return `${String(time.getHours()).padStart(2, "0")}:${String(time.getMinutes()).padStart(2, "0")}`;
}

/** "just now", "4 min ago", "2 h ago", "3 days ago". */
export function ageWords(value: string | null | undefined, now: Date = new Date()): string | null {
  const time = parseTime(value);
  if (!time) return null;
  const minutes = Math.floor((now.getTime() - time.getTime()) / 60_000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  if (minutes < 48 * 60) return `${Math.floor(minutes / 60)} h ago`;
  return `${Math.floor(minutes / (24 * 60))} days ago`;
}

/** How far off the clock is, from the runner's last check ("1.3 seconds"), or null if unknown. */
export function clockSkew(deployment: PaperDeployment): string | null {
  const skew = deployment.clock_skew_seconds;
  return skew == null ? null : `${Math.abs(skew).toFixed(1)} seconds`;
}

/** What the paper runner last said about a deployment, in plain words (#883 Done when 4, 6, 7). */
export function runnerWords(deployment: PaperDeployment, now: Date = new Date()): RunnerState {
  const asked = deployment.requested_action;
  const status = deployment.runner_status;
  const heard = parseTime(deployment.heartbeat_at);
  const requested = parseTime(deployment.requested_at);
  // A report from before the latest request is about the earlier request.
  const answered = Boolean(status) && Boolean(heard) && (!requested || heard!.getTime() >= requested.getTime());
  if (status === "liquidated" && answered) {
    const at = clockTime(deployment.heartbeat_at);
    return { tone: "off", text: at ? `Stopped and sold everything at ${at}` : "Stopped and sold everything" };
  }
  if (status === "partially_liquidated" && answered) {
    const at = clockTime(deployment.heartbeat_at);
    return { tone: "warn", text: `Stopped${at ? ` at ${at}` : ""}; some positions weren't sold. Sell can be asked for again.` };
  }
  if (status === "liquidation_failed" && answered) {
    return {
      tone: "warn",
      text: "Stopped; the sale couldn't run and nothing was sold. The account still holds its positions: fix what its alert says (often the account's keys), then stop and sell again.",
    };
  }
  if (asked && asked !== "start") {
    // A stop and sell shows "stopped" until the broker takes the sale; "liquidated" says it did.
    if (status === "stopped" && answered && asked === "stop_and_liquidate") {
      return { tone: "wait", text: "Stopped; selling everything" };
    }
    if (status === "stopped" && answered) {
      const at = clockTime(deployment.heartbeat_at);
      return { tone: "off", text: at ? `Stopped at ${at}` : "Stopped" };
    }
    return { tone: "wait", text: asked === "stop_and_liquidate" ? "Stopping and selling everything" : "Stopping" };
  }
  if (asked === "start" && !answered) {
    const since = requested && now.getTime() - requested.getTime() > STALE_AFTER_MS ? clockTime(deployment.requested_at) : null;
    return {
      tone: since ? "warn" : "wait",
      text: since ? `Requested at ${since}; no word from the runner since` : "Requested, waiting for the runner",
    };
  }
  if (holdsSlot(deployment) && heard && now.getTime() - heard.getTime() > STALE_AFTER_MS) {
    return { tone: "warn", text: `No word from the runner since ${clockTime(deployment.heartbeat_at)}` };
  }
  switch (status) {
    case "running":
      return { tone: "ok", text: "Running" };
    case "starting":
      return { tone: "wait", text: "Starting" };
    case "waiting_slot":
      return { tone: "wait", text: `Waiting for a free slot: ${MAX_RUNNING} deployments already run on this server` };
    case "clock_alert": {
      const skew = clockSkew(deployment);
      return { tone: "warn", text: `Running, but this server's clock is ${skew ? `${skew}` : "more than 2 seconds"} off the broker's` };
    }
    case "clock_skew": {
      const skew = clockSkew(deployment);
      return {
        tone: "warn",
        text: `Refused for now: this server's clock is ${skew ? `${skew}` : "more than 2 seconds"} off the broker's. The runner tries again each minute.`,
      };
    }
    case "start_failed":
      return { tone: "warn", text: "Restarting: its engine didn't start, and the runner tries again" };
    case "failed":
      return { tone: "off", text: "Refused: the runner couldn't start it, or gave up restarting it. See its alerts." };
    case "stopped":
      return { tone: "off", text: "Stopped" };
    default:
      return { tone: "off", text: "Not started" };
  }
}

/** A skipped session's reason in plain words: the runtime writes file names and paths. */
export function skipReasonWords(reason: string | null | undefined): string {
  const text = reason ?? "";
  if (/data not loaded/.test(text)) return "that day's market data hadn't loaded";
  if (/has \d+ lines for/.test(text)) return "that day's data file was listed twice";
  if (/missing|has no line/.test(text)) return "that day's members file was missing";
  if (/sha256|hash/i.test(text)) return "that day's members file didn't match its checksum";
  return text ? "that day's members file couldn't be used" : "no reason was recorded";
}

export type AlertWords = {
  /** What happened, in a sentence. */
  what: string;
  /** What the strategy or the runner did about it. */
  did: string;
  /** Whether a person needs to act. */
  act: boolean;
};

function shortDate(session: string | null | undefined): string | null {
  return session && /^\d{4}-\d{2}-\d{2}$/.test(session) ? session.slice(5) : null;
}

/** One alert in plain words (#883 Done when 8). Each kind the engine and runner write has its own. */
export function alertWords(alert: PaperAlert): AlertWords {
  const on = shortDate(alert.session);
  const ticker = alert.ticker ? `${alert.ticker}: ` : "";
  const message = alert.message ?? "";
  switch (alert.kind) {
    case "session_skipped": {
      const reason = /skipped, (.*?)(; not tried again today.*)?$/.exec(message)?.[1];
      return {
        what: `Skipped ${on ?? "a session"}: ${skipReasonWords(reason ?? message)}`,
        did: "No new orders that session; resting orders and stops kept.",
        act: false,
      };
    }
    case "correction":
      return {
        what: "A data correction: a table was loaded again after a day's members file was written",
        did: "The strategy keeps the file it decided on; a correction needs a new deployment.",
        act: true,
      };
    case "clock":
      return {
        what: /can't be read/.test(message)
          ? "The broker's clock couldn't be read"
          : "This server's clock was more than 2 seconds off the broker's",
        did: "The runner won't start it until the clocks agree; a running deployment keeps running.",
        act: true,
      };
    case "protection":
      return {
        what: `${ticker}a protective stop couldn't be placed or kept as planned`,
        did: "The engine kept the position protected where it could and recorded what happened.",
        act: true,
      };
    case "halt":
      return {
        what: `${ticker}the engine found something it couldn't reconcile with the broker`,
        did: "It stopped rather than guess. Resting orders and stops at the broker stay.",
        act: true,
      };
    case "order":
      return {
        what: `${ticker}an open order at the broker isn't one of this deployment's`,
        did: "The engine left it alone.",
        act: true,
      };
    case "setup_failed":
      return {
        what: "The runner couldn't set it up: its paper account's key file or its saved strategy couldn't be used",
        did: "It wasn't started and its slot is free.",
        act: true,
      };
    case "start_failed":
      return { what: "Its engine didn't start", did: "The runner tries again, a few times a day.", act: false };
    case "liquidated":
      return {
        what: "The stop and sell is done",
        did: "The broker canceled the account's open orders and closed every position. The deployment has ended.",
        act: false,
      };
    case "partially_liquidated": {
      const held = /still held: (.*?)\. Ask for another/.exec(message)?.[1];
      return {
        what: `The stop and sell finished only in part${held ? `: still held ${held}` : ""}`,
        did: "The broker canceled the open orders and sold the rest. Ask for another stop and sell to try again.",
        act: true,
      };
    }
    case "liquidation_failed":
      return {
        what: "The stop and sell couldn't run, so nothing was sold",
        did: `The runner stopped trying. The paper account still holds its positions and open orders, and stays with this deployment until it sells everything.${message ? ` The runner said: ${message}` : ""}`,
        act: true,
      };
    case "liquidate_failed":
      return {
        what: "The broker refused the sale",
        did: `The runner tries again after a wait and gives up if it keeps failing; the deployment shows Stopped until then.${message ? ` The broker's answer: ${message}` : ""}`,
        act: true,
      };
    case "gave_up":
      return {
        what: "It stopped or failed to start too many times today",
        did: "The runner gave up on it and freed its slot.",
        act: true,
      };
    case "capture_failed":
      return {
        what: "The day's members file couldn't be written yet",
        did: "The runner tries again each minute; until it's written, the next session waits for it.",
        act: false,
      };
    case "session_record":
      return {
        what: `${on ? `${on}: ` : ""}a session's record was found incomplete after a restart`,
        did: "What was already sent stands and isn't sent again.",
        act: false,
      };
    case "capture_gap": {
      const days = /no capture file for (.*?): /.exec(message)?.[1];
      return {
        what: `${days ? `No members file for ${days}` : "A session's members file is missing"}, and it can't be written now because the files after it are already written`,
        did: "Those sessions are missing from the deployment's record. Trading went on.",
        act: true,
      };
    }
    case "capture_repaired":
      return {
        what: "The members record ended in a half-written line, left by a crash",
        did: "That line isn't a record; the runner cuts it the next time it writes. Nothing is lost.",
        act: false,
      };
    case "request_changed":
      return /the sale stands/.test(message)
        ? {
            what: "A new request arrived while the stop and sell was going through",
            did: "The sale stands. The new request is carried out next.",
            act: false,
          }
        : {
            what: "A new request arrived while the runner was carrying out the last one",
            did: "The new request is carried out next.",
            act: false,
          };
    case "split_history":
      return {
        what: `${ticker}the split history couldn't be read`,
        did: "The engine keeps the shares it holds as recorded.",
        act: true,
      };
    default:
      return {
        what: `${ticker}the ${alert.source === "runner" ? "paper runner" : "engine"} raised an alert`,
        did: "Its full text is kept in the deployment's record.",
        act: true,
      };
  }
}
