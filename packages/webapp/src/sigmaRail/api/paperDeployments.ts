/**
 * Version 3 paper deployments (ADR 0100, #883): start, stop and the paper runner's report.
 *
 * Studio and the SigmaRail MCP call the same GraphQL fields (ADR 0029): the request is
 * `sigmarailRequestDeployment` (the MCP's StopSigmaRailDeployment is its stop), and the
 * record is `sigmarailLiveDeployments` / `sigmarailLiveDeployment`. The backend only records
 * a request; the paper runner acts on it and writes `runner_status` and `heartbeat_at`.
 * Paper only: there is no live-account path, and no key ever passes through Studio.
 */
import { plainCode } from "../lib/servedTitle";
import { fetchRunFacts, type RunFactsUnreadable } from "./runFacts";
import { getActiveTenantId } from "../lib/tenantRequest";
import { authenticatedFetch } from "./authenticatedFetch";
import { failedResponse, REFUSAL_FALLBACK } from "./httpErrors";
import { engineWasDown, firstStartedAfter, saleWasWaiting, skipReasonWords, startedTooLate, stoppedWhileDeciding } from "../lib/skipReasonWords";
import { formatDate, formatMoney, formatNumber } from "../lib/format";
import { isPrivate, ownMoney, ownShares, ownText } from "../lib/privacy";

/** At most this many deployments hold a slot at once on this host (ADR 0100 rule 2). */
export const MAX_RUNNING = 2;

export type DeploymentAction = "start" | "stop" | "stop_and_liquidate";

/** The gate's version codes that can change after a start (ADR 0036 rule 2, 0037 rule 2). */
export type VersionCheckCode = "validator_rejected" | "validator_accept_missing";

const WHAT_CHANGED: Record<VersionCheckCode, string> = {
  validator_rejected: "Since this deployment started, the Validator review rejected this version.",
  validator_accept_missing: "This version has no accepted Validator review, which paper now needs.",
};

