import { ApiError } from "../api/httpErrors";
import { NOT_APPROVED_WORDS } from "../api/paperDeployments";
import type { BacktestRunSummary, PromotionGateResult } from "../types";

/**
 * Whether a run's strategy can be deployed here, said first, before any account field (#869).
 * Paper only, and only Trade at the open: the Architect's domain-truth verdict on #869 gives
 * each case's words. The paper runner is a service of the stack (ADR 0100), so there is no
 * per-server switch to check; what it does with a start shows on the deployment.
 */
export type DeployVerdict =
  | { kind: "checking"; text: string }
  | { kind: "can_deploy"; text: string }
  | { kind: "at_close"; text: string }
  | { kind: "gate_failed"; text: string }
  | { kind: "check_failed"; text: string };

/** The check itself failed (no login, no access, the server down): not a refusal (#923 review). */
export const CHECK_FAILED = "Studio couldn't check whether this run can go to paper just now. Try again in a minute.";

const CAN_DEPLOY = "This strategy trades at the open. You can run it on a paper account.";
export const AT_CLOSE = "This strategy trades at the close. Paper trading at the close isn't available yet; backtests work.";

/** Each gate refusal's reason in plain words; never the server's code, field names or record numbers. */
export const GATE_REASONS: Record<string, string> = {
  job_not_done: "it hasn't finished",
  not_found: "it wasn't found",
  ir_mismatch: "it belongs to a different strategy",
  approval_run_without_snapshot: "it has no saved copy of its strategy",
  run_strategy_hash_missing: "it didn't record which version of the strategy it ran",
  run_snapshot_mismatch: "the strategy it ran differs from the copy saved with it",
};

/** The refusal's code; null when the gate passed or hasn't answered. */
export function gateCode(gate: PromotionGateResult | undefined, error: unknown): string | null {
  if (gate && !gate.ok) return gate.code ?? "";
  if (error instanceof ApiError) return error.code ?? "";
  return error ? "" : null;
}

/** The gate's own sentence for a refusal (#904): the backend's words, so Studio and the MCP agree. */
function servedMessage(gate: PromotionGateResult | undefined, error: unknown): string {
  const fromGate = gate && !gate.ok ? gate.message : undefined;
  const fromError = error instanceof ApiError ? error.body?.message : undefined;
  const text = typeof fromGate === "string" ? fromGate : typeof fromError === "string" ? fromError : "";
  return text.trim();
}

/**
 * Refusals that aren't about the run but about its approval (ADR 0065 rule 8, ADR 0100 rule 6):
 * said whole, since "Run a new backtest" isn't the way out of them.
 */
const NOT_APPROVED = NOT_APPROVED_WORDS;

export function deployVerdict({
  run,
  gate,
  gateError,
  gateLoading,
}: {
  run: BacktestRunSummary;
  gate: PromotionGateResult | undefined;
  gateError: unknown;
  gateLoading: boolean;
}): DeployVerdict {
  if (run.schedule?.decide === "at_close") return { kind: "at_close", text: AT_CLOSE };
  if (gateLoading) return { kind: "checking", text: "Checking whether this run can approve a deployment…" };
  const code = gateCode(gate, gateError);
  // The sign-off records couldn't be read: Studio couldn't check (#904, #923 review).
  if (code === "not_promoted") return { kind: "check_failed", text: CHECK_FAILED };
  if (!gate && gateError && !(code && (NOT_APPROVED[code] || GATE_REASONS[code] || code === "live_schedule_not_built"))) {
    return { kind: "check_failed", text: CHECK_FAILED };
  }
  if (code === "live_schedule_not_built") return { kind: "at_close", text: AT_CLOSE };
  if (code !== null && NOT_APPROVED[code]) return { kind: "gate_failed", text: servedMessage(gate, gateError) || NOT_APPROVED[code] };
  if (code !== null) {
    const reason = GATE_REASONS[code] ?? "it didn't pass the deployment check";
    return {
      kind: "gate_failed",
      text: `This run can't approve a deployment: ${reason}. Run a new backtest of this strategy and choose that run.`,
    };
  }
  return { kind: "can_deploy", text: CAN_DEPLOY };
}
