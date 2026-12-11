import { ApiError } from "../api/httpErrors";
import { REFUSAL_FALLBACK } from "../api/paperDeployments";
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

/** The refusal's code; null when the gate passed or hasn't answered, "" when the check itself failed. */
export function gateCode(gate: PromotionGateResult | undefined, error: unknown): string | null {
  if (gate && !gate.ok) return gate.code ?? "";
  if (error instanceof ApiError) return error.code ?? "";
  return error ? "" : null;
}

/** The gate's own sentence for a refusal (#904, ADR 0103 rule 5): Studio and the MCP say the same. */
function servedMessage(gate: PromotionGateResult | undefined, error: unknown): string {
  const fromGate = gate && !gate.ok ? gate.message : undefined;
  const fromError = error instanceof ApiError ? error.body?.message : undefined;
  const text = typeof fromGate === "string" ? fromGate : typeof fromError === "string" ? fromError : "";
  return text.trim();
}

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
  if (code === null) return { kind: "can_deploy", text: CAN_DEPLOY };
  // No code: no login, no access or the server down. not_promoted: the sign-off records couldn't
  // be read (#904). Either way Studio couldn't check; it isn't a refusal (#923 review).
  if (code === "" || code === "not_promoted") return { kind: "check_failed", text: CHECK_FAILED };
  if (code === "live_schedule_not_built") return { kind: "at_close", text: AT_CLOSE };
  // Any other code is the gate refusing, in its own words (#951).
  return { kind: "gate_failed", text: servedMessage(gate, gateError) || REFUSAL_FALLBACK };
}