/** The stage bar's Paper chip, in a few words. */
export const VERSION_CHECK_CHIP: Record<string, string> = {
  validator_rejected: "rejected in Validator review",
  validator_accept_missing: "no Validator review",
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
 * What gets past a failing check, for the stage bar's Next line (Architect, #942). An
 * override or an accept clears its code. A withdrawn Risk sign-off isn't a failing check: paper
 * doesn't need one (ADR 0149).
 */
const NEXT_FOR_CHECK: Record<VersionCheckCode, string> = {
  validator_rejected: "Stop it on Deploy, or have the workspace's owner override the rejection. It keeps running until you stop it.",
  validator_accept_missing: "Stop it on Deploy, or have this version accepted in a Validator review. It keeps running until you stop it.",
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
  /** The saved strategy's title; null or absent when it has none or the person may not use it. */
  strategy_title?: string | null;
  approval_run_id: string | null;
  status: string | null;
  requested_action: DeploymentAction | null;
  requested_at: string | null;
  runner_status: string | null;
  container_name: string | null;
  heartbeat_at: string | null;
  created_at: string | null;
  stopped_at: string | null;
  /**
   * The deployment's states, served from the checks its requests run (ADR 0103 rule 2), for the
   * signed-in person: Studio keeps no copy of the runner's statuses or of the rules on them.
   * holds_account is about a paper account at a broker, which a simulated account isn't; can_start
   * and can_sell are the request's own checks, apart from the promotion gate.
   */
  holds_slot: boolean;
  /** The runner reported an ended status: it runs no engine for this deployment (ADR 0103 amendment). */
  ended: boolean;
  holds_account: boolean;
  sale_pending: boolean;
  can_start: boolean;
  can_sell: boolean;
  /** Why can_sell is false, with the sentence Studio shows as served; null while can_sell is true. */
  sell_refused: { code: string; message: string } | null;
  /** On the list and the single deployment: the strategy version it runs. */
  strategy_content_hash?: string | null;
  /** When that version was first saved, UTC ISO 8601; null when no save is on record (ADR 0026 rule 7). */
  strategy_content_saved_at?: string | null;
  /**
   * What the person who started it stated for its simulated account (ADR 0150 rule 2), never what it
   * holds today; null when not on record.
   */
  starting_cash: number | null;
  account_type: string | null;
  /** The single deployment only (sigmarailLiveDeployment). */
  alerts?: PaperAlert[];
  skipped_sessions?: SkippedSession[];
  /** Whether the backend could read the deployment's monitor folder. */
  paper_record?: "available" | "not_started" | "unavailable";
  /** The engine's report (null: not reported yet, which is unknown, not zero). */
  open_positions?: number | null;
  next_session?: string | null;
  engine_status_at?: string | null;
  /** The runner's clock check: host minus time server, in seconds, signed; null when it couldn't be read. */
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
  $approvalRunId: String, $startingCash: String, $accountType: String, $cancelPendingSale: Boolean
) {
  sigmarailRequestDeployment(
    tenantId: $tenantId, action: $action, deploymentId: $deploymentId, irId: $irId,
    approvalRunId: $approvalRunId, startingCash: $startingCash, accountType: $accountType,
    cancelPendingSale: $cancelPendingSale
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
    entry.session ? `The record of ${sessionDay(entry.session)} can't be read: ${entry.reason}` : "A line of the session index can't be read",
  );
  return [...new Set(words)];
}

/** The Universe members in runFacts' universe rows, in the record's order. */
export function sessionMembers(rows: Array<Record<string, unknown>>): string[] {
  return rows.flatMap((row) =>
    ((row.traces as Array<{ symbol: string; included?: boolean }> | undefined) ?? []).filter((t) => t.included).map((t) => t.symbol),
  );
}

/** A failed sale under Private, in place of the broker's own words. */
export const SALE_FAILED_PRIVATE = "The sale failed. The reason is hidden while Private is on.";

const ORDER_KIND: Record<string, string> = {
  moo: "at the open",
  moc: "at the close",
  limit_day: "limit, for the day",
  stop_day: "stop, for the day",
  stop_limit_day: "stop-limit, for the day",
  protective_stop: "protective stop",
};

/**
 * An order in words: "Buy 120 AAPL, at the open, filled 120 at $101.25". Under Private the sentence
 * has no size at all, "Buy AAPL, at the open, filled at $101.25"; a market price is not the person's own.
 */
export function orderWords(order: PaperOrder): string {
  const side = order.quantity < 0 ? "Sell" : "Buy";
  const kind = ORDER_KIND[order.order_type ?? ""];
  const size = (shares: number) => (isPrivate() ? "" : ` ${formatNumber(Math.abs(shares))}`);
  const filled = order.fill_quantity
    ? `filled${size(order.fill_quantity)}${order.fill_price != null ? ` at ${formatMoney(order.fill_price, { digits: 2 })}` : ""}`
    : order.status === "pending"
      ? "placed" // the record is written at the decision, before anything can fill
      : order.status
        ? plainCode(String(order.status))
        : null;
  return [`${side}${size(order.quantity)} ${order.symbol}`, kind, filled].filter(Boolean).join(", ");
}

export async function requestDeployment(request: {
  action: DeploymentAction;
  deploymentId?: string;
  irId?: string;
  approvalRunId?: string;
  /** A first start states both; the backend judges them, and nothing fills either in (ADR 0150 rule 2). */
  startingCash?: string;
  accountType?: string;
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
      startingCash: request.startingCash ?? null,
      accountType: request.accountType ?? null,
      ...(request.cancelPendingSale ? { cancelPendingSale: true } : {}),
    },
    "sigmarailRequestDeployment",
  )) as { ok?: boolean; code?: string; message?: string; deployment?: PaperDeployment; cancelled_sale?: boolean } | null;
  if (data?.ok && data.deployment) {
    return data.cancelled_sale ? { ok: true, deployment: data.deployment, cancelledSale: true } : { ok: true, deployment: data.deployment };
  }
  return { ok: false, code: String(data?.code ?? ""), message: String(data?.message ?? "") };
}

/** A refusal in words: the server's own sentence (the MCP shows the same, #883 item 12). */
export function refusalSentence(result: { message: string }): string {
  return result.message.trim() || REFUSAL_FALLBACK;
}

/** Whether the runner has reported since the latest request: an older report is about an earlier one. */
function runnerAnswered(deployment: PaperDeployment): boolean {
  const heard = parseTime(deployment.heartbeat_at);
  const requested = parseTime(deployment.requested_at);
  return Boolean(deployment.runner_status) && heard !== null && (!requested || heard.getTime() >= requested.getTime());
}

/**
 * An ended deployment that a start would be admitted for: it takes a slot like a new one. Not while
 * a stop is still being carried out (PR #970 review 1).
 */
export function canRestart(deployment: PaperDeployment): boolean {
  return deployment.ended && deployment.can_start;
}

/** The account types a person can choose, in the backend's values and the agreed words (#1576). */
export const ACCOUNT_TYPES = [
  { value: "cash", label: "Cash" },
  { value: "margin", label: "Margin" },
] as const;

const NOT_RECORDED = "Not recorded";

/**
 * The stated starting cash in US dollars: whole dollars unless it has cents. `typed` is the amount
 * in the form a person is filling in: Private leaves it readable, because they are confirming it.
 */
export function startingCashWords(cash: number | string | null | undefined, typed = false): string {
  if (cash == null || cash === "") return NOT_RECORDED;
  const amount = Number(cash);
  // What isn't a number is shown as entered: the backend says what is wrong with it.
  if (!Number.isFinite(amount)) return String(cash);
  const options = { digits: Number.isInteger(amount) ? 0 : 2 };
  return typed ? formatMoney(amount, options) : ownMoney(amount, options);
}

export function accountTypeWords(type: string | null | undefined): string {
  const known = ACCOUNT_TYPES.find((item) => item.value === type);
  return known ? `${known.label}, no real money` : NOT_RECORDED;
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
  if (skew == null) return null;
  // Rounded up, as the runner's alert is, so a refused clock never reads as within the limit.
  const off = formatNumber(Math.ceil(Math.round(Math.abs(skew) * 1000) / 10) / 100, { digits: 2 });
  return `${off} ${off === "1.00" ? "second" : "seconds"}`;
}

/**
 * A pending sale that failed (the broker refused it, or the keys or network failed), which the runner tries again after a wait: the deployment
 * stays "stopped", and the runner's liquidate_failed alert since the request says so (#958 point
 * 1). Read by the alert's kind, never its text. Only the single deployment carries alerts.
 */
export function saleRetryWaiting(deployment: PaperDeployment): boolean {
  if (!deployment.sale_pending) return false;
  const requested = parseTime(deployment.requested_at);
  return (deployment.alerts ?? []).some((alert) => {
    if (alert.source !== "runner" || alert.kind !== "liquidate_failed") return false;
    const at = parseTime(alert.at);
    return !requested || (at !== null && at.getTime() >= requested.getTime());
  });
}

/** What the paper runner last said about a deployment, in plain words (#883 Done when 4, 6, 7). */
export function runnerWords(deployment: PaperDeployment, now: Date = new Date()): RunnerState {
  const asked = deployment.requested_action;
  const status = deployment.runner_status;
  const heard = parseTime(deployment.heartbeat_at);
  const requested = parseTime(deployment.requested_at);
  const answered = runnerAnswered(deployment);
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
      text: "Stopped, but the sale failed and nothing was sold. Its alert says what to do.",
    };
  }
  // The broker may have taken the sale, so this claims neither (#1578).
  if (status === "liquidation_unknown" && answered) {
    return { tone: "warn", text: "Stopped, but the sale isn't confirmed. Its alert says what to check first." };
  }
  if (asked && asked !== "start") {
    // A stop and sell shows "stopped" until the broker takes the sale; "liquidated" says it did.
    if (status === "stopped" && answered && asked === "stop_and_liquidate") {
      return saleRetryWaiting(deployment)
        ? { tone: "warn", text: "Stopped; the sale isn't confirmed, and the runner will try it again" }
        : { tone: "wait", text: "Stopped; selling everything" };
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
  if (deployment.holds_slot && heard && now.getTime() - heard.getTime() > STALE_AFTER_MS) {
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
      return { tone: "warn", text: `Running, but this server's clock ${skew ? `is ${skew} off the correct time` : "couldn't be checked, or is more than 2 seconds off"}` };
    }
    case "clock_skew": {
      const skew = clockSkew(deployment);
      return {
        tone: "warn",
        text: `Waiting to start: this server's clock ${skew ? `is ${skew} off the correct time` : "couldn't be checked, or is more than 2 seconds off"}. The runner tries again each minute.`,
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

export type AlertWords = {
  /** What happened, in a sentence. */
  what: string;
  /** What the strategy or the runner did about it. */
  did: string;
  /** Whether a person needs to act. */
  act: boolean;
};

/** A session's day as the page writes dates ("11 Dec 2026"); anything else is kept as it is. */
export function sessionDay(session: string): string {
  return /^\d{4}-\d{2}-\d{2}$/.test(session) ? formatDate(session) : session;
}

function shortDate(session: string | null | undefined): string | null {
  return session && /^\d{4}-\d{2}-\d{2}$/.test(session) ? formatDate(session) : null;
}

/** A share count the engine wrote, e.g. "5 shares": with Private on, the number is left out. */
function sharesSaid(count: string): string {
  return isPrivate() ? "a hidden number of shares" : count;
}

/** The side and size an engine's message gives for an order, e.g. " to sell 5 shares" (#1580). */
function orderIn(message: string): { order: string; sale: boolean } {
  const found = /the order to (buy|sell) (\d+ shares?) for /.exec(message);
  return { order: found ? ` to ${found[1]} ${sharesSaid(found[2])}` : "", sale: found?.[1] === "sell" };
}

/** What a skipped session's alert says of why, without the runner's words around it. */
const alertSkipReason = (message: string) => /skipped, (.*?)(; not tried again today.*)?$/.exec(message)?.[1] ?? message;

/**
 * Why a session was skipped, as recorded. Its alert is read first: the engine writes one reason on
 * the session for every missed decision, and only the alert says the deployment had just started.
 */
export function skipReasonOf(session: string, recorded: string | null | undefined, alerts: PaperAlert[] | null | undefined): string | null | undefined {
  const alert = (alerts ?? []).find((one) => one.kind === "session_skipped" && one.session === session && (one.message ?? "").trim());
  return alert ? alertSkipReason(alert.message ?? "") : recorded;
}

/** A skipped session in one sentence; its alert and its line in the sessions list both say this. */
export function skippedWords(day: string | null | undefined, reason: string | null | undefined): string {
  return `${day ? `${day} was` : "A session was"} skipped: ${ownText(skipReasonWords(reason, "paper"))}.`;
}

/** One alert in plain words (#883 Done when 8). Each kind the engine and runner write has its own. */
export function alertWords(alert: PaperAlert): AlertWords {
  // With Private on, each sentence leaves out the person's amounts and share counts where it is
  // built, because only there is it known which number is whose. A stock's price is public and stays.

  const on = shortDate(alert.session);
  const ticker = alert.ticker ? `${alert.ticker}: ` : "";
  const message = alert.message ?? "";
  const day = on ?? "a session";
  const notHeld = /You don't need to do anything\.$/.test(message);
  switch (alert.kind) {
    case "session_skipped": {
      const late = startedTooLate(message);
      const down = engineWasDown(message);
      const startedAfter = firstStartedAfter(message);
      const unfinished = stoppedWhileDeciding(message);
      const selling = saleWasWaiting(message);
      return {
        what: skippedWords(on, alertSkipReason(message)),
        did: selling
          ? "No new orders were placed for that session. Another alert says when the stop and sell ends and what it sold."
          : startedAfter
          ? "No orders were placed. The strategy makes its first decision before the next session."
          : unfinished
          ? "An unfinished decision isn't made again. No new orders that session. The cash and positions are kept. Protective stops work again now, but none could sell while the engine wasn't running. If someone pressed Stop at that time, you don't need to do anything. If not, tell whoever runs the server, because the next decision may stop the same way."
          : down
          ? "No new orders that session. The cash and positions are kept. Protective stops work again now, but none could sell while the engine wasn't running. If you didn't stop it, check whether the server was off, asleep or paused that morning, or its disk was full. If you don't run the server, tell whoever does."
          : late
          ? "No new orders that session; protective stops kept. If the engine wasn't running after the open, a stop price reached in that time may have been missed. Check whether the server was asleep, paused or overloaded that morning. If you don't run the server, tell whoever does."
          : "No new orders that session; protective stops kept.",
        act: down || late || unfinished,
      };
    }
    case "correction":
      return {
        what: "A data correction: a table was loaded again after a day's members file was written",
        did: "The strategy keeps the file it decided on; a correction needs a new deployment.",
        act: true,
      };
    case "clock":
      // An alert has no code to tell the two apart, so its sentence does: runnerAlerts.fixture.json
      // holds both, and the runner's own tests read it too.
      return /couldn't be checked/.test(message)
        ? {
            what: "This server's clock couldn't be checked",
            did: "No deployment starts until the check passes; one already running keeps running. The runner checks again each minute.",
            act: true,
          }
        : {
            what: "This server's clock was more than 2 seconds off the correct time",
            did: "No deployment starts until the clock is corrected; one already running keeps running. Tell whoever runs the server.",
            act: true,
          };
    case "held_unknown":
      return {
        what: "The strategy can't make new decisions: the runner can't tell which stocks its account holds",
        did: "It skips each session, but any protective stops it has keep working. Leaving it running doesn't fix this; stopping it sells nothing.",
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
    case "price_source":
      return {
        what: "Live prices stopped arriving for some or all of this strategy's stocks",
        did: "Until they come back, orders and protective stops for those stocks can't fill, and a stop price reached in the meantime can be missed. SigmaRail keeps asking each minute. Check that the server is online, that the price provider has no outage, and that the key for market prices still works. If you don't run the server, tell whoever does.",
        act: true,
      };
    case "never_filled":
      return {
        what: `${ticker}an order at the open${on ? ` on ${on}` : ""} was never filled`,
        did: "No live price came for it that session, so it expired at the close. If it was a sale, the shares are still held, and a protective stop cancelled or reduced for it is placed again. The strategy's next decision decides whether to place a new order.",
        act: false,
      };
    case "never_filled_failing":
      return {
        what: `${ticker}an order at the open${on ? ` on ${on}` : ""} was never filled`,
        did: "No live price came for it that session, and the price source was failing for at least part of it, so it expired at the close. If it was a sale, the shares are still held, and a protective stop cancelled or reduced for it is placed again. The strategy's next decision decides whether to place a new order. Check that live prices are working before the next session.",
        act: true,
      };
    case "restarted":
      return {
        what: "The engine stopped unexpectedly",
        did: "The runner starts it again from the saved account. Nothing fills until it is running, so its stops don't sell either. An open order whose time passes expires. If this keeps happening, tell whoever runs the server.",
        act: false,
      };
    case "account_unusable":
      return {
        what: "It wasn't started, because its saved account can't be used",
        did: "SigmaRail doesn't start it as an empty account, and nothing was sold. Nothing fills and its stops don't sell. Ask whoever runs the server to restore the file, then start the deployment again. If it can't be restored, start a new deployment, with its own starting cash and no positions.",
        act: true,
      };
    case "expired_while_down": {
      const { order, sale } = orderIn(message);
      return {
        what: `${ticker}the order${order}${on ? ` for ${on}` : ""} expired`,
        did: `Its time passed while the engine wasn't running, and it won't be filled later.${sale ? " The shares it didn't sell are still held." : ""} The strategy's next decision decides whether to place a new one.`,
        act: false,
      };
    }
    case "not_placed_again": {
      const stop = /a protective stop had sold (\d+ shares?) before a restart.* for the other (\d+)\./.exec(message);
      if (stop) {
        return {
          what: `${ticker}a protective stop couldn't be placed again after a restart`,
          did: `It had sold ${sharesSaid(stop[1])}. SigmaRail places a new stop for ${isPrivate() ? "the rest" : `the other ${stop[2]}`}, usually within a minute, and the new stop can sell in the same session. If it can't be placed either, another alert says what happened.`,
          act: false,
        };
      }
      const { order, sale } = orderIn(message);
      return {
        what: `${ticker}the order${order}${on ? ` for ${on}` : ""} couldn't be placed again after a restart`,
        did: `It won't be filled.${sale ? " The shares are still held." : ""} The strategy's next decision decides whether to place a new one. Tell whoever runs the server: this shouldn't happen.`,
        act: true,
      };
    }
    case "late_stop": {
      const sold = /sold (\d+ shares?) late, at (\$[\d.]+\d)\. Its stop price is (\$[\d.]+\d)\./.exec(message);
      return {
        what: `${ticker}a protective stop sold ${sold ? `${sharesSaid(sold[1])} late, at ${sold[2]} (stop ${sold[3]})` : "late"}`,
        did: "The market was open while the engine wasn't running, and the first price after the restart was already at or below the stop. Count this against the engine being down, not the strategy.",
        act: false,
      };
    }
    case "order":
      return {
        what: `${ticker}an open order at the broker isn't one of this deployment's`,
        did: "The engine left it alone.",
        act: true,
      };
    case "setup_failed":
      return {
        what: "The runner couldn't set it up from what was saved when it was deployed",
        did: "It wasn't started and its slot is free. Deploy the strategy again from a finished backtest, with its starting cash and account type.",
        act: true,
      };
    case "start_failed":
      return { what: "Its engine didn't start", did: "The runner tries again, a few times a day.", act: false };
    case "sale_waiting":
      return {
        what: "The stop and sell is waiting to begin, and nothing has been sold yet",
        did: "Its engine has to be started for the sale, and the one extra engine a stop and sell may use is busy with another deployment's stop and sell. This one begins when that sale ends.",
        act: false,
      };
    case "liquidated":
      return {
        what: "The stop and sell is done",
        did: "Its waiting orders and protective stops were cancelled and everything it held was sold. The strategy is stopped.",
        act: false,
      };
    case "partially_liquidated":
    case "liquidation_failed":
    case "liquidation_unknown":
      // The alert says what happened, what is still held and what to do: Studio adds no second
      // wording that could drift from it (#1582). One without its text reads as any other alert.
      // The sentences name what is still held, so its share counts are the person's own (#1654).
      if (message.trim()) return { what: ownText(message.trim()), did: "", act: true };
      return {
        what: `${ticker}the ${alert.source === "runner" ? "paper runner" : "engine"} raised an alert`,
        did: "Its full text is kept in the deployment's record.",
        act: true,
      };
    case "liquidate_failed":
      // The runner's message is the whole sentence, cause and retry time (64f9f7fb): said as it is,
      // not under a heading that repeats it.
      // The broker's own words can carry an amount, so under Private they are not shown.
      if (message.trim() && isPrivate()) return { what: SALE_FAILED_PRIVATE, did: "If it keeps failing, the runner stops trying and says so here.", act: true };
      return message.trim()
        ? { what: message.trim(), did: "If it keeps failing, the runner stops trying and says so here.", act: true }
        : { what: "The sale failed", did: "The runner tries it again after a wait, and stops trying if it keeps failing.", act: true };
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
      if (/stopped after the strategy decided/.test(message)) {
        return {
          what: `${on ? `${on}: ` : ""}the engine stopped after the strategy decided, before the decision was fully recorded`,
          did: "The decision isn't made again, and some or all of its orders may not have been placed. An order that was saved is placed again, unless its time has passed or SigmaRail can't place it; either then has its own alert. The cash and positions are kept. If this happens again, tell whoever runs the server.",
          act: true,
        };
      }
      return {
        what: `${on ? `${on}: ` : ""}a session's record was found incomplete after a restart`,
        did: "The first record is kept, and the session isn't decided again.",
        act: false,
      };
    case "capture_gap": {
      const days = /no capture file for (.*?): /.exec(message)?.[1];
      return {
        what: `${days ? `No members file for ${days.split(", ").map(sessionDay).join(", ")}` : "A session's members file is missing"}, and it can't be written now because the files after it are already written`,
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
    // Splits and dividends (#1581). The engine's sentence says whether the strategy holds the ticker
    // and gives the figures: runnerAlerts.fixture.json holds each one, and the engine's tests read it too.
    case "splits_unread":
      return {
        what: `Nothing trades on ${day}: that morning's list of stock splits couldn't be read`,
        did: "No order fills that day, and no protective stop sells, even if its price is reached. The cash and positions are kept. SigmaRail asks again before the next session, for every day it still needs. If this happens again, tell whoever runs the server.",
        act: true,
      };
    case "far_open":
      return {
        what: `${ticker}doesn't trade on ${day}, because it opened far from its last close with no split listed`,
        did: notHeld
          ? "The strategy holds none of it. You don't need to do anything."
          : "If it has a protective stop, the stop doesn't act that day. Check whether the stock split. If it did, tell whoever runs the server before the next session. If it didn't, you don't need to do anything.",
        act: !notHeld,
      };
    case "split_applied": {
      const split = /: a (\S+-for-\S+) split took effect/.exec(message)?.[1];
      const what = `${ticker}a ${split ? `${split} ` : ""}split was applied on ${day}`;
      const gone = /The strategy's (\d+ shares?) came to less than one new share, so it now holds none\. (.*?) This isn't a trade/.exec(message);
      if (gone) {
        return {
          what: `${what}, and no shares are left`,
          did: isPrivate()
            ? `The strategy's shares came to less than one new share. ${/^\$/.test(gone[2]) ? "An amount was added to its cash instead." : gone[2]} No order was placed.`
            : `The strategy's ${gone[1]} came to less than one new share. ${gone[2]} No order was placed.`,
          act: false,
        };
      }
      const counts = /The strategy now holds \d+ shares? instead of \d+\./.exec(message)?.[0];
      const held = counts && isPrivate() ? "The strategy now holds a different number of shares." : counts;
      const stop = /Its protective stop is now \$[\d.]+ instead of \$[\d.]+\./.exec(message)?.[0];
      return { what, did: [held, stop, "Nothing was bought or sold."].filter(Boolean).join(" "), act: false };
    }
    case "split_not_applied":
      return {
        what: `${ticker}trading stopped, because a split listed for ${day} hasn't been applied`,
        did: "The strategy's share count for it may be wrong. For the rest of this run, no order in it fills, and any protective stop no longer sells, even if its price is reached. Tell whoever runs the server.",
        act: true,
      };
    case "split_unreadable": {
      const noDate = message.includes(" with a date that can't be read");
      return {
        what: `${ticker}doesn't trade on ${day}, because ${noDate ? "a split or stock dividend is listed for it with a date that can't be read" : "its split couldn't be read"}`,
        did: notHeld
          ? "The strategy holds none of it, and its order doesn't fill that day. Other stocks aren't affected. You don't need to do anything."
          : `Its share count doesn't include ${noDate ? "it" : "the split"}. No order in it fills that day, and any protective stop doesn't sell, even if its price is reached. Other stocks aren't affected. Tell whoever runs the server before the next session.`,
        act: !notHeld,
      };
    }
    case "action_not_applied": {
      const action = /: a (stock dividend|unit split) is listed/.exec(message)?.[1] ?? "stock dividend or unit split";
      return {
        what: `${ticker}trading stopped for the rest of this run, because of a ${action} listed for ${day}`,
        did: notHeld
          ? "A paper run doesn't apply one. The strategy holds none of it, and its order doesn't fill. You don't need to do anything."
          : "A paper run doesn't apply one, so the share count may be wrong. No order in it fills, and any protective stop no longer sells, even if its price is reached. The shares stay in the account. To trade it again, start a new paper run.",
        act: !notHeld,
      };
    }
    case "dividend_no_amount":
      return {
        what: `${ticker}a dividend for ${day} has no amount, so no cash was added`,
        did: "If the amount arrives later, another alert says so, but it isn't added to this run's cash. You don't need to do anything now.",
        act: false,
      };
    case "late_dividend":
      return {
        what: `${ticker}a dividend for ${day} arrived too late to be counted`,
        did: "That day's data file isn't changed, so the dividend isn't added to the strategy's cash. Using the corrected data means starting a new paper run.",
        act: true,
      };
    case "late_split":
      return {
        what: `${ticker}a split for ${day} arrived after that day's data file was written`,
        did: "The file isn't changed. Using the corrected data means starting a new paper run.",
        act: true,
      };
    case "no_price":
      return {
        what: `${ticker}the strategy holds it, but there is no price for ${day}`,
        did: "It is valued at its last close, so the account's value may be out of date. Check whether the stock was renamed or stopped trading. If it was, tell whoever runs the server.",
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
